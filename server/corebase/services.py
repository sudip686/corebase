"""Shared helpers: config loading, events, history, hole serialization."""
from __future__ import annotations

from typing import Any

from .db import Session, dumps, loads, new_id, now
from .domain import validation as V


# ---------------------------------------------------------------- configuration
def list_values_map(db: Session, active_only: bool = True) -> dict[str, set[str]]:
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
            "created_at": a["created_at"], "updated_at": a["updated_at"]}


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
def header_issues(db: Session, hole: dict, header: dict | None = None) -> list[V.Issue]:
    if header is None:
        a = db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
        header = header_def(db, a["header_id"] if a else None) or {"fields": []}
    return V.validate_header(header["fields"], loads(hole["header_values"], {}), list_values_map(db))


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


def table_state(db: Session, hole_id: str, table: dict) -> dict:
    rows = rows_for(db, hole_id, table["id"])
    rin = [V.RowIn(r["id"], r["depth_from"], r["depth_to"], loads(r["vals"], {})) for r in rows]
    issues = V.validate_rows(table, rin, list_values_map(db))
    out_rows = []
    for r in rows:
        out_rows.append({"id": r["id"], "from": r["depth_from"] or "", "to": r["depth_to"] or "",
                         "values": loads(r["vals"], {}), "version": r["version"],
                         "issues": [i.as_dict() for i in issues.get(r["id"], [])],
                         "createdBy": user_name(db, r["created_by"]), "createdOn": r["created_at"],
                         "modifiedBy": user_name(db, r["updated_by"]), "modifiedOn": r["updated_at"]})
    return {"table": table, "rows": out_rows, "summary": V.summary(table, rin, issues)}
