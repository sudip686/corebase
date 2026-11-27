"""Custom Reports: saved queries over a project's header or table data with a formula filter,
optional group-by with aggregates, preview, and CSV/XLSX download as a job."""
from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..domain import formula as F
from ..errors import ApiError
from ..security import login_required, require_project
from ..services import computed_header, evaluate_table, rows_for, user_name, visible_bundle
from .projects import page_args, visible_projects

bp = Blueprint("reports", __name__)
AGGS = ("count", "sum", "avg", "min", "max", "wavg")


def report_dict(r: dict) -> dict:
    p = g.db.one("SELECT name FROM projects WHERE id = ?", [r["project_id"]])
    return {"id": r["id"], "name": r["name"], "description": r["description"] or "", "projectId": r["project_id"],
            "projectName": p["name"] if p else "", "activityId": r["activity_id"], "source": r["source"],
            "columns": loads(r["columns"], []), "filter": r["filter_formula"] or "", "groupBy": r["group_by"] or "",
            "aggregates": loads(r["aggregates"], []), "createdBy": user_name(g.db, r["created_by"]),
            "createdOn": r["created_at"], "modifiedOn": r["updated_at"], "canEdit": bool(g.user["is_admin"]) or r["created_by"] == g.user["id"]}


def source_columns(bundle: dict, source: str) -> list[dict]:
    """Columns a report over `source` can use: [{key, name, type}]."""
    base = [{"key": "hole", "name": "Hole Number", "type": "text"}, {"key": "status", "name": "Status", "type": "text"},
            {"key": "state", "name": "State", "type": "text"}]
    if source == "header":
        return base + [{"key": "x", "name": "Easting", "type": "numeric"}, {"key": "y", "name": "Northing", "type": "numeric"},
                       {"key": "z", "name": "Elevation", "type": "numeric"}] + \
            [{"key": f["id"], "name": f["name"], "type": f["type"]} for f in bundle["header"]["fields"] if f["type"] != "file"]
    t = next((x for x in bundle["tables"] if x["id"] == source), None)
    if not t:
        raise ApiError(422, "INVALID", "Choose a table of the activity.")
    depth = ([{"key": "from", "name": "From", "type": "numeric"}, {"key": "to", "name": "To", "type": "numeric"},
              {"key": "thickness", "name": "Thickness", "type": "numeric"}] if t["rule_type"] == "interval" else
             [{"key": "from", "name": "Depth", "type": "numeric"}] if t["rule_type"] == "depth" else [])
    return [base[0]] + depth + [{"key": c["id"], "name": c["name"], "type": c["type"]} for c in t["columns"]]


def _rows(project_id: str, activity_id: str, source: str, cols: list[dict]) -> list[dict]:
    """Raw report rows keyed by column key (values as stored text/bools)."""
    from .coordinates import coords_of
    out = []
    bundle = visible_bundle(g.db, activity_id, g.user)
    for h in g.db.all("SELECT * FROM holes WHERE project_id = ? AND activity_id = ? ORDER BY hole_number", [project_id, activity_id]):
        hv, _, _ = computed_header(g.db, h, bundle["header"])
        base = {"hole": h["hole_number"], "status": h["status"], "state": h["state"]}
        if source == "header":
            c = coords_of(g.db, h["id"]) or {}
            out.append({**base, **hv, "x": c.get("x"), "y": c.get("y"), "z": c.get("z")})
            continue
        t = next(x for x in bundle["tables"] if x["id"] == source)
        rin, _ = evaluate_table(g.db, h["id"], t)
        for r in rin:
            row = {**base, **r.vals, "from": r.depth_from, "to": r.depth_to}
            try:
                row["thickness"] = F.format_value(Decimal(r.depth_to) - Decimal(r.depth_from))
            except Exception:  # noqa: BLE001
                row["thickness"] = None
            out.append(row)
    return out


def run_report(r: dict, limit: int | None = None) -> dict:
    bundle = visible_bundle(g.db, r["activity_id"], g.user)
    cols = source_columns(bundle, r["source"])
    by_key = {c["key"]: c for c in cols}
    names = {c["name"]: c["key"] for c in cols}
    rows = _rows(r["project_id"], r["activity_id"], r["source"], cols)
    flt = (r.get("filter_formula") or "").strip()
    if flt:
        node = F.compile_formula(flt)
        kept = []
        for row in rows:
            try:
                if F.evaluate(node, F.Context({n: row.get(k) for n, k in names.items()})):
                    kept.append(row)
            except F.FormulaError:
                pass
        rows = kept
    chosen = [k for k in loads(r["columns"], []) if k in by_key] if isinstance(r["columns"], str) else [k for k in r["columns"] if k in by_key]
    chosen = chosen or [c["key"] for c in cols]
    group = r.get("group_by") or ""
    aggs = loads(r["aggregates"], []) if isinstance(r["aggregates"], str) else (r["aggregates"] or [])
    if group and group in by_key:
        groups: dict = {}
        for row in rows:
            groups.setdefault(row.get(group) if row.get(group) is not None else "", []).append(row)
        head = [by_key[group]["name"], "Count"] + [f"{a['fn']}({by_key[a['key']]['name']})" for a in aggs if a.get("key") in by_key and a.get("fn") in AGGS]
        data = []
        for gv in sorted(groups, key=lambda v: str(v)):
            items = groups[gv]
            line = [gv, len(items)]
            for a in aggs:
                if a.get("key") not in by_key or a.get("fn") not in AGGS:
                    continue
                nums = []
                for it in items:
                    try:
                        nums.append((Decimal(str(it.get(a["key"]))), Decimal(str(it.get("thickness") or 0))))
                    except Exception:  # noqa: BLE001
                        continue
                fn = a["fn"]
                if fn == "count":
                    v = len(nums)
                elif not nums:
                    v = None
                elif fn == "sum":
                    v = sum(n for n, _ in nums)
                elif fn == "avg":
                    v = sum(n for n, _ in nums) / len(nums)
                elif fn == "min":
                    v = min(n for n, _ in nums)
                elif fn == "max":
                    v = max(n for n, _ in nums)
                else:  # thickness-weighted average
                    w = sum(t for _, t in nums)
                    v = None if not w else sum(n * t for n, t in nums) / w
                line.append(F.format_value(round(v, 6)) if isinstance(v, Decimal) else v)
            data.append(line)
        return {"columns": head, "rows": data[:limit] if limit else data, "total": len(data)}
    head = [by_key[k]["name"] for k in chosen]
    data = [[row.get(k) for k in chosen] for row in rows]
    return {"columns": head, "rows": data[:limit] if limit else data, "total": len(data)}


def _get(rid: str) -> dict:
    r = g.db.one("SELECT * FROM reports WHERE id = ?", [rid])
    if not r or r["project_id"] not in {p["id"] for p in visible_projects()}:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    return r


def _clean(d: dict, current: dict | None = None) -> dict:
    pid = d.get("projectId", current["project_id"] if current else "")
    require_project(pid)
    aid = d.get("activityId", current["activity_id"] if current else "")
    if not g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, aid]):
        raise ApiError(422, "INVALID", "Choose an activity of the project.")
    source = d.get("source", current["source"] if current else "header")
    cols = source_columns(visible_bundle(g.db, aid, g.user), source)
    keys = {c["key"] for c in cols}
    names = {c["name"] for c in cols}
    flt = str(d.get("filter", current["filter_formula"] if current else "") or "").strip()
    if flt:
        problems = F.check(flt, names)
        if problems:
            raise ApiError(422, "INVALID_FORMULA", f"Filter: {problems[0]}")
    out = {"project_id": pid, "activity_id": aid, "source": source, "filter_formula": flt}
    if "name" in d:
        out["name"] = str(d["name"]).strip()
        if not out["name"]:
            raise ApiError(422, "INVALID", "Name is required.")
    if "description" in d:
        out["description"] = str(d["description"] or "")
    if "columns" in d:
        out["columns"] = dumps([k for k in d["columns"] or [] if k in keys])
    if "groupBy" in d:
        out["group_by"] = d["groupBy"] if d["groupBy"] in keys else ""
    if "aggregates" in d:
        out["aggregates"] = dumps([{"key": a["key"], "fn": a["fn"]} for a in d["aggregates"] or []
                                   if a.get("key") in keys and a.get("fn") in AGGS])
    return out


@bp.get("/reports")
@login_required
def list_reports():
    page, size = page_args()
    allowed = {p["id"] for p in visible_projects()}
    rows = [r for r in g.db.all("SELECT * FROM reports ORDER BY name") if r["project_id"] in allowed]
    return jsonify(items=[report_dict(r) for r in rows[(page - 1) * size: page * size]], total=len(rows))


@bp.get("/reports/columns")
@login_required
def report_columns():
    pid, aid, source = request.args.get("projectId", ""), request.args.get("activityId", ""), request.args.get("source", "header")
    require_project(pid)
    if not g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, aid]):
        raise ApiError(404, "NOT_FOUND", "Activity not found in this project.")
    b = visible_bundle(g.db, aid, g.user)
    return jsonify(columns=source_columns(b, source), tables=[{"id": t["id"], "name": t["name"]} for t in b["tables"]],
                   functions=sorted(F.FUNCS))


@bp.post("/reports")
@login_required
def create_report():
    d = request.get_json(silent=True) or {}
    t = now()
    row = {"id": new_id(), "name": "", "description": "", "columns": "[]", "group_by": "", "aggregates": "[]",
           "created_by": g.user["id"], "created_at": t, "updated_at": t}
    row.update(_clean({"name": d.get("name", ""), **d}))
    g.db.insert("reports", row)
    return jsonify(report_dict(row)), 201


@bp.get("/reports/<rid>")
@login_required
def get_report(rid: str):
    return jsonify(report_dict(_get(rid)))


@bp.put("/reports/<rid>")
@login_required
def save_report(rid: str):
    r = _get(rid)
    if not report_dict(r)["canEdit"]:
        raise ApiError(403, "READ_ONLY", "Only the owner or an administrator can change this report.")
    upd = _clean(request.get_json(silent=True) or {}, r)
    upd["updated_at"] = now()
    g.db.update("reports", rid, upd)
    return jsonify(report_dict(_get(rid)))


@bp.delete("/reports/<rid>")
@login_required
def delete_report(rid: str):
    r = _get(rid)
    if not report_dict(r)["canEdit"]:
        raise ApiError(403, "READ_ONLY", "Only the owner or an administrator can delete this report.")
    g.db.execute("DELETE FROM reports WHERE id = ?", [rid])
    return jsonify(ok=True)


@bp.get("/reports/<rid>/preview")
@login_required
def preview(rid: str):
    return jsonify(run_report(_get(rid), limit=200))


@bp.post("/reports/<rid>/run")
@login_required
def run(rid: str):
    """Run as a job; output CSV or XLSX in Events → Jobs (expires like exports)."""
    from .jobs_api import job_dict
    r = _get(rid)
    fmt = (request.get_json(silent=True) or {}).get("format", "csv")
    if fmt not in ("csv", "xlsx"):
        raise ApiError(422, "INVALID", "Format must be CSV or XLSX.")
    p = g.db.one("SELECT name FROM projects WHERE id = ?", [r["project_id"]])
    from ..jobs import stamp
    j = {"id": new_id(), "type": "report", "name": f"{p['name']} - {stamp()} Report {r['name']}", "project_id": r["project_id"],
         "status": "queued", "progress": 0, "params": dumps({"reportId": rid, "format": fmt, "userId": g.user["id"]}),
         "idempotency_key": None, "created_by": g.user["id"], "created_at": now()}
    g.db.insert("jobs", j)
    return jsonify(job_dict(j)), 202
