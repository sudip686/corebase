"""AI assistant: answers questions about drill-hole data with a self-hosted, OpenAI-compatible model
(llama.cpp `llama-server`, vLLM, Ollama ...). The model never sees the database directly: it calls a
few read-only tools that run as the signed-in user, so answers respect project and table permissions
and the numbers come from CoreBase's own report / QAQC code, not from the model's arithmetic."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from flask import g

from .db import loads, now
from .domain import formula as F
from .errors import ApiError
from .services import computed_header, visible_bundle

MAX_ROUNDS = 6
MAX_TOOL_CHARS = 6000
LLM_TIMEOUT = 180

SYSTEM = """You are CoreBase Assistant, helping geologists query their drill-hole database.
Rules:
- ALWAYS answer from tool results. Never invent hole numbers, depths or values. If the tools return nothing, say so.
- Start with list_projects when you need project, table or column names; use the exact names it returns.
- Use query_data for counts, totals, averages, filters and rankings; it computes the numbers for you.
  Filters use CoreBase formulas: {Column} = 'BAS', {Thickness} > 20, {Hole Number} = 'RG-007', and / or.
- Use assay_results for lab assays (Au, Cu ...), qaqc_summary for standards / blanks / duplicates, get_hole for one hole.
- Be brief. Give numbers with units (m, ppm). Mention hole numbers like RG-007 so they become links.
- Today is {today}."""


# ---------------------------------------------------------------- settings
def get_setting(key: str, default=None):
    r = g.db.one("SELECT value FROM app_settings WHERE key = ?", [key])
    return loads(r["value"], default) if r else default


def set_setting(key: str, value) -> None:
    v = json.dumps(value)
    if g.db.one("SELECT key FROM app_settings WHERE key = ?", [key]):
        g.db.execute("UPDATE app_settings SET value = ?, updated_at = ? WHERE key = ?", [v, now(), key])
    else:
        g.db.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)", [key, v, now()])


def config() -> dict:
    c = get_setting("ai", {}) or {}
    return {"enabled": bool(c.get("enabled")), "url": c.get("url", ""), "key": c.get("key", ""),
            "model": c.get("model", ""), "registeredAt": c.get("registeredAt"), "contextTokens": c.get("contextTokens")}


def base_url(url: str) -> str:
    url = url.strip().rstrip("/")
    return url[:-3] if url.endswith("/v1") else url


# ---------------------------------------------------------------- LLM client
OFFLINE_MSG = ("The AI model is not running. Its Kaggle session may have ended: run the notebook again "
               "(setup cell, then the CoreBase link cell).")
def _post(url: str, key: str, body: dict, timeout: int = LLM_TIMEOUT) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": "CoreBase-AI/1"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (502, 503, 504, 521, 522, 523, 524, 530):
            raise ApiError(503, "AI_OFFLINE", OFFLINE_MSG) from None
        if e.code in (401, 403):
            raise ApiError(502, "AI_ERROR", "The AI model refused the API key. An administrator can update it in "
                                            "Site Settings → AI Assistant.") from None
        detail = e.read()[:300].decode(errors="replace")
        raise ApiError(502, "AI_ERROR", f"The AI model returned HTTP {e.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(503, "AI_OFFLINE", OFFLINE_MSG) from None


def ping(cfg: dict) -> dict:
    if not cfg["url"]:
        return {"online": False, "error": "Not configured"}
    headers = {"User-Agent": "CoreBase-AI/1"}
    if cfg["key"]:
        headers["Authorization"] = f"Bearer {cfg['key']}"
    try:
        req = urllib.request.Request(base_url(cfg["url"]) + "/v1/models", headers=headers)
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
        models = [m.get("id") for m in data.get("data", [])]
        return {"online": True, "models": models}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"online": False, "error": "API key missing or wrong"}
        if e.code in (502, 503, 504, 521, 522, 523, 524, 530):
            return {"online": False, "error": "model session not running"}
        return {"online": False, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"online": False, "error": "model session not running"}
    except Exception as e:  # noqa: BLE001
        return {"online": False, "error": str(getattr(e, "reason", e))[:200]}


def chat(cfg: dict, messages: list, tools: list | None) -> dict:
    body = {"model": cfg["model"] or "default", "messages": messages, "temperature": 0.2, "max_tokens": 900,
            "chat_template_kwargs": {"enable_thinking": False}}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    data = _post(base_url(cfg["url"]) + "/v1/chat/completions", cfg["key"], body)
    try:
        return data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise ApiError(502, "AI_ERROR", "The AI model sent an unexpected reply.") from None


_TEXT_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
# Qwen3-Coder / Qwen3.x XML style: <tool_call><function=name><parameter=k>v</parameter>...</function></tool_call>
_XML_CALL = re.compile(r"<tool_call>\s*<function=([\w.-]+)>(.*?)</function>\s*</tool_call>", re.S)
_XML_PARAM = re.compile(r"<parameter=([\w.-]+)>\s*(.*?)\s*</parameter>", re.S)
_ANY_CALL = re.compile(r"<tool_call>.*?(</tool_call>|$)", re.S)


def _xml_value(v: str):
    v = v.strip()
    try:
        return json.loads(v)
    except (json.JSONDecodeError, ValueError):
        return v


def tool_calls_of(msg: dict) -> list[dict]:
    """Native tool_calls, or Qwen-style <tool_call>{json}</tool_call> text some templates leave in content."""
    calls = []
    for i, c in enumerate(msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        args = fn.get("arguments") or "{}"
        try:
            args = json.loads(args) if isinstance(args, str) else args
        except json.JSONDecodeError:
            args = {"_invalid": args}
        calls.append({"id": c.get("id") or f"call_{i}", "name": fn.get("name", ""), "args": args or {}})
    content = msg.get("content") or ""
    if not calls:
        for i, m in enumerate(_TEXT_CALL.finditer(content)):
            try:
                d = json.loads(m.group(1))
                calls.append({"id": f"text_{i}", "name": d.get("name", ""), "args": d.get("arguments") or {}})
            except json.JSONDecodeError:
                continue
    if not calls:
        for i, m in enumerate(_XML_CALL.finditer(content)):
            calls.append({"id": f"xml_{i}", "name": m.group(1),
                          "args": {k: _xml_value(v) for k, v in _XML_PARAM.findall(m.group(2))}})
    return calls[:8]


def clean_answer(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return _ANY_CALL.sub("", text).strip()


# ---------------------------------------------------------------- helpers for tools
def _projects() -> list[dict]:
    from .api.projects import visible_projects
    return sorted(visible_projects(), key=lambda p: p["name"])


def _project(name: str | None) -> dict:
    ps = _projects()
    if not name:
        if len(ps) == 1:
            return ps[0]
        raise ToolError("Which project? Call list_projects and pass its exact name.")
    n = str(name).strip().lower()
    hit = next((p for p in ps if p["name"].lower() == n), None) or \
        next((p for p in ps if n in p["name"].lower()), None)
    if not hit:
        raise ToolError(f"No project called {name!r}. Projects: {', '.join(p['name'] for p in ps)}")
    return hit


def _activities(project_id: str) -> list[dict]:
    return g.db.all("SELECT a.* FROM activities a JOIN project_activities pa ON pa.activity_id = a.id "
                    "WHERE pa.project_id = ? ORDER BY a.name", [project_id])


def _source(project: dict, table: str | None):
    """(activity, bundle, source id) for a table name or 'header'."""
    want = (table or "header").strip().lower()
    for a in _activities(project["id"]):
        b = visible_bundle(g.db, a["id"], g.user)
        if want in ("header", "collar", "collars", "holes", (b["header"]["name"] or "").lower()):
            return a, b, "header"
        t = next((t for t in b["tables"] if t["name"].lower() == want), None) or \
            next((t for t in b["tables"] if want in t["name"].lower()), None)
        if t:
            return a, b, t["id"]
    names = sorted({t["name"] for a in _activities(project["id"]) for t in visible_bundle(g.db, a["id"], g.user)["tables"]})
    raise ToolError(f"No table {table!r} in {project['name']}. Tables: header, {', '.join(names)}")


class ToolError(Exception):
    pass


def _num(v):
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


# ---------------------------------------------------------------- tools
def t_list_projects(**_):
    out = []
    for p in _projects():
        n = g.db.one("SELECT COUNT(*) AS n FROM holes WHERE project_id = ?", [p["id"]])["n"]
        acts = []
        for a in _activities(p["id"]):
            b = visible_bundle(g.db, a["id"], g.user)
            acts.append({"activity": a["name"],
                         "header_fields": [f["name"] for f in b["header"]["fields"] if f["type"] != "file"],
                         "tables": [{"name": t["name"], "kind": t["rule_type"],
                                     "columns": (["From", "To", "Thickness"] if t["rule_type"] == "interval" else
                                                 ["Depth"] if t["rule_type"] == "depth" else []) + [c["name"] for c in t["columns"]]}
                                    for t in b["tables"]]})
        out.append({"project": p["name"], "drill_holes": n, "activities": acts})
    return {"projects": out}


def t_query_data(project=None, table="header", columns=None, filter=None, group_by=None,  # noqa: A002
                 aggregate=None, aggregate_column=None, sort_by=None, descending=True, limit=30, **_):
    from .api.reports import run_report, source_columns
    p = _project(project)
    a, b, src = _source(p, table)
    cols = source_columns(b, src)
    by_name = {c["name"].lower(): c["key"] for c in cols}

    def key(name):
        k = by_name.get(str(name).strip().lower())
        if not k:
            raise ToolError(f"Unknown column {name!r}. Columns: {', '.join(c['name'] for c in cols)}")
        return k
    if filter:
        try:
            F.compile_formula(filter)
        except F.FormulaError as e:
            raise ToolError(f"Bad filter: {e}. Example: {{Lithology}} = 'BAS' and {{Thickness}} > 5") from None
    r = {"project_id": p["id"], "activity_id": a["id"], "source": src, "filter_formula": filter or "",
         "columns": [key(c) for c in (columns or [])], "group_by": key(group_by) if group_by else "", "aggregates": []}
    if group_by:
        fn = (aggregate or "count").lower()
        if fn not in ("count", "sum", "avg", "min", "max", "wavg"):
            raise ToolError("aggregate must be one of count, sum, avg, min, max, wavg")
        if fn != "count":
            r["aggregates"] = [{"key": key(aggregate_column or ("Thickness" if src != "header" else "Hole Number")), "fn": fn}]
    res = run_report(r)
    rows = res["rows"]
    if sort_by:
        head = [h.lower() for h in res["columns"]]
        sb = str(sort_by).lower()
        idx = next((i for i, h in enumerate(head) if h == sb or sb in h), None)
        if idx is not None:
            rows = sorted(rows, key=lambda x: (_num(x[idx]) is None, _num(x[idx]) or 0), reverse=bool(descending))
            if descending:  # keep blanks last
                rows = [x for x in rows if _num(x[idx]) is not None] + [x for x in rows if _num(x[idx]) is None]
    limit = max(1, min(int(limit or 30), 200))
    out = {"project": p["name"], "table": table, "columns": res["columns"], "rows": rows[:limit], "total_rows": len(rows)}
    if not group_by and src != "header":
        th = next((i for i, h in enumerate(res["columns"]) if h == "Thickness"), None)
        if th is not None:
            out["sum_thickness_m"] = str(sum((_num(x[th]) or 0) for x in rows))
    return out


def t_get_hole(hole, project=None, **_):
    from .api.coordinates import coords_of
    from .services import rows_for
    ps = [_project(project)] if project else _projects()
    ids = [p["id"] for p in ps]
    if not ids:
        raise ToolError("No projects.")
    q = "SELECT * FROM holes WHERE LOWER(hole_number) = ? AND project_id IN (" + ",".join("?" * len(ids)) + ")"
    h = g.db.one(q, [str(hole).strip().lower(), *ids])
    if not h:
        raise ToolError(f"No drill hole {hole!r}.")
    b = visible_bundle(g.db, h["activity_id"], g.user)
    hv, issues, _ = computed_header(g.db, h, b["header"])
    c = coords_of(g.db, h["id"])
    return {"hole": h["hole_number"], "project": next(p["name"] for p in _projects() if p["id"] == h["project_id"]),
            "status": h["status"], "state": h["state"],
            "header": {f["name"]: hv.get(f["id"]) for f in b["header"]["fields"] if f["type"] != "file" and hv.get(f["id"]) not in (None, "")},
            "coordinates": {"grid": (c["grid"] or {}).get("name"), "easting": c["x"], "northing": c["y"], "elevation": c["z"]} if c else None,
            "tables": {t["name"]: f"{len(rows_for(g.db, h['id'], t['id']))} rows" for t in b["tables"]},
            "header_problems": [i.message for i in issues][:5]}


def t_assay_results(project=None, hole=None, analyte=None, min_value=None, sample_type=None, limit=30, **_):
    p = _project(project)
    an = {a["id"]: a for a in g.db.all("SELECT * FROM analytes")}
    sql = ("SELECT r.sample_id, r.analyte_id, r.value, r.raw, r.status, r.released, s.depth_from, s.depth_to, s.sample_type, "
           "h.hole_number FROM results r JOIN dispatches d ON d.id = r.dispatch_id "
           "JOIN dispatch_samples s ON s.dispatch_id = r.dispatch_id AND s.sample_id = r.sample_id "
           "LEFT JOIN holes h ON h.id = s.hole_id WHERE d.project_id = ? AND r.is_current = 1")
    rows = g.db.all(sql, [p["id"]])
    out = []
    for r in rows:
        a = an.get(r["analyte_id"], {})
        if analyte and a.get("code", "").lower() != str(analyte).lower():
            continue
        if hole and (r["hole_number"] or "").lower() != str(hole).lower():
            continue
        if sample_type and (r["sample_type"] or "").upper() != str(sample_type).upper():
            continue
        v = _num(r["value"])
        if min_value is not None and (v is None or v < (_num(min_value) or 0)):
            continue
        out.append({"hole": r["hole_number"], "from": r["depth_from"], "to": r["depth_to"], "sample": r["sample_id"],
                    "type": r["sample_type"], "analyte": a.get("code"), "unit": a.get("unit"), "value": r["value"],
                    "qaqc": r["status"], "released": bool(r["released"])})
    out.sort(key=lambda x: _num(x["value"]) or Decimal(-1), reverse=True)
    limit = max(1, min(int(limit or 30), 200))
    return {"project": p["name"], "results": out[:limit], "total_matching": len(out),
            "note": "sorted by value, highest first"}


def t_qaqc_summary(project=None, dispatch=None, **_):
    p = _project(project)
    an = {a["id"]: a["code"] for a in g.db.all("SELECT * FROM analytes")}
    ldl = {a["id"]: a["lower_dl"] for a in g.db.all("SELECT * FROM analytes")}
    crms = {c["code"]: loads(c["certified"], {}) for c in g.db.all("SELECT code, certified FROM crms")}

    def vs_expected(r) -> str:
        v = _num(r["value"])
        if v is None:
            return ""
        if r["sample_type"] == "STD":
            c = crms.get(r["crm_code"] or "", {}).get(r["analyte_id"])
            if c:
                exp, sd = _num(c["expected"]), _num(c["sd"])
                if exp is not None:
                    side = "HIGH" if v > exp else "LOW"
                    return f"{side}: expected {c['expected']} ± {c['sd']}" + (f", {abs((v - exp) / sd):.1f} SD off" if sd else "")
        if r["sample_type"] == "BLK" and ldl.get(r["analyte_id"]):
            return f"HIGH: blank should be ≤ {5 * _num(ldl[r['analyte_id']])}"
        return ""
    ds = g.db.all("SELECT * FROM dispatches WHERE project_id = ? ORDER BY number", [p["id"]])
    if dispatch:
        ds = [d for d in ds if d["number"].lower() == str(dispatch).lower()]
    out = []
    for d in ds:
        rows = g.db.all("SELECT r.*, s.sample_type, s.crm_code, h.hole_number FROM results r JOIN dispatch_samples s "
                        "ON s.dispatch_id = r.dispatch_id AND s.sample_id = r.sample_id LEFT JOIN holes h ON h.id = s.hole_id "
                        "WHERE r.dispatch_id = ? AND r.is_current = 1", [d["id"]])
        counts: dict = {}
        failed = []
        holes: dict = {}
        for r in rows:
            k = f"{r['sample_type']} {an.get(r['analyte_id'], '?')}"
            counts.setdefault(k, {})
            counts[k][r["status"]] = counts[k].get(r["status"], 0) + 1
            if r["status"] in ("failed", "warning"):
                failed.append([r["hole_number"], r["sample_id"], k, r["crm_code"] or "", r["value"], r["status"], vs_expected(r)])
                if r["status"] == "failed":
                    holes[r["hole_number"]] = holes.get(r["hole_number"], 0) + 1
        failed.sort(key=lambda x: (x[5] != "failed", x[0] or "", x[1]))
        n = g.db.one("SELECT COUNT(*) AS n FROM dispatch_samples WHERE dispatch_id = ?", [d["id"]])["n"]
        out.append({"dispatch": d["number"], "status": d["status"], "laboratory": d["laboratory"], "samples": n,
                    "result_counts_by_type_and_analyte": counts,
                    "holes_with_failed_qc": dict(sorted(holes.items(), key=lambda kv: kv[0] or "")),
                    "failed_or_warning_columns": ["hole", "sample", "type analyte", "crm", "value", "status", "vs expected"],
                    "failed_or_warning": failed[:40], "failed_or_warning_total": len(failed)})
    undispatched = None
    try:
        from .api.sampling import dispatched_ids, project_samples
        used = dispatched_ids(p["id"])
        undispatched = sum(1 for s in project_samples(p["id"]) if s["sampleId"] not in used)
    except Exception:  # noqa: BLE001
        pass
    return {"project": p["name"], "dispatches": out, "samples_not_yet_dispatched": undispatched}


TOOLS = {
    "list_projects": (t_list_projects, "List projects with their drill-hole count, header fields, tables and column names. Call first.", {}),
    "query_data": (t_query_data, "Query header (collar) data or a table. Filter rows, group and aggregate (count/sum/avg/min/max/wavg), or sort for top-N.", {
        "project": {"type": "string", "description": "Project name"},
        "table": {"type": "string", "description": "'header' for collar data, or a table name e.g. 'Lithostructural Log'"},
        "columns": {"type": "array", "items": {"type": "string"}, "description": "Columns to return (default all)"},
        "filter": {"type": "string", "description": "CoreBase formula, e.g. {Lithology} = 'BAS' and {Thickness} > 20"},
        "group_by": {"type": "string", "description": "Column to group by"},
        "aggregate": {"type": "string", "enum": ["count", "sum", "avg", "min", "max", "wavg"]},
        "aggregate_column": {"type": "string", "description": "Column to aggregate (default Thickness)"},
        "sort_by": {"type": "string", "description": "Column to sort by"},
        "descending": {"type": "boolean"},
        "limit": {"type": "integer", "description": "Max rows (default 30)"}}),
    "get_hole": (t_get_hole, "Details of one drill hole: status, state, header values, coordinates, table row counts.", {
        "hole": {"type": "string", "description": "Hole number e.g. RG-007"},
        "project": {"type": "string"}}),
    "assay_results": (t_assay_results, "Lab assay results (e.g. Au, Cu) per sample with depth, sorted highest first.", {
        "project": {"type": "string"}, "hole": {"type": "string"},
        "analyte": {"type": "string", "description": "Analyte code e.g. Au"},
        "min_value": {"type": "number"}, "sample_type": {"type": "string", "description": "ORIG, STD, BLK or FDUP"},
        "limit": {"type": "integer"}}),
    "qaqc_summary": (t_qaqc_summary, "Sample dispatches and QAQC: result counts by sample type/analyte/status and the failed standards, blanks, duplicates.", {
        "project": {"type": "string"}, "dispatch": {"type": "string", "description": "e.g. DSP-0001"}}),
}
REQUIRED = {"get_hole": ["hole"]}


def tool_specs() -> list[dict]:
    return [{"type": "function", "function": {"name": n, "description": d,
                                              "parameters": {"type": "object", "properties": props, "required": REQUIRED.get(n, [])}}}
            for n, (_, d, props) in TOOLS.items()]


def run_tool(name: str, args: dict) -> dict:
    if name not in TOOLS:
        return {"error": f"Unknown tool {name!r}. Tools: {', '.join(TOOLS)}"}
    if not isinstance(args, dict) or "_invalid" in args:
        return {"error": "Arguments must be a JSON object."}
    try:
        return TOOLS[name][0](**args)
    except ToolError as e:
        return {"error": str(e)}
    except ApiError as e:
        return {"error": e.detail}
    except TypeError as e:
        return {"error": f"Bad arguments: {e}"}


def _compact(obj) -> str:
    s = json.dumps(obj, default=str, separators=(",", ":"))
    if len(s) > MAX_TOOL_CHARS:
        s = s[:MAX_TOOL_CHARS] + '..."(truncated: ask for fewer rows or use group_by)"'
    return s


def _summary(name: str, res: dict) -> str:
    if "error" in res:
        return "error: " + res["error"][:120]
    if name == "query_data":
        return f"{res.get('total_rows')} rows from {res.get('table')}"
    if name == "assay_results":
        return f"{res.get('total_matching')} results"
    if name == "list_projects":
        return f"{len(res.get('projects', []))} projects"
    if name == "qaqc_summary":
        return f"{len(res.get('dispatches', []))} dispatches"
    return "ok"


def ask(question: str, history: list | None = None) -> dict:
    cfg = config()
    if not cfg["enabled"] or not cfg["url"]:
        raise ApiError(503, "AI_DISABLED", "The AI assistant is not set up. An administrator can connect a model in Site Settings → AI Assistant.")
    t0 = time.time()
    msgs = [{"role": "system", "content": SYSTEM.replace("{today}", time.strftime("%Y-%m-%d"))}]
    for m in (history or [])[-6:]:
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            msgs.append({"role": m["role"], "content": m["content"][:1500]})
    msgs.append({"role": "user", "content": question})
    steps = []
    specs = tool_specs()
    answer = ""
    for rnd in range(MAX_ROUNDS + 1):
        last = rnd == MAX_ROUNDS
        if last:
            msgs.append({"role": "user", "content": "Stop calling tools. Answer my question now, using only the tool "
                                                    "results above. Say what is missing if they are not enough."})
        msg = chat(cfg, msgs, None if last else specs)
        calls = [] if last else tool_calls_of(msg)
        if not calls:
            answer = clean_answer(msg.get("content") or "")
            break
        msgs.append({"role": "assistant", "content": msg.get("content") or "",
                     "tool_calls": [{"id": c["id"], "type": "function",
                                     "function": {"name": c["name"], "arguments": json.dumps(c["args"])}} for c in calls]})
        for c in calls:
            res = run_tool(c["name"], c["args"])
            steps.append({"tool": c["name"], "args": c["args"], "result": _summary(c["name"], res)})
            msgs.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": _compact(res)})
    if not answer:
        answer = "I couldn't finish that question. Try asking something more specific."
    return {"answer": answer, "steps": steps, "holes": hole_links(answer), "ms": int((time.time() - t0) * 1000)}


def hole_links(text: str) -> dict:
    """{hole number: {id, projectId}} for hole numbers mentioned in the answer (visible projects only)."""
    nums = sorted(set(re.findall(r"\b[A-Za-z][A-Za-z0-9]{0,7}-[A-Za-z0-9]{1,8}\b", text or "")))[:200]
    if not nums:
        return {}
    ids = [p["id"] for p in _projects()]
    if not ids:
        return {}
    out = {}
    q = ("SELECT id, project_id, hole_number FROM holes WHERE hole_number IN (" + ",".join("?" * len(nums)) +
         ") AND project_id IN (" + ",".join("?" * len(ids)) + ")")
    for h in g.db.all(q, [*nums, *ids]):
        out.setdefault(h["hole_number"], {"id": h["id"], "projectId": h["project_id"]})
    return out
