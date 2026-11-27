"""Site Settings libraries: Lists, Headers (with fields), Tables (with columns), Activities."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..errors import ApiError, content_disposition
from ..security import admin_required
from ..services import emit, header_def, serialize_activity, serialize_table

bp = Blueprint("config", __name__)

FIELD_TYPES = {"text", "numeric", "checkbox", "list", "date", "file"}
COLUMN_TYPES = {"text", "numeric", "checkbox", "list", "date"}


def _clean_defs(items: list, allowed: set[str], kind: str) -> list[dict]:
    out, names = [], set()
    for raw in items or []:
        name = str(raw.get("name", "")).strip()
        typ = raw.get("type", "text")
        if not name:
            raise ApiError(422, "INVALID", f"Every {kind} needs a name.")
        if name.lower() in names:
            raise ApiError(422, "INVALID", f"Duplicate {kind} name: {name}")
        if typ not in allowed:
            raise ApiError(422, "INVALID", f"Unknown type '{typ}' for {name}.")
        names.add(name.lower())
        d = {"id": raw.get("id") or new_id(), "name": name, "type": typ, "required": bool(raw.get("required"))}
        for k in ("min", "max", "precision", "max_length"):
            if raw.get(k) not in (None, ""):
                try:
                    d[k] = float(raw[k]) if k in ("min", "max") else int(raw[k])
                except (TypeError, ValueError):
                    raise ApiError(422, "INVALID", f"{k} for {name} must be a number.") from None
        if typ == "list":
            if not raw.get("list_id") or not g.db.one("SELECT id FROM lists WHERE id = ?", [raw["list_id"]]):
                raise ApiError(422, "INVALID", f"Choose a list for {name}.")
            d["list_id"] = raw["list_id"]
        if raw.get("read_only"):
            d["read_only"] = True
        if str(raw.get("formula") or "").strip():
            from ..domain import formula as F
            try:
                F.compile_formula(raw["formula"])
            except F.FormulaError as e:
                raise ApiError(422, "INVALID_FORMULA", f"Formula for {name}: {e}") from None
            d["formula"] = str(raw["formula"]).strip()
        if kind == "field":
            d["section"] = str(raw.get("section", "") or "")
        out.append(d)
    return out


# ---------------------------------------------------------------- lists
def list_dict(l: dict, with_values: bool = True) -> dict:
    d = {"id": l["id"], "name": l["name"], "description": l["description"] or "", "category": l["category"] or "",
         "createdOn": l["created_at"], "modifiedOn": l["updated_at"]}
    if with_values:
        d["values"] = [{"id": v["id"], "value": v["value"], "description": v["description"] or "",
                        "colour": v["colour"] or "", "active": bool(v["active"])}
                       for v in g.db.all("SELECT * FROM list_values WHERE list_id = ? ORDER BY sort", [l["id"]])]
        d["usedIn"] = list_usage(l["id"])
    return d


def list_usage(list_id: str) -> list[dict]:
    used = []
    for t in g.db.all("SELECT * FROM table_defs"):
        for c in loads(t["columns"], []):
            if c.get("list_id") == list_id:
                used.append({"type": "table", "name": t["name"], "detail": c["name"]})
    for h in g.db.all("SELECT * FROM headers"):
        for f in loads(h["fields"], []):
            if f.get("list_id") == list_id:
                used.append({"type": "header", "name": h["name"], "detail": f["name"]})
    return used


@bp.get("/config/lists")
@admin_required
def lists():
    return jsonify(items=[list_dict(l, False) for l in g.db.all("SELECT * FROM lists ORDER BY name")])


@bp.get("/config/lists/<lid>")
@admin_required
def get_list(lid: str):
    l = g.db.one("SELECT * FROM lists WHERE id = ?", [lid])
    if not l:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    return jsonify(list_dict(l))


@bp.post("/config/lists")
@admin_required
def create_list():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if g.db.one("SELECT id FROM lists WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "A list with this name already exists.")
    t = now()
    l = {"id": new_id(), "name": name, "description": d.get("description", ""), "category": d.get("category", ""),
         "created_at": t, "updated_at": t}
    g.db.insert("lists", l)
    return jsonify(list_dict(l)), 201


@bp.put("/config/lists/<lid>")
@admin_required
def save_list(lid: str):
    l = g.db.one("SELECT * FROM lists WHERE id = ?", [lid])
    if not l:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd = {k: str(d[k]).strip() for k in ("name", "description", "category") if k in d}
    if "name" in upd and not upd["name"]:
        raise ApiError(422, "INVALID", "Name is required.")
    if "values" in d:
        seen = set()
        existing = {v["id"]: v for v in g.db.all("SELECT * FROM list_values WHERE list_id = ?", [lid])}
        keep = set()
        for i, v in enumerate(d["values"]):
            val = str(v.get("value", "")).strip()
            if not val:
                continue
            if val in seen:
                raise ApiError(422, "DUPLICATE_VALUE", f"Value '{val}' appears more than once. Values must be unique.")
            seen.add(val)
            row = {"list_id": lid, "value": val, "description": str(v.get("description", "") or ""),
                   "colour": str(v.get("colour", "") or ""), "active": 1 if v.get("active", True) else 0, "sort": i}
            if v.get("id") in existing:
                g.db.update("list_values", v["id"], row)
                keep.add(v["id"])
            else:
                g.db.insert("list_values", {"id": new_id(), **row})
        removed = [existing[i] for i in existing if i not in keep]
        for r in removed:
            if _value_in_use(lid, r["value"]):
                raise ApiError(409, "IN_USE", f"Value '{r['value']}' is used in records. Untick it to hide it instead.")
            g.db.execute("DELETE FROM list_values WHERE id = ?", [r["id"]])
    upd["updated_at"] = now()
    g.db.update("lists", lid, upd)
    return jsonify(list_dict(g.db.one("SELECT * FROM lists WHERE id = ?", [lid])))


def _value_in_use(list_id: str, value: str) -> bool:
    field_ids = set()
    col_ids = set()
    for h in g.db.all("SELECT fields FROM headers"):
        field_ids |= {f["id"] for f in loads(h["fields"], []) if f.get("list_id") == list_id}
    for t in g.db.all("SELECT columns FROM table_defs"):
        col_ids |= {c["id"] for c in loads(t["columns"], []) if c.get("list_id") == list_id}
    if field_ids:
        for h in g.db.all("SELECT header_values FROM holes"):
            hv = loads(h["header_values"], {})
            if any(hv.get(fid) == value for fid in field_ids):
                return True
    if col_ids:
        for r in g.db.all("SELECT vals FROM table_rows"):
            rv = loads(r["vals"], {})
            if any(rv.get(cid) == value for cid in col_ids):
                return True
    return False


@bp.delete("/config/lists/<lid>")
@admin_required
def delete_list(lid: str):
    if list_usage(lid):
        raise ApiError(409, "IN_USE", "This list is used elsewhere and cannot be deleted.")
    g.db.execute("DELETE FROM list_values WHERE list_id = ?", [lid])
    g.db.execute("DELETE FROM lists WHERE id = ?", [lid])
    return jsonify(ok=True)


# ---------------------------------------------------------------- headers
@bp.get("/config/headers")
@admin_required
def headers():
    return jsonify(items=[header_def(g.db, h["id"]) for h in g.db.all("SELECT id FROM headers ORDER BY name")])


@bp.get("/config/headers/<hid>")
@admin_required
def get_header(hid: str):
    h = header_def(g.db, hid)
    if not h:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    h["usedIn"] = [{"type": "activity", "name": a["name"]}
                   for a in g.db.all("SELECT name FROM activities WHERE header_id = ?", [hid])]
    return jsonify(h)


@bp.post("/config/headers")
@admin_required
def create_header():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if g.db.one("SELECT id FROM headers WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "A header with this name already exists.")
    t = now()
    h = {"id": new_id(), "name": name, "category": d.get("category", ""), "description": d.get("description", ""),
         "fields": dumps(_clean_defs(d.get("fields", []), FIELD_TYPES, "field")), "created_at": t, "updated_at": t}
    g.db.insert("headers", h)
    return jsonify(header_def(g.db, h["id"])), 201


@bp.put("/config/headers/<hid>")
@admin_required
def save_header(hid: str):
    if not g.db.one("SELECT id FROM headers WHERE id = ?", [hid]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd = {k: str(d[k]).strip() for k in ("name", "category", "description") if k in d}
    if "fields" in d:
        upd["fields"] = dumps(_clean_defs(d["fields"], FIELD_TYPES, "field"))
    upd["updated_at"] = now()
    g.db.update("headers", hid, upd)
    return jsonify(header_def(g.db, hid))


@bp.delete("/config/headers/<hid>")
@admin_required
def delete_header(hid: str):
    if g.db.one("SELECT id FROM activities WHERE header_id = ?", [hid]):
        raise ApiError(409, "IN_USE", "This header is used by an activity and cannot be deleted.")
    g.db.execute("DELETE FROM headers WHERE id = ?", [hid])
    return jsonify(ok=True)


# ---------------------------------------------------------------- tables
def table_used(tid: str) -> list[dict]:
    return [{"type": "activity", "name": a["name"]} for a in g.db.all("SELECT name, table_ids FROM activities")
            if tid in loads(a["table_ids"], [])]


@bp.get("/config/tables")
@admin_required
def tables():
    return jsonify(items=[serialize_table(t) for t in g.db.all("SELECT * FROM table_defs ORDER BY name")])


@bp.get("/config/tables/<tid>")
@admin_required
def get_table(tid: str):
    t = g.db.one("SELECT * FROM table_defs WHERE id = ?", [tid])
    if not t:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    out = serialize_table(t)
    out["usedIn"] = table_used(tid)
    return jsonify(out)


def _table_fields(d: dict) -> dict:
    out = {}
    for k in ("name", "label", "category", "description"):
        if k in d:
            out[k] = str(d[k]).strip()
    if "rule_type" in d:
        if d["rule_type"] not in ("interval", "depth", "data"):
            raise ApiError(422, "INVALID", "Type must be Interval, Depth or Data.")
        out["rule_type"] = d["rule_type"]
    if "special_type" in d:
        out["special_type"] = d["special_type"] if d["special_type"] in ("none", "lithology", "survey", "samples") else "none"
    for k in ("allow_gaps", "allow_overlaps", "allow_duplicates", "link_lithology", "determines_depth"):
        if k in d:
            out[k] = 1 if d[k] else 0
    if "overlap_policy" in d:
        out["overlap_policy"] = "reject" if d["overlap_policy"] == "reject" else "error"
    if "columns" in d:
        out["columns"] = dumps(_clean_defs(d["columns"], COLUMN_TYPES, "column"))
    return out


@bp.post("/config/tables")
@admin_required
def create_table():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Table name is required.")
    if g.db.one("SELECT id FROM table_defs WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "Table name must be unique.")
    t = now()
    row = {"id": new_id(), "name": name, "label": name, "category": "", "description": "", "rule_type": "interval",
           "special_type": "none", "allow_gaps": 0, "allow_overlaps": 0, "allow_duplicates": 0,
           "overlap_policy": "error", "columns": "[]", "created_at": t, "updated_at": t}
    row.update(_table_fields(d))
    row["label"] = row["label"] or name
    g.db.insert("table_defs", row)
    return jsonify(serialize_table(row)), 201


@bp.put("/config/tables/<tid>")
@admin_required
def save_table(tid: str):
    t = g.db.one("SELECT * FROM table_defs WHERE id = ?", [tid])
    if not t:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd = _table_fields(d)
    if "rule_type" in upd and upd["rule_type"] != t["rule_type"] and table_used(tid):
        raise ApiError(409, "TYPE_LOCKED", "Type can't be changed for tables used in activities.")
    if "columns" in upd:
        old_types = {c["id"]: c["type"] for c in loads(t["columns"], [])}
        for c in loads(upd["columns"], []):
            if c["id"] in old_types and old_types[c["id"]] != c["type"] and \
                    g.db.one("SELECT id FROM table_rows WHERE table_id = ? LIMIT 1", [tid]):
                raise ApiError(409, "TYPE_LOCKED", f"Column type of {c['name']} can't change once data exists.")
    upd["updated_at"] = now()
    g.db.update("table_defs", tid, upd)
    return jsonify(serialize_table(g.db.one("SELECT * FROM table_defs WHERE id = ?", [tid])))


@bp.delete("/config/tables/<tid>")
@admin_required
def delete_table(tid: str):
    if table_used(tid):
        raise ApiError(409, "IN_USE", "This table is used by an activity and cannot be deleted.")
    g.db.execute("DELETE FROM table_defs WHERE id = ?", [tid])
    return jsonify(ok=True)


# ---------------------------------------------------------------- activities
@bp.get("/config/activities")
@admin_required
def activities():
    return jsonify(items=[serialize_activity(a) for a in g.db.all("SELECT * FROM activities ORDER BY name")])


@bp.get("/config/activities/<aid>")
@admin_required
def get_activity(aid: str):
    a = g.db.one("SELECT * FROM activities WHERE id = ?", [aid])
    if not a:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    out = serialize_activity(a)
    out["usedIn"] = [{"type": "project", "name": p["name"]} for p in g.db.all(
        "SELECT p.name FROM projects p JOIN project_activities pa ON pa.project_id = p.id WHERE pa.activity_id = ?", [aid])]
    return jsonify(out)


def _activity_fields(d: dict) -> dict:
    out = {}
    for k in ("name", "category", "description", "target_depth", "prefix"):
        if k in d:
            out[k] = str(d[k] or "").strip()
    if "header_id" in d:
        if d["header_id"] and not g.db.one("SELECT id FROM headers WHERE id = ?", [d["header_id"]]):
            raise ApiError(422, "INVALID", "Unknown header.")
        out["header_id"] = d["header_id"] or None
    if "table_ids" in d:
        ids = [t for t in d["table_ids"] if g.db.one("SELECT id FROM table_defs WHERE id = ?", [t])]
        out["table_ids"] = dumps(ids)
    for k in ("auto_increment", "negative_dip_down"):
        if k in d:
            out[k] = 1 if d[k] else 0
    if "sampling" in d:
        out["sampling"] = dumps(_clean_sampling(d["sampling"], d.get("table_ids")))
    return out


def _clean_sampling(s, table_ids=None) -> dict:
    if not isinstance(s, dict):
        raise ApiError(422, "INVALID", "sampling must be an object.")
    out: dict = {}
    for k in ("sampleTypes", "controlTypes"):
        vals = []
        for v in s.get(k) or []:
            v = str(v).strip()[:50]
            if v and v.lower() not in (x.lower() for x in vals):
                vals.append(v)
        out[k] = vals
    clash = {v.lower() for v in out["sampleTypes"]} & {v.lower() for v in out["controlTypes"]}
    if clash:
        raise ApiError(422, "INVALID", f"{sorted(clash)[0]} can't be both a sample type and a control type.")
    for k in ("primaryFlows", "secondaryFlows"):
        ids = list(dict.fromkeys(str(x) for x in s.get(k) or []))
        for wid in ids:
            if not g.db.one("SELECT id FROM workflows WHERE id = ?", [wid]):
                raise ApiError(422, "INVALID", "Unknown analysis flow.")
        out[k] = ids
    if set(out["primaryFlows"]) & set(out["secondaryFlows"]):
        raise ApiError(422, "INVALID", "A flow can't be both primary and secondary.")
    ranked = []
    for r in s.get("rankedColumns") or []:
        tid, cid = (r or {}).get("tableId"), (r or {}).get("columnId")
        t = g.db.one("SELECT columns FROM table_defs WHERE id = ?", [tid or ""])
        if not t or cid not in {c["id"] for c in loads(t["columns"], [])}:
            raise ApiError(422, "INVALID", "Ranked columns must be columns of the activity's tables.")
        if table_ids is not None and tid not in table_ids:
            raise ApiError(422, "INVALID", "Ranked columns must be columns of the activity's tables.")
        if {"tableId": tid, "columnId": cid} not in ranked:
            ranked.append({"tableId": tid, "columnId": cid})
    out["rankedColumns"] = ranked
    return out


@bp.post("/config/activities")
@admin_required
def create_activity():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if g.db.one("SELECT id FROM activities WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "An activity with this name already exists.")
    t = now()
    row = {"id": new_id(), "name": name, "category": "", "description": "", "type": d.get("type", "drillhole"),
           "target_depth": "", "header_id": None, "table_ids": "[]", "auto_increment": 1, "prefix": "MX",
           "next_number": 0, "negative_dip_down": 0, "created_at": t, "updated_at": t}
    row.update(_activity_fields(d))
    g.db.insert("activities", row)
    return jsonify(serialize_activity(row)), 201


@bp.put("/config/activities/<aid>")
@admin_required
def save_activity(aid: str):
    if not g.db.one("SELECT id FROM activities WHERE id = ?", [aid]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    upd = _activity_fields(request.get_json(silent=True) or {})
    upd["updated_at"] = now()
    g.db.update("activities", aid, upd)
    return jsonify(serialize_activity(g.db.one("SELECT * FROM activities WHERE id = ?", [aid])))


@bp.delete("/config/activities/<aid>")
@admin_required
def delete_activity(aid: str):
    if g.db.one("SELECT 1 AS x FROM project_activities WHERE activity_id = ?", [aid]):
        raise ApiError(409, "IN_USE", "This activity is used by a project and cannot be deleted.")
    g.db.execute("DELETE FROM activities WHERE id = ?", [aid])
    return jsonify(ok=True)


# ---------------------------------------------------------------- fields (library view)
@bp.get("/config/fields")
@admin_required
def fields():
    """Every field and column defined in headers and tables, with where it is used."""
    lists = {l["id"]: l["name"] for l in g.db.all("SELECT id, name FROM lists")}
    items = []
    for h in g.db.all("SELECT * FROM headers ORDER BY name"):
        for f in loads(h["fields"], []):
            items.append({"id": f["id"], "name": f["name"], "type": f["type"], "required": bool(f.get("required")),
                          "list": lists.get(f.get("list_id"), ""), "usedIn": {"type": "header", "id": h["id"], "name": h["name"]},
                          "min": f.get("min"), "max": f.get("max")})
    for t in g.db.all("SELECT * FROM table_defs ORDER BY name"):
        for c in loads(t["columns"], []):
            items.append({"id": c["id"], "name": c["name"], "type": c["type"], "required": bool(c.get("required")),
                          "list": lists.get(c.get("list_id"), ""), "usedIn": {"type": "table", "id": t["id"], "name": t["name"]},
                          "min": c.get("min"), "max": c.get("max")})
    q = (request.args.get("q") or "").lower()
    if q:
        items = [i for i in items if q in i["name"].lower()]
    return jsonify(items=sorted(items, key=lambda i: i["name"].lower()))



# ---------------------------------------------------------------- validation rules
def _rule_target(scope: str, target_id: str) -> tuple[dict, set[str], list[dict]]:
    from ..domain.rules import input_names_for_table
    if scope == "table":
        t = g.db.one("SELECT * FROM table_defs WHERE id = ?", [target_id])
        if not t:
            raise ApiError(422, "INVALID", "Choose a table.")
        st = serialize_table(t)
        return st, input_names_for_table(st), st["columns"]
    if scope == "header":
        h = header_def(g.db, target_id)
        if not h:
            raise ApiError(422, "INVALID", "Choose a header.")
        return h, {f["name"] for f in h["fields"]}, h["fields"]
    raise ApiError(422, "INVALID", "Scope must be table or header.")


def rule_dict(r: dict) -> dict:
    tgt = g.db.one("SELECT name FROM table_defs WHERE id = ?", [r["target_id"]]) if r["scope"] == "table" else \
        g.db.one("SELECT name FROM headers WHERE id = ?", [r["target_id"]])
    return {"id": r["id"], "name": r["name"], "description": r["description"] or "", "scope": r["scope"],
            "targetId": r["target_id"], "targetName": tgt["name"] if tgt else "", "formula": r["formula"],
            "severity": r["severity"], "message": r["message"] or "", "field": r["field"] or "", "active": bool(r["active"]),
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _rule_fields(d: dict, current: dict | None = None) -> dict:
    from ..domain import formula as F
    scope = d.get("scope", current["scope"] if current else "table")
    target = d.get("targetId", current["target_id"] if current else "")
    _, inputs, defs = _rule_target(scope, target)
    src = d.get("formula", current["formula"] if current else "")
    problems = F.check(src, inputs)
    if problems:
        raise ApiError(422, "INVALID_FORMULA", problems[0], errors=[{"message": p} for p in problems])
    out = {"scope": scope, "target_id": target, "formula": src.strip()}
    if "name" in d:
        out["name"] = str(d["name"]).strip()
        if not out["name"]:
            raise ApiError(422, "INVALID", "Name is required.")
    for k in ("description", "message"):
        if k in d:
            out[k] = str(d[k] or "").strip()
    if "severity" in d:
        if d["severity"] not in ("block", "error", "warning"):
            raise ApiError(422, "INVALID", "Severity must be Block, Error or Warning.")
        out["severity"] = d["severity"]
    if "field" in d:
        valid = {x["id"] for x in defs} | {"from", "to"}
        out["field"] = d["field"] if d["field"] in valid else ""
    if "active" in d:
        out["active"] = 1 if d["active"] else 0
    return out


@bp.get("/config/validations")
@admin_required
def validations():
    return jsonify(items=[rule_dict(r) for r in g.db.all("SELECT * FROM validation_rules ORDER BY name")])


@bp.post("/config/validations/check")
@admin_required
def check_formula():
    """Editor feedback: syntax, unknown inputs, and the inputs/functions available."""
    from ..domain import formula as F
    d = request.get_json(silent=True) or {}
    _, inputs, _ = _rule_target(d.get("scope", "table"), d.get("targetId", ""))
    return jsonify(problems=F.check(d.get("formula", ""), inputs), inputs=sorted(inputs),
                   functions=sorted(k for k in F.FUNCS))


@bp.post("/config/validations")
@admin_required
def create_validation():
    d = request.get_json(silent=True) or {}
    t = now()
    row = {"id": new_id(), "name": "", "description": "", "severity": "error", "message": "", "field": "", "active": 1,
           "created_at": t, "updated_at": t}
    row.update(_rule_fields({"name": d.get("name", ""), **d}))
    g.db.insert("validation_rules", row)
    return jsonify(rule_dict(row)), 201


@bp.put("/config/validations/<rid>")
@admin_required
def save_validation(rid: str):
    r = g.db.one("SELECT * FROM validation_rules WHERE id = ?", [rid])
    if not r:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    upd = _rule_fields(request.get_json(silent=True) or {}, r)
    upd["updated_at"] = now()
    g.db.update("validation_rules", rid, upd)
    return jsonify(rule_dict(g.db.one("SELECT * FROM validation_rules WHERE id = ?", [rid])))


@bp.delete("/config/validations/<rid>")
@admin_required
def delete_validation(rid: str):
    g.db.execute("DELETE FROM validation_rules WHERE id = ?", [rid])
    return jsonify(ok=True)


# ---------------------------------------------------------------- clone + list CSV
def _copy_name(table: str, name: str) -> str:
    base, n = f"Copy of {name}", 1
    cand = base
    while g.db.one(f"SELECT id FROM {table} WHERE LOWER(name) = ?", [cand.lower()]):
        n += 1
        cand = f"{base} ({n})"
    return cand


@bp.post("/config/<kind>/<oid>/clone")
@admin_required
def clone_config(kind: str, oid: str):
    """Overflow → Clone for lists, tables, headers and activities (configuration only, never data)."""
    table = {"lists": "lists", "tables": "table_defs", "headers": "headers", "activities": "activities"}.get(kind)
    if not table:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    src = g.db.one(f"SELECT * FROM {table} WHERE id = ?", [oid])
    if not src:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    t = now()
    row = {**src, "id": new_id(), "name": _copy_name(table, src["name"]), "created_at": t, "updated_at": t}
    if kind == "tables":
        row["label"] = row["name"]
        cols = loads(src["columns"], [])
        for c in cols:
            c["id"] = new_id()          # new stable ids: the copy is an independent table
        row["columns"] = dumps(cols)
    if kind == "headers":
        fields = loads(src["fields"], [])
        for f in fields:
            f["id"] = new_id()
        row["fields"] = dumps(fields)
    if kind == "activities":
        row["next_number"] = 0
    g.db.insert(table, row)
    if kind == "lists":
        for v in g.db.all("SELECT * FROM list_values WHERE list_id = ?", [oid]):
            g.db.insert("list_values", {**v, "id": new_id(), "list_id": row["id"]})
    return jsonify(id=row["id"], name=row["name"]), 201


@bp.get("/config/lists/<lid>/export")
@admin_required
def export_list(lid: str):
    import csv as _csv
    import io as _io
    from flask import Response
    l = g.db.one("SELECT * FROM lists WHERE id = ?", [lid])
    if not l:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    buf = _io.StringIO()
    w = _csv.writer(buf, lineterminator="\r\n")
    w.writerow(["Value", "Description", "Colour", "Active"])
    for v in g.db.all("SELECT * FROM list_values WHERE list_id = ? ORDER BY sort", [lid]):
        w.writerow([v["value"], v["description"] or "", v["colour"] or "", "TRUE" if v["active"] else "FALSE"])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": content_disposition(f"List Export - {l['name']}.csv")})


@bp.post("/config/lists/<lid>/import")
@admin_required
def import_list(lid: str):
    """CSV Value,Description[,Colour,Active]: new values are added, existing values updated (merge)."""
    from ..jobs import read_csv
    if not g.db.one("SELECT id FROM lists WHERE id = ?", [lid]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    f = request.files.get("file")
    if not f:
        raise ApiError(422, "INVALID", "Choose a .csv file.")
    rows = read_csv(f.read())
    if not rows:
        raise ApiError(422, "INVALID", "The file is empty.")
    head = [h.strip().lower() for h in rows[0]]
    has_head = "value" in head
    idx = {k: head.index(k) for k in ("value", "description", "colour", "color", "active") if k in head} if has_head else {"value": 0, "description": 1, "colour": 2}
    if "color" in idx and "colour" not in idx:
        idx["colour"] = idx["color"]
    existing = {v["value"]: v for v in g.db.all("SELECT * FROM list_values WHERE list_id = ?", [lid])}
    sort = len(existing)
    added = updated = 0
    for r in rows[1:] if has_head else rows:
        get = lambda k: (r[idx[k]].strip() if k in idx and idx[k] < len(r) else "")  # noqa: E731
        val = get("value")
        if not val:
            continue
        rec = {"description": get("description"), "colour": get("colour")}
        if "active" in idx:
            rec["active"] = 0 if get("active").lower() in ("false", "no", "0", "n") else 1
        if val in existing:
            g.db.update("list_values", existing[val]["id"], rec)
            updated += 1
        else:
            g.db.insert("list_values", {"id": new_id(), "list_id": lid, "value": val, "active": rec.pop("active", 1), "sort": sort, **rec})
            existing[val] = {"id": None}
            sort += 1
            added += 1
    g.db.update("lists", lid, {"updated_at": now()})
    emit(g.db, g.user, "list.imported", f"Imported list values ({added} added, {updated} updated)")
    return jsonify(added=added, updated=updated, list=list_dict(g.db.one("SELECT * FROM lists WHERE id = ?", [lid])))


# ---------------------------------------------------------------- categories (Account → Categories)
@bp.get("/config/categories")
@admin_required
def categories():
    """Named categories used to organise lists, tables, headers and activities (with usage counts)."""
    names = {r["name"]: 0 for r in g.db.all("SELECT name FROM categories ORDER BY name")}
    for t in ("lists", "table_defs", "headers", "activities"):
        for r in g.db.all(f"SELECT category FROM {t} WHERE category IS NOT NULL AND category != ''"):
            names[r["category"]] = names.get(r["category"], 0) + 1
    return jsonify(items=[{"name": n, "used": c} for n, c in sorted(names.items(), key=lambda x: x[0].lower())])


@bp.post("/config/categories")
@admin_required
def create_category():
    name = str((request.get_json(silent=True) or {}).get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if not g.db.one("SELECT name FROM categories WHERE LOWER(name) = ?", [name.lower()]):
        g.db.insert("categories", {"name": name, "created_at": now()})
    return jsonify(name=name), 201


@bp.post("/config/categories/rename")
@admin_required
def rename_category():
    d = request.get_json(silent=True) or {}
    old, new = str(d.get("from", "")).strip(), str(d.get("to", "")).strip()
    if not old or not new:
        raise ApiError(422, "INVALID", "Both names are required.")
    for t in ("lists", "table_defs", "headers", "activities"):
        g.db.execute(f"UPDATE {t} SET category = ? WHERE category = ?", [new, old])
    g.db.execute("DELETE FROM categories WHERE name = ?", [old])
    if not g.db.one("SELECT name FROM categories WHERE name = ?", [new]):
        g.db.insert("categories", {"name": new, "created_at": now()})
    return jsonify(ok=True)


@bp.delete("/config/categories/<path:name>")
@admin_required
def delete_category(name: str):
    for t in ("lists", "table_defs", "headers", "activities"):
        if g.db.one(f"SELECT id FROM {t} WHERE category = ? LIMIT 1", [name]):
            raise ApiError(409, "IN_USE", "This category is in use. Rename it or change the items first.")
    g.db.execute("DELETE FROM categories WHERE name = ?", [name])
    return jsonify(ok=True)
