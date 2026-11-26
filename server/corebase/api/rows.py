"""Interval/depth/data table rows: read, per-row save (batch), delete, Create Rows."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..domain import validation as V
from ..errors import ApiError
from ..security import login_required, require_hole
from ..services import history, list_values_map, rows_for, table_def, table_state

bp = Blueprint("rows", __name__)


def _table_for(hole: dict, table_id: str) -> dict:
    a = g.db.one("SELECT table_ids FROM activities WHERE id = ?", [hole["activity_id"]])
    if not a or table_id not in loads(a["table_ids"], []):
        raise ApiError(404, "NOT_FOUND", "Table not found for this hole.")
    return table_def(g.db, table_id)


def _gate(hole: dict) -> None:
    if hole["state"] != "active":
        raise ApiError(423, "LOCKED", "Tables can only be edited when the hole is Active.")
    if hole["status"] != "in_progress":
        raise ApiError(409, "NOT_IN_PROGRESS", "Set the hole status to In Progress to edit tables.")


def _clean_vals(table: dict, raw: dict) -> dict:
    defs = {c["id"]: c for c in table["columns"]}
    out = {}
    for cid, v in (raw or {}).items():
        if cid in defs:
            cv = V.coerce_value(defs[cid], v)
            if cv is not None:
                out[cid] = cv
    return out


def _depth(v) -> str | None:
    if V.is_empty(v):
        return None
    try:
        return V.fmt(V.to_decimal(v))
    except ValueError:
        return str(v)


@bp.get("/holes/<hid>/tables/<tid>")
@login_required
def get_table(hid: str, tid: str):
    hole, _ = require_hole(hid)
    return jsonify(table_state(g.db, hid, _table_for(hole, tid)))


@bp.post("/holes/<hid>/tables/<tid>/rows/batch")
@login_required
def batch(hid: str, tid: str):
    """Body: {upserts:[{id?, from, to, values, version?}], deletes:[rowId]}.

    Rows with errors are saved and flagged (reference behaviour). Only BLOCK issues
    (overlap_policy == 'reject') reject the whole batch with 422.
    """
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid)
    d = request.get_json(silent=True) or {}
    existing = {r["id"]: r for r in rows_for(g.db, hid, tid)}
    touched: list[str] = []
    id_map: dict[str, str] = {}
    t = now()
    for rid in d.get("deletes") or []:
        if rid in existing:
            history(g.db, g.user, "row", rid, existing[rid], None)
            g.db.execute("DELETE FROM table_rows WHERE id = ?", [rid])
    for u in d.get("upserts") or []:
        vals = _clean_vals(table, u.get("values"))
        frm, to = _depth(u.get("from")), _depth(u.get("to"))
        if table["rule_type"] != "interval":
            to = None
        if table["rule_type"] == "data":
            frm = None
        rid = u.get("id")
        if rid in existing:
            cur = existing[rid]
            if u.get("version") is not None and int(u["version"]) != cur["version"]:
                raise ApiError(409, "VERSION_CONFLICT", "This row was changed by someone else. Reload the table.")
            upd = {"depth_from": frm, "depth_to": to, "vals": dumps(vals), "version": cur["version"] + 1,
                   "updated_by": g.user["id"], "updated_at": t}
            g.db.update("table_rows", rid, upd)
            history(g.db, g.user, "row", rid, cur, upd)
        else:
            new = new_id()
            if rid:
                id_map[rid] = new
            rid = new
            g.db.insert("table_rows", {"id": rid, "hole_id": hid, "table_id": tid, "depth_from": frm,
                                       "depth_to": to, "vals": dumps(vals), "version": 1,
                                       "created_by": g.user["id"], "created_at": t,
                                       "updated_by": g.user["id"], "updated_at": t})
        touched.append(rid)
    if table["overlap_policy"] == "reject" and touched:
        rows = rows_for(g.db, hid, tid)
        issues = V.validate_rows(table, [V.RowIn(r["id"], r["depth_from"], r["depth_to"], loads(r["vals"], {}))
                                         for r in rows], list_values_map(g.db))
        blocks = [i.as_dict() | {"rowId": rid} for rid in touched for i in issues.get(rid, [])
                  if i.severity == V.BLOCK]
        if blocks:
            raise ApiError(422, "ROW_REJECTED", blocks[0]["message"], errors=blocks)
    g.db.update("holes", hid, {"updated_by": g.user["id"], "updated_at": t})
    out = table_state(g.db, hid, table)
    out["idMap"] = id_map
    return jsonify(out)


@bp.post("/holes/<hid>/tables/<tid>/rows/generate")
@login_required
def generate(hid: str, tid: str):
    """Create Rows modal: Start Depth, End Depth, Interval → appended interval rows."""
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid)
    if table["rule_type"] != "interval":
        raise ApiError(422, "INVALID", "Create Rows is only available for interval tables.")
    d = request.get_json(silent=True) or {}
    try:
        pairs = V.generate_rows(d.get("start"), d.get("end"), d.get("interval"))
    except ValueError as e:
        raise ApiError(422, "INVALID", str(e)) from None
    t = now()
    for f, to in pairs:
        g.db.insert("table_rows", {"id": new_id(), "hole_id": hid, "table_id": tid, "depth_from": f,
                                   "depth_to": to, "vals": "{}", "version": 1, "created_by": g.user["id"],
                                   "created_at": t, "updated_by": g.user["id"], "updated_at": t})
    return jsonify(table_state(g.db, hid, table))
