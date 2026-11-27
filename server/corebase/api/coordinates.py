"""Grids (coordinate reference systems) and drill-hole collar coordinates."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import new_id, now
from ..domain import validation as V
from ..errors import ApiError
from ..security import admin_required, login_required, require_hole

bp = Blueprint("coordinates", __name__)


def grid_dict(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "code": r["code"] or "", "proj4": r["proj4"] or "",
            "geographic": bool(r["geographic"]), "createdOn": r["created_at"]}


def coords_of(db, hole_id: str) -> dict | None:
    c = db.one("SELECT * FROM hole_coordinates WHERE hole_id = ?", [hole_id])
    if not c:
        return None
    gr = db.one("SELECT * FROM grids WHERE id = ?", [c["grid_id"]]) if c["grid_id"] else None
    return {"gridId": c["grid_id"], "grid": grid_dict(gr) if gr else None, "x": c["x"], "y": c["y"], "z": c["z"],
            "modifiedOn": c["updated_at"]}


def check_coords(grid: dict | None, x, y, z) -> list[dict]:
    """Return issues (same shape as header issues)."""
    issues = []
    names = ("Longitude", "Latitude") if grid and grid["geographic"] else ("Easting", "Northing")
    vals = {}
    for key, label, v in (("x", names[0], x), ("y", names[1], y), ("z", "Elevation", z)):
        if V.is_empty(v):
            if key != "z":
                issues.append({"field": key, "code": "REQUIRED", "message": f"{label} is required", "severity": "error"})
            continue
        try:
            vals[key] = V.to_decimal(v)
        except ValueError:
            issues.append({"field": key, "code": "TYPE_NUMERIC", "message": f"{label} must be a number", "severity": "error"})
    if not grid:
        issues.append({"field": "grid", "code": "REQUIRED", "message": "Grid is required", "severity": "error"})
    elif grid["geographic"]:
        if "x" in vals and not -180 <= vals["x"] <= 180:
            issues.append({"field": "x", "code": "RANGE", "message": "Longitude must be between -180 and 180", "severity": "error"})
        if "y" in vals and not -90 <= vals["y"] <= 90:
            issues.append({"field": "y", "code": "RANGE", "message": "Latitude must be between -90 and 90", "severity": "error"})
    return issues


def save_coords(db, user: dict, hole_id: str, grid_id: str | None, x, y, z) -> None:
    norm = lambda v: None if V.is_empty(v) else (V.fmt(V.to_decimal(v)) if _num(v) else str(v))  # noqa: E731
    row = {"grid_id": grid_id, "x": norm(x), "y": norm(y), "z": norm(z), "updated_by": user["id"], "updated_at": now()}
    if db.one("SELECT hole_id FROM hole_coordinates WHERE hole_id = ?", [hole_id]):
        db.execute("UPDATE hole_coordinates SET grid_id = ?, x = ?, y = ?, z = ?, updated_by = ?, updated_at = ? WHERE hole_id = ?",
                   [row["grid_id"], row["x"], row["y"], row["z"], row["updated_by"], row["updated_at"], hole_id])
    else:
        db.insert("hole_coordinates", {"hole_id": hole_id, **row})


def _num(v) -> bool:
    try:
        V.to_decimal(v)
        return True
    except ValueError:
        return False


@bp.get("/grids")
@login_required
def grids():
    return jsonify(items=[grid_dict(r) for r in g.db.all("SELECT * FROM grids ORDER BY name")])


@bp.post("/config/grids")
@admin_required
def create_grid():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if g.db.one("SELECT id FROM grids WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "A grid with this name already exists.")
    r = {"id": new_id(), "name": name, "code": str(d.get("code", "")).strip(), "proj4": str(d.get("proj4", "")).strip(),
         "geographic": 1 if d.get("geographic") else 0, "created_at": now()}
    g.db.insert("grids", r)
    return jsonify(grid_dict(r)), 201


@bp.delete("/config/grids/<gid>")
@admin_required
def delete_grid(gid: str):
    if g.db.one("SELECT hole_id FROM hole_coordinates WHERE grid_id = ? LIMIT 1", [gid]):
        raise ApiError(409, "IN_USE", "This grid is used by drill hole coordinates and cannot be deleted.")
    g.db.execute("DELETE FROM grids WHERE id = ?", [gid])
    return jsonify(ok=True)


@bp.get("/holes/<hid>/coordinates")
@login_required
def get_coords(hid: str):
    require_hole(hid)
    return jsonify(coords_of(g.db, hid))


@bp.put("/holes/<hid>/coordinates")
@login_required
def put_coords(hid: str):
    """Autosave of the Coordinates sheet. Values with issues are saved and flagged (like the header)."""
    hole, _ = require_hole(hid, "edit")
    from .holes import check_assignment
    check_assignment(hole)
    if hole["state"] != "active":
        raise ApiError(423, "LOCKED", f"This hole is {hole['state']} and cannot be edited.")
    d = request.get_json(silent=True) or {}
    gr = g.db.one("SELECT * FROM grids WHERE id = ?", [d.get("gridId")]) if d.get("gridId") else None
    if d.get("gridId") and not gr:
        raise ApiError(422, "INVALID", "Unknown grid.")
    save_coords(g.db, g.user, hid, gr["id"] if gr else None, d.get("x"), d.get("y"), d.get("z"))
    return jsonify(coordinates=coords_of(g.db, hid), issues=check_coords(gr, d.get("x"), d.get("y"), d.get("z")))


@bp.get("/holes/<hid>/trace")
@login_required
def trace(hid: str):
    """3D trace from collar + Survey table (minimum curvature)."""
    from ..domain.desurvey import Station, desurvey
    from ..services import activity_bundle, rows_for
    from ..db import loads
    hole, _ = require_hole(hid)
    b = activity_bundle(g.db, hole["activity_id"])
    co = coords_of(g.db, hid)
    stations, max_depth = [], 0.0
    survey = next((t for t in b["tables"] if t["special_type"] == "survey"), None)
    for t in b["tables"]:
        for r in rows_for(g.db, hid, t["id"]):
            for v in (r["depth_from"], r["depth_to"]):
                try:
                    max_depth = max(max_depth, float(v))
                except (TypeError, ValueError):
                    pass
    if survey:
        dip_c = next((c for c in survey["columns"] if c["name"].lower() == "dip"), None)
        az_c = next((c for c in survey["columns"] if c["name"].lower().startswith("azi")), None)
        for r in rows_for(g.db, hid, survey["id"]):
            vals = loads(r["vals"], {})
            try:
                stations.append(Station(float(r["depth_from"]), float(vals[dip_c["id"]]), float(vals[az_c["id"]])))
            except (TypeError, ValueError, KeyError):
                continue
    projected = bool(co and co.get("grid") and not co["grid"]["geographic"])
    collar = (0.0, 0.0, 0.0)
    if projected:
        try:
            collar = (float(co["x"]), float(co["y"]), float(co["z"] or 0))
        except (TypeError, ValueError):
            projected = False
    pts = desurvey(collar, stations, max_depth or None, bool(b["activity"]["negative_dip_down"]))
    return jsonify(projected=projected, stations=len(stations),
                   points=[{"depth": round(d, 3), "x": round(x, 3), "y": round(y, 3), "z": round(z, 3)} for d, x, y, z in pts])
