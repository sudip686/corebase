"""Shared helpers: config loading, events, history, hole serialization."""
from __future__ import annotations

from typing import Any

from .db import Session, dumps, loads, new_id, now
from .domain import validation as V


# ---------------------------------------------------------------- configuration
def list_values_map(db: Session, active_only: bool = False) -> dict[str, set[str]]:
    """List values for validation. Stored data validates against ALL values (BR-LST-02: hiding a value
    only removes it from pickers); imports of new data pass active_only=True."""
    sql = "SELECT list_id, value FROM list_values" + (" WHERE active = 1" if active_only else "")
    out: dict[str, set[str]] = {}
    for r in db.all(sql):
        out.setdefault(r["list_id"], set()).add(r["value"])
    return out


def list_options(db: Session, list_ids: set[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {lid: [] for lid in list_ids}
    if not list_ids:
        return out
    rows = db.all("SELECT * FROM list_values ORDER BY sort, value")
    for r in rows:
        if r["list_id"] in out:
            out[r["list_id"]].append({"value": r["value"], "description": r["description"] or "",
                                      "colour": r["colour"] or "", "active": bool(r["active"])})
    return out


def table_def(db: Session, table_id: str) -> dict | None:
    t = db.one("SELECT * FROM table_defs WHERE id = ?", [table_id])
    if not t:
        return None
    return serialize_table(t)


def serialize_table(t: dict) -> dict:
    return {"id": t["id"], "name": t["name"], "label": t["label"], "category": t["category"] or "",
            "description": t["description"] or "", "rule_type": t["rule_type"],
            "special_type": t["special_type"], "allow_gaps": bool(t["allow_gaps"]),
            "allow_overlaps": bool(t["allow_overlaps"]), "allow_duplicates": bool(t["allow_duplicates"]),
            "overlap_policy": t["overlap_policy"], "columns": loads(t["columns"], []),
            "link_lithology": bool(t.get("link_lithology")), "determines_depth": bool(t.get("determines_depth")),
            "created_at": t["created_at"], "updated_at": t["updated_at"]}


def header_def(db: Session, header_id: str | None) -> dict | None:
    if not header_id:
        return None
    h = db.one("SELECT * FROM headers WHERE id = ?", [header_id])
    if not h:
        return None
    return {"id": h["id"], "name": h["name"], "category": h["category"] or "",
            "description": h["description"] or "", "fields": loads(h["fields"], []),
            "created_at": h["created_at"], "updated_at": h["updated_at"]}


def serialize_activity(a: dict) -> dict:
    return {"id": a["id"], "name": a["name"], "category": a["category"] or "",
            "description": a["description"] or "", "type": a["type"], "target_depth": a["target_depth"] or "",
            "header_id": a["header_id"], "table_ids": loads(a["table_ids"], []),
            "auto_increment": bool(a["auto_increment"]), "prefix": a["prefix"],
            "next_number": a["next_number"], "negative_dip_down": bool(a["negative_dip_down"]),
            "sampling": activity_sampling(a),
            "created_at": a["created_at"], "updated_at": a["updated_at"]}


SAMPLING_KEYS = ("sampleTypes", "controlTypes", "primaryFlows", "secondaryFlows", "rankedColumns")


def activity_sampling(a: dict) -> dict:
    """OBS-034 Sampling section: Sample Types, Control Sample Types, Primary / Secondary Sample Analysis
    Flows (workflow ids) and Ranked Columns ([{tableId, columnId}])."""
    s = loads(a.get("sampling"), {}) if a.get("sampling") else {}
    return {k: s.get(k) or [] for k in SAMPLING_KEYS}


def table_access(db: Session, user: dict | None, table_id: str) -> str | None:
    """Activity groups: 'rw', 'ro' or None (hidden). Tables without groups follow the project role."""
    if not user or user.get("is_admin"):
        return "rw"
    groups = db.all("SELECT group_id, access FROM table_groups WHERE table_id = ?", [table_id])
    if not groups:
        return "rw"
    mine = {r["group_id"] for r in db.all("SELECT group_id FROM group_members WHERE user_id = ?", [user["id"]])}
    acc = [r["access"] for r in groups if r["group_id"] in mine]
    return "rw" if "rw" in acc else "ro" if acc else None


def visible_bundle(db: Session, activity_id: str, user: dict | None) -> dict:
    """activity_bundle without tables the user may not see; each table gets 'access'."""
    b = activity_bundle(db, activity_id)
    tables = []
    for t in b["tables"]:
        acc = table_access(db, user, t["id"])
        if acc:
            tables.append({**t, "access": acc})
    return {**b, "tables": tables}


def activity_bundle(db: Session, activity_id: str) -> dict:
    """Activity + header def + table defs + list options needed to render a hole."""
    a = db.one("SELECT * FROM activities WHERE id = ?", [activity_id])
    act = serialize_activity(a)
    header = header_def(db, act["header_id"]) or {"id": None, "name": "Header", "fields": []}
    tables = [t for t in (table_def(db, tid) for tid in act["table_ids"]) if t]
    list_ids = {f["list_id"] for f in header["fields"] if f.get("list_id")}
    for t in tables:
        list_ids |= {c["list_id"] for c in t["columns"] if c.get("list_id")}
    return {"activity": act, "header": header, "tables": tables, "lists": list_options(db, list_ids)}


# ---------------------------------------------------------------- events & history
def emit(db: Session, user: dict | None, verb: str, description: str, *, project_id: str | None = None,
         hole_id: str | None = None, target_path: str | None = None, job_id: str | None = None) -> None:
    db.insert("events", {"id": new_id(), "actor_id": user["id"] if user else None,
                         "actor_name": user["name"] if user else "System", "verb": verb,
                         "description": description, "project_id": project_id, "hole_id": hole_id,
                         "target_path": target_path, "job_id": job_id, "created_at": now()})


def history(db: Session, user: dict | None, entity: str, entity_id: str, before: Any, after: Any) -> None:
    db.insert("row_history", {"id": new_id(), "entity": entity, "entity_id": entity_id,
                              "before_json": dumps(before) if before is not None else None,
                              "after_json": dumps(after) if after is not None else None,
                              "changed_by": user["id"] if user else None, "changed_at": now()})


def hole_path(db: Session, hole: dict) -> str:
    p = db.one("SELECT name FROM projects WHERE id = ?", [hole["project_id"]])
    a = db.one("SELECT name FROM activities WHERE id = ?", [hole["activity_id"]])
    return f"{p['name'] if p else ''} / {a['name'] if a else ''} / {hole['hole_number']}"


# ---------------------------------------------------------------- holes
def rules_for(db: Session, scope: str, target_id: str | None) -> list[dict]:
    if not target_id:
        return []
    return db.all("SELECT * FROM validation_rules WHERE scope = ? AND target_id = ? AND active = 1 ORDER BY name",
                  [scope, target_id])


def _hole_header(db: Session, hole: dict, header: dict | None) -> dict:
    if header is None:
        a = db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
        header = header_def(db, a["header_id"] if a else None) or {"id": None, "fields": []}
    return header


def computed_header(db: Session, hole: dict, header: dict | None = None) -> tuple[dict, list[V.Issue], dict]:
    """Header values with calculated fields, rule issues, and values by field name."""
    from .domain.rules import apply_header
    header = _hole_header(db, hole, header)
    vals, rule_issues = apply_header(header["fields"], loads(hole["header_values"], {}), rules_for(db, "header", header.get("id")))
    named = {f["name"]: vals.get(f["id"]) for f in header["fields"]}
    return vals, rule_issues, named


def header_issues(db: Session, hole: dict, header: dict | None = None) -> list[V.Issue]:
    header = _hole_header(db, hole, header)
    vals, rule_issues, _ = computed_header(db, hole, header)
    return V.validate_header(header["fields"], vals, list_values_map(db)) + rule_issues


def user_name(db: Session, user_id: str | None) -> str:
    if not user_id:
        return ""
    u = db.one("SELECT name FROM users WHERE id = ?", [user_id])
    return u["name"] if u else ""


def table_progress(db: Session, hole: dict, header: dict | None = None) -> int:
    """POC progress: % of required header fields filled (docs Q-011 provisional)."""
    if header is None:
        a = db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
        header = header_def(db, a["header_id"] if a else None) or {"fields": []}
    req = [f for f in header["fields"] if f.get("required")]
    if not req:
        return 100
    vals = loads(hole["header_values"], {})
    done = sum(1 for f in req if not V.is_empty(vals.get(f["id"])))
    return round(100 * done / len(req))


def serialize_hole(db: Session, h: dict, *, activity_name: str | None = None, header: dict | None = None) -> dict:
    return {"id": h["id"], "projectId": h["project_id"], "activityId": h["activity_id"],
            "activityName": activity_name if activity_name is not None else
            (db.one("SELECT name FROM activities WHERE id = ?", [h["activity_id"]]) or {}).get("name", ""),
            "holeNumber": h["hole_number"], "status": h["status"], "state": h["state"],
            "headerValues": loads(h["header_values"], {}), "version": h["version"],
            "assignedTo": ({"id": h.get("assigned_to"), "name": user_name(db, h.get("assigned_to"))} if h.get("assigned_to") else None),
            "actualDepth": (lambda d: None if d is None else V.fmt(d))(actual_depth(db, h)),
            "progress": table_progress(db, h, header),
            "createdBy": user_name(db, h["created_by"]), "createdOn": h["created_at"],
            "modifiedBy": user_name(db, h["updated_by"]), "modifiedOn": h["updated_at"]}


def rows_for(db: Session, hole_id: str, table_id: str) -> list[dict]:
    rows = db.all("SELECT * FROM table_rows WHERE hole_id = ? AND table_id = ?", [hole_id, table_id])

    def key(r):
        try:
            f = V.to_decimal(r["depth_from"])
        except ValueError:
            f = None
        try:
            t = V.to_decimal(r["depth_to"])
        except ValueError:
            t = None
        return (f is None, f or 0, t or 0, r["created_at"])
    rows.sort(key=key)
    return rows


def evaluate_table(db: Session, hole_id: str, table: dict, rows: list[dict] | None = None):
    """Rows (with calculated columns) and all issues: built-in rules + custom validation rules."""
    from .domain.rules import apply_table
    rows = rows if rows is not None else rows_for(db, hole_id, table["id"])
    hole = db.one("SELECT * FROM holes WHERE id = ?", [hole_id])
    _, _, named = computed_header(db, hole) if hole else ({}, [], {})
    rin = [V.RowIn(r["id"], r["depth_from"], r["depth_to"], loads(r["vals"], {})) for r in rows]
    rin, rule_issues = apply_table(table, rin, named, rules_for(db, "table", table["id"]))
    issues = V.validate_rows(table, rin, list_values_map(db))
    for rid, lst in rule_issues.items():
        issues.setdefault(rid, []).extend(lst)
    if hole and table.get("rule_type") in ("interval", "depth"):
        _depth_and_litho_rules(db, hole, table, rin, issues)
    if hole and table.get("special_type") == "samples":
        _sample_type_rule(db, hole, table, rin, issues)
    return rin, issues


def _sample_type_rule(db: Session, hole: dict, table: dict, rin: list, issues: dict) -> None:
    """Warning when a sample's type isn't one of the activity's Sample Types / Control Sample Types (OBS-034)."""
    a = db.one("SELECT sampling FROM activities WHERE id = ?", [hole["activity_id"]])
    sm = activity_sampling(a or {})
    allowed = {v.lower() for v in sm["sampleTypes"] + sm["controlTypes"]}
    if not allowed:
        return
    from .api.sampling import _sample_columns
    col = _sample_columns(table)["type"]
    if not col:
        return
    for r in rin:
        v = str(r.vals.get(col) or "").strip()
        if v and v.lower() not in allowed:
            issues.setdefault(r.id, []).append(V.Issue(col, "SAMPLE_TYPE_NOT_SET_UP",
                                                       f"{v} is not a sample or control type of this activity.", V.WARNING, "BR-SMP-TYPE"))


def _activity_tables(db: Session, activity_id: str) -> list[dict]:
    a = db.one("SELECT table_ids FROM activities WHERE id = ?", [activity_id])
    out = []
    for tid in loads(a["table_ids"], []) if a else []:
        t = db.one("SELECT * FROM table_defs WHERE id = ?", [tid])
        if t:
            out.append(serialize_table(t))
    return out


def actual_depth(db: Session, hole: dict, tables: list[dict] | None = None):
    """BR-HOLE-08: max To (or Depth) of the activity's table that 'determines actual depth'; None if none."""
    best = None
    for t in tables if tables is not None else _activity_tables(db, hole["activity_id"]):
        if not t.get("determines_depth"):
            continue
        col = "depth_to" if t["rule_type"] == "interval" else "depth_from"
        for r in db.all(f"SELECT {col} AS d FROM table_rows WHERE hole_id = ? AND table_id = ?", [hole["id"], t["id"]]):
            try:
                v = V.to_decimal(r["d"])
            except ValueError:
                continue
            if v is not None and (best is None or v > best):
                best = v
    return best


def _depth_and_litho_rules(db: Session, hole: dict, table: dict, rin: list, issues: dict) -> None:
    tables = _activity_tables(db, hole["activity_id"])
    # BR-INT-02 (warning): To ≤ actual depth, or the activity's target depth when there is no actual depth
    # C19: the table that defines the actual depth is never checked against it (or against the target depth)
    limit = None if table.get("determines_depth") else actual_depth(db, hole, tables)
    if limit is None and not table.get("determines_depth"):
        a = db.one("SELECT target_depth FROM activities WHERE id = ?", [hole["activity_id"]])
        try:
            limit = V.to_decimal(a["target_depth"]) if a else None
        except ValueError:
            limit = None
    field = "to" if table["rule_type"] == "interval" else "from"
    if limit is not None:
        for r in rin:
            try:
                v = V.to_decimal(r.depth_to if field == "to" else r.depth_from)
            except ValueError:
                continue
            if v is not None and v > limit:
                issues.setdefault(r.id, []).append(V.Issue(field, "BEYOND_DEPTH", f"{'To' if field == 'to' else 'Depth'} is greater than the hole depth ({V.fmt(limit)}).",
                                                           V.WARNING, "BR-INT-02"))
    # BR-INT-07 (warning): boundaries of a table linked to lithology must be lithology boundaries
    if table.get("link_lithology") and table.get("special_type") != "lithology":
        lith = next((t for t in tables if t["special_type"] == "lithology"), None)
        if lith:
            bounds = set()
            for r in db.all("SELECT depth_from, depth_to FROM table_rows WHERE hole_id = ? AND table_id = ?", [hole["id"], lith["id"]]):
                for x in (r["depth_from"], r["depth_to"]):
                    try:
                        d = V.to_decimal(x)
                    except ValueError:
                        d = None
                    if d is not None:
                        bounds.add(d)
            for r in rin:
                for f, raw in (("from", r.depth_from), ("to", r.depth_to if table["rule_type"] == "interval" else None)):
                    try:
                        d = V.to_decimal(raw)
                    except ValueError:
                        continue
                    if d is not None and d not in bounds:
                        issues.setdefault(r.id, []).append(V.Issue(f, "NOT_LITHO_BOUNDARY", f"{'From' if f == 'from' else 'To'} {V.fmt(d)} is not a lithology boundary.",
                                                                   V.WARNING, "BR-INT-07"))


def table_state(db: Session, hole_id: str, table: dict) -> dict:
    rows = rows_for(db, hole_id, table["id"])
    rin, issues = evaluate_table(db, hole_id, table, rows)
    calc = {r.id: r.vals for r in rin}
    out_rows = []
    for r in rows:
        out_rows.append({"id": r["id"], "from": r["depth_from"] or "", "to": r["depth_to"] or "",
                         "values": calc[r["id"]], "version": r["version"],
                         "issues": [i.as_dict() for i in issues.get(r["id"], [])],
                         "createdBy": user_name(db, r["created_by"]), "createdOn": r["created_at"],
                         "modifiedBy": user_name(db, r["updated_by"]), "modifiedOn": r["updated_at"]})
    return {"table": table, "rows": out_rows, "summary": V.summary(table, rin, issues)}
