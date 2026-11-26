"""Striplog: per-activity layout (columns + display mode) and the data to draw it."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, now
from ..errors import ApiError
from ..security import login_required, require_hole
from ..services import activity_bundle, hole_path, rows_for

bp = Blueprint("striplog", __name__)


def _layout(activity_id: str) -> dict:
    r = g.db.one("SELECT layout FROM striplog_layouts WHERE activity_id = ?", [activity_id])
    return loads(r["layout"], {"columns": []}) if r else {"columns": []}


@bp.get("/holes/<hid>/striplog")
@login_required
def get_striplog(hid: str):
    hole, project = require_hole(hid)
    from ..services import visible_bundle
    b = visible_bundle(g.db, hole["activity_id"], g.user)
    tables = [t for t in b["tables"] if t["rule_type"] in ("interval", "depth")]
    data = {}
    for t in tables:
        data[t["id"]] = [{"from": r["depth_from"], "to": r["depth_to"], "values": loads(r["vals"], {})}
                         for r in rows_for(g.db, hid, t["id"]) if r["depth_from"] is not None]
    return jsonify(title=hole_path(g.db, hole), holeNumber=hole["hole_number"], layout=_layout(hole["activity_id"]),
                   tables=tables, lists=b["lists"], rows=data, canEdit=project["_role"] != "reader")


@bp.put("/holes/<hid>/striplog")
@login_required
def save_striplog(hid: str):
    hole, _ = require_hole(hid, "edit")
    b = activity_bundle(g.db, hole["activity_id"])
    valid = {(t["id"], c["id"]) for t in b["tables"] if t["rule_type"] in ("interval", "depth") for c in t["columns"]}
    cols = []
    for c in (request.get_json(silent=True) or {}).get("columns") or []:
        if (c.get("tableId"), c.get("columnId")) not in valid:
            raise ApiError(422, "INVALID", "Unknown striplog column.")
        cols.append({"tableId": c["tableId"], "columnId": c["columnId"],
                     "mode": "colours" if c.get("mode") == "colours" else "values"})
    layout = {"columns": cols}
    if g.db.one("SELECT activity_id FROM striplog_layouts WHERE activity_id = ?", [hole["activity_id"]]):
        g.db.execute("UPDATE striplog_layouts SET layout = ?, updated_by = ?, updated_at = ? WHERE activity_id = ?",
                     [dumps(layout), g.user["id"], now(), hole["activity_id"]])
    else:
        g.db.insert("striplog_layouts", {"activity_id": hole["activity_id"], "layout": dumps(layout),
                                         "updated_by": g.user["id"], "updated_at": now()})
    return jsonify(layout=layout)
