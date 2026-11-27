"""Drill holes: list, create, header autosave, status/state, rename, delete, header files."""
from __future__ import annotations

import hashlib
import json

from flask import Blueprint, Response, current_app, g, jsonify, request

from ..db import blob, dumps, loads, new_id, now
from ..errors import ApiError
from ..security import login_required, require_hole, require_project
from ..services import (activity_bundle, emit, header_def, header_issues, history, hole_path, user_name,
                        list_values_map, serialize_hole)
from ..domain import validation as V
from .projects import page_args

bp = Blueprint("holes", __name__)

STATUSES = {"new": "New", "in_progress": "In Progress"}
STATES = {"active": "Active", "locked": "Locked", "archived": "Archived"}


def _activity_in_project(project_id: str, activity_id: str) -> dict:
    a = g.db.one("SELECT a.* FROM activities a JOIN project_activities pa ON pa.activity_id = a.id "
                 "WHERE pa.project_id = ? AND a.id = ?", [project_id, activity_id])
    if not a:
        raise ApiError(422, "INVALID", "This activity is not part of the project.")
    return a


def next_hole_number(activity: dict, project_id: str) -> str:
    """MX-000, MX-001 … skipping numbers already taken in this project + activity.
    C6: the counter is claimed with compare-and-swap, so concurrent "New" clicks each get their own number."""
    for _ in range(50):
        a = g.db.one("SELECT next_number, prefix FROM activities WHERE id = ?", [activity["id"]])
        n = a["next_number"]
        prefix = a["prefix"] or "MX"
        while number_taken(project_id, activity["id"], f"{prefix}-{n:03d}"):
            n += 1
        if g.db.execute("UPDATE activities SET next_number = ? WHERE id = ? AND next_number = ?",
                        [n + 1, activity["id"], a["next_number"]]) == 1:
            return f"{prefix}-{n:03d}"
    raise ApiError(409, "CONFLICT", "Too many drill holes are being created at once. Try again.")


def number_taken(project_id: str, activity_id: str, number: str, exclude: str | None = None, db=None) -> dict | None:
    """BR-HOLE-01: hole numbers are unique within project + activity, trimmed, ignoring case (DH-001 = dh-001)."""
    db = db or g.db
    return db.one("SELECT * FROM holes WHERE project_id = ? AND activity_id = ? AND LOWER(hole_number) = ?"
                  + (" AND id <> ?" if exclude else ""),
                  [project_id, activity_id, number.strip().lower()] + ([exclude] if exclude else []))


def create_hole(project: dict, activity: dict, number: str | None, values: dict | None = None,
                user: dict | None = None, status: str = "new") -> dict:
    user = user or g.user
    number = (number or "").strip()
    if not number:
        if not activity["auto_increment"]:
            raise ApiError(422, "INVALID", "Hole number is required.")
        number = next_hole_number(activity, project["id"])
    if number_taken(project["id"], activity["id"], number):
        raise ApiError(409, "NAME_TAKEN", f"Hole {number} already exists in this project.")
    t = now()
    h = {"id": new_id(), "project_id": project["id"], "activity_id": activity["id"], "hole_number": number,
         "status": status, "state": "active", "header_values": dumps(values or {}), "version": 1,
         "created_by": user["id"], "created_at": t, "updated_by": user["id"], "updated_at": t}
    g.db.insert("holes", h)
    emit(g.db, user, "created", f"Created drill hole {number}", project_id=project["id"], hole_id=h["id"],
         target_path=hole_path(g.db, h))
    return h


STATUS_ORDER = {"new": 0, "in_progress": 1, "complete": 2, "reviewed": 3, "approved": 4}


@bp.get("/projects/<pid>/holes")
@login_required
def list_holes(pid: str):
    require_project(pid)
    page, size = page_args()
    q = (request.args.get("q") or "").strip().lower()
    activity = request.args.get("activityId")
    states = [s for s in (request.args.get("states") or "active,locked").split(",") if s in STATES]
    sql = "SELECT * FROM holes WHERE project_id = ?"
    params: list = [pid]
    if activity:
        sql += " AND activity_id = ?"
        params.append(activity)
    from ..security import allowed_activities
    allowed = allowed_activities(pid)
    if allowed is not None:   # OBS-039: activity-level users see only their activities' holes
        if not allowed:
            return jsonify(items=[], total=0, page=page, size=size)
        sql += f" AND activity_id IN ({','.join('?' for _ in allowed)})"
        params += sorted(allowed)
    if states:
        sql += f" AND state IN ({','.join('?' for _ in states)})"
        params += states
    if q:
        sql += " AND LOWER(hole_number) LIKE ?"
        params.append(f"%{q}%")
    rows = g.db.all(sql + " ORDER BY hole_number", params)
    if request.args.get("filters"):
        try:
            flt = json.loads(request.args["filters"])
        except ValueError:
            raise ApiError(422, "INVALID", "Filters must be JSON.") from None
        rows = [h for h in rows if all(_match(h, f) for f in flt)]
    total = len(rows)
    names = {a["id"]: a["name"] for a in g.db.all("SELECT id, name FROM activities")}
    headers: dict = {}

    def hdr(h):
        if h["activity_id"] not in headers:
            a = g.db.one("SELECT header_id FROM activities WHERE id = ?", [h["activity_id"]])
            headers[h["activity_id"]] = header_def(g.db, a["header_id"] if a else None) or {"fields": []}
        return headers[h["activity_id"]]
    # B10: sorting applies to the whole result, before paging
    key, desc = request.args.get("sort") or "holeNumber", request.args.get("dir") == "desc"
    unames = {u["id"]: u["name"] for u in g.db.all("SELECT id, name FROM users")}
    from ..services import table_progress
    keyf = {"holeNumber": lambda h: h["hole_number"].lower(), "activity": lambda h: names.get(h["activity_id"], "").lower(),
            "assignedTo": lambda h: unames.get(h.get("assigned_to"), "").lower(), "status": lambda h: STATUS_ORDER.get(h["status"], 9),
            "createdOn": lambda h: h["created_at"] or "", "modifiedOn": lambda h: h["updated_at"] or "",
            "progress": lambda h: table_progress(g.db, h, hdr(h))}.get(key)
    if keyf is None:
        raise ApiError(422, "INVALID", "Unknown sort column.")
    rows.sort(key=lambda h: (keyf(h), h["hole_number"].lower()), reverse=desc)
    rows = rows[(page - 1) * size: page * size]
    items = []
    for h in rows:
        items.append(serialize_hole(g.db, h, activity_name=names.get(h["activity_id"], ""), header=hdr(h)))
    return jsonify(items=items, total=total, page=page, size=size)


def _match(h: dict, f: dict) -> bool:
    """One register filter (Add New Filter): {field, value[, op]}."""
    field, val, op = f.get("field"), f.get("value"), f.get("op", "")
    txt = lambda x: str(x or "").lower()  # noqa: E731
    if field == "holeNumber":
        return txt(val) in txt(h["hole_number"])
    if field == "status":
        return h["status"] == val
    if field == "createdBy":
        return h["created_by"] == val
    if field == "updatedBy":
        return h["updated_by"] == val
    if field in ("createdDate", "updatedDate"):
        d = (h["created_at"] if field == "createdDate" else h["updated_at"])[:10]
        lo, hi = (val or {}).get("from") or "0000", (val or {}).get("to") or "9999"
        return lo <= d <= hi
    if field == "isAssigned":
        return bool(h.get("assigned_to")) == bool(val)
    if field == "assignedTo":
        return h.get("assigned_to") == val
    if field == "hasCoordinates":
        c = g.db.one("SELECT x, y FROM hole_coordinates WHERE hole_id = ?", [h["id"]])
        return bool(c and c["x"] and c["y"]) == bool(val)
    if field and field.startswith("header:"):
        v = loads(h["header_values"], {}).get(field[7:])
        if op == "empty":
            return v in (None, "")
        if op == "notEmpty":
            return v not in (None, "")
        if isinstance(v, bool) or isinstance(val, bool):
            return bool(v) == bool(val)
        return txt(val) in txt(v)
    return True


@bp.post("/holes/assign")
@login_required
def assign():
    """Assign (or unassign with userId null) drill holes to a project user."""
    d = request.get_json(silent=True) or {}
    uid = d.get("userId") or None
    out = []
    for hid in d.get("holeIds") or []:
        hole, project = require_hole(hid, "edit")
        if hole.get("assigned_to") and hole["assigned_to"] != g.user["id"] and not g.user["is_admin"]:
            raise ApiError(423, "ASSIGNED", f"{hole['hole_number']} is assigned to {user_name(g.db, hole['assigned_to'])}.")
        if uid:
            u = g.db.one("SELECT * FROM users WHERE id = ? AND active = 1", [uid])
            member = g.db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", [project["id"], uid])
            if not u or not (u["is_admin"] or (member and member["role"] == "editor")):
                raise ApiError(422, "INVALID", "Holes can only be assigned to editors of this project.")
        g.db.execute("UPDATE holes SET assigned_to = ?, updated_by = ?, updated_at = ? WHERE id = ?", [uid, g.user["id"], now(), hid])
        desc = f"Assigned drill hole {hole['hole_number']} to {user_name(g.db, uid)}" if uid else f"Unassigned drill hole {hole['hole_number']}"
        emit(g.db, g.user, "assigned", desc, project_id=project["id"], hole_id=hid, target_path=hole_path(g.db, hole))
        out.append(hid)
    return jsonify(updated=out)


@bp.post("/projects/<pid>/holes")
@login_required
def new_hole(pid: str):
    project = require_project(pid, "edit")
    d = request.get_json(silent=True) or {}
    activity = _activity_in_project(pid, d.get("activityId", ""))
    from ..security import require_activity
    require_activity(pid, activity["id"])
    h = create_hole(project, activity, d.get("holeNumber"))
    return jsonify(serialize_hole(g.db, h)), 201


@bp.get("/holes/<hid>")
@login_required
def get_hole(hid: str):
    hole, project = require_hole(hid)
    from ..services import visible_bundle
    bundle = visible_bundle(g.db, hole["activity_id"], g.user)
    out = serialize_hole(g.db, hole, header=bundle["header"])
    from .coordinates import check_coords, coords_of
    co = coords_of(g.db, hid)
    out.update(coordinates=co, coordinateIssues=check_coords(co["grid"] if co else None, *(co[k] if co else None for k in ("x", "y", "z")))
               if co else [])
    from ..services import computed_header
    out["headerValues"] = computed_header(g.db, hole, bundle["header"])[0]
    out.update(projectName=project["name"], role=project["_role"], bundle=bundle,
               headerIssues=[i.as_dict() for i in header_issues(g.db, hole, bundle["header"])],
               files={f["field_id"]: {"id": f["id"], "filename": f["filename"], "size": f["size"]}
                      for f in g.db.all("SELECT id, field_id, filename, size FROM files WHERE hole_id = ?", [hid])})
    return jsonify(out)


def check_assignment(hole: dict) -> None:
    """A hole assigned to someone is editable only by that person (and administrators)."""
    who = hole.get("assigned_to")
    if who and who != g.user["id"] and not g.user["is_admin"]:
        raise ApiError(423, "ASSIGNED", f"This hole is assigned to {user_name(g.db, who)}.")


def _editable(hole: dict) -> None:
    check_assignment(hole)
    if hole["state"] == "locked":
        raise ApiError(423, "LOCKED", "This hole is locked and cannot be edited.")
    if hole["state"] == "archived":
        raise ApiError(423, "ARCHIVED", "This hole is archived and cannot be edited.")


@bp.patch("/holes/<hid>/header")
@login_required
def save_header(hid: str):
    """Autosave on blur: merge only the changed fields (ADR: no event for edits)."""
    hole, _ = require_hole(hid, "edit")
    _editable(hole)
    d = request.get_json(silent=True) or {}
    try:
        stale = "version" in d and int(d["version"]) != hole["version"]
    except (TypeError, ValueError):
        raise ApiError(422, "INVALID", "version must be a number.") from None
    if stale:
        raise ApiError(409, "VERSION_CONFLICT", "Someone else changed this hole. Reload to see the latest.",
                       extra={"current": serialize_hole(g.db, hole)})
    a = g.db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
    header = header_def(g.db, a["header_id"] if a else None) or {"fields": []}
    defs = {f["id"]: f for f in header["fields"]}
    for _attempt in range(5):
        before = loads(hole["header_values"], {})
        vals = dict(before)
        for fid, v in (d.get("values") or {}).items():
            if fid not in defs or defs[fid].get("read_only") or defs[fid].get("formula") or defs[fid]["type"] == "file":
                continue
            cv = V.coerce_value(defs[fid], v)
            if cv is None:
                vals.pop(fid, None)
            else:
                vals[fid] = cv
        from .rows import reject_hidden
        reject_hidden(header["fields"], before, vals)
        upd = {"header_values": dumps(vals), "version": hole["version"] + 1, "updated_by": g.user["id"],
               "updated_at": now()}
        sets = ", ".join(f"{c} = ?" for c in upd)
        # compare-and-swap: only the changed fields are merged, so a concurrent save of OTHER fields is
        # re-read and merged; a client that sent an explicit stale version got 409 above.
        if g.db.execute(f"UPDATE holes SET {sets} WHERE id = ? AND version = ?", [*upd.values(), hid, hole["version"]]) == 1:
            break
        if "version" in d:
            raise ApiError(409, "VERSION_CONFLICT", "Someone else changed this hole. Reload to see the latest.")
        hole = g.db.one("SELECT * FROM holes WHERE id = ?", [hid])
    else:
        raise ApiError(409, "VERSION_CONFLICT", "Someone else changed this hole. Reload to see the latest.")
    history(g.db, g.user, "hole", hid, before, vals)
    hole.update(upd)
    from ..services import computed_header
    out = serialize_hole(g.db, hole, header=header)
    out["headerValues"] = computed_header(g.db, hole, header)[0]
    return jsonify(hole=out, headerIssues=[i.as_dict() for i in header_issues(g.db, hole, header)])


@bp.post("/holes/<hid>/status")
@login_required
def set_status(hid: str):
    hole, project = require_hole(hid, "edit")
    _editable(hole)
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in STATUSES:
        raise ApiError(422, "INVALID", "Unknown status.")
    if status == "in_progress":
        issues = [i for i in header_issues(g.db, hole) if i.severity != V.WARNING]
        if issues:
            raise ApiError(422, "HEADER_INCOMPLETE",
                           "Complete the required header fields before moving to In Progress.",
                           errors=[i.as_dict() for i in issues])
    if status != hole["status"]:
        g.db.update("holes", hid, {"status": status, "version": hole["version"] + 1,
                                   "updated_by": g.user["id"], "updated_at": now()})
        emit(g.db, g.user, "status", f"Changed drill hole {hole['hole_number']} status to {STATUSES[status].lower()}",
             project_id=project["id"], hole_id=hid, target_path=hole_path(g.db, hole))
    return jsonify(serialize_hole(g.db, g.db.one("SELECT * FROM holes WHERE id = ?", [hid])))


@bp.post("/holes/state")
@login_required
def set_state():
    """Bulk Change State (Active / Locked / Archived)."""
    d = request.get_json(silent=True) or {}
    state = d.get("state")
    if state not in STATES:
        raise ApiError(422, "INVALID", "Unknown state.")
    out = []
    for hid in d.get("holeIds") or []:
        hole, project = require_hole(hid, "edit")
        check_assignment(hole)
        if hole["state"] != "active" and hole["state"] != state and not g.user["is_admin"]:
            # [PROP] Q-010: editors can lock/archive; only administrators unlock or unarchive
            raise ApiError(403, "ADMIN_ONLY", f"Only an administrator can change {hole['hole_number']} from {hole['state']}.")
        if hole["state"] != state:
            g.db.update("holes", hid, {"state": state, "version": hole["version"] + 1,
                                       "updated_by": g.user["id"], "updated_at": now()})
            emit(g.db, g.user, "state", f"Changed drill hole {hole['hole_number']} state from {hole['state']} to {state}",
                 project_id=project["id"], hole_id=hid, target_path=hole_path(g.db, hole))
        out.append(hid)
    return jsonify(updated=out)


@bp.post("/holes/<hid>/rename")
@login_required
def rename(hid: str):
    hole, project = require_hole(hid, "edit")
    _editable(hole)
    number = str((request.get_json(silent=True) or {}).get("holeNumber", "")).strip()
    if not number:
        raise ApiError(422, "INVALID", "Hole number is required.")
    if number_taken(hole["project_id"], hole["activity_id"], number, exclude=hid):
        raise ApiError(409, "NAME_TAKEN", f"Hole {number} already exists in this project.")
    g.db.update("holes", hid, {"hole_number": number, "version": hole["version"] + 1,
                               "updated_by": g.user["id"], "updated_at": now()})
    emit(g.db, g.user, "renamed", f"Renamed drill hole {hole['hole_number']} to {number}", project_id=project["id"],
         hole_id=hid, target_path=hole_path(g.db, {**hole, "hole_number": number}))
    return jsonify(serialize_hole(g.db, g.db.one("SELECT * FROM holes WHERE id = ?", [hid])))


@bp.delete("/holes/<hid>")
@login_required
def delete(hid: str):
    hole, project = require_hole(hid, "edit")
    check_assignment(hole)
    if hole["state"] == "locked":
        raise ApiError(423, "LOCKED", "Locked holes cannot be deleted.")
    if request.args.get("confirm") != hole["hole_number"]:
        raise ApiError(422, "CONFIRM_MISMATCH", "Type the hole number to confirm.")
    disp = g.db.one("SELECT d.number FROM dispatch_samples s JOIN dispatches d ON d.id = s.dispatch_id "
                    "WHERE s.hole_id = ? ORDER BY d.number LIMIT 1", [hid])
    if disp:
        raise ApiError(409, "HAS_DISPATCHED_SAMPLES", f"{hole['hole_number']} has samples in dispatch {disp['number']}. "
                                                       "Remove them from the dispatch, or archive the hole instead.")
    path = hole_path(g.db, hole)
    g.db.execute("DELETE FROM table_rows WHERE hole_id = ?", [hid])
    g.db.execute("DELETE FROM files WHERE hole_id = ?", [hid])
    g.db.execute("DELETE FROM hole_coordinates WHERE hole_id = ?", [hid])
    g.db.execute("DELETE FROM holes WHERE id = ?", [hid])
    emit(g.db, g.user, "deleted", f"Deleted drill hole {hole['hole_number']}", project_id=project["id"], target_path=path)
    return jsonify(ok=True)


# ---------------------------------------------------------------- header file fields
@bp.post("/holes/<hid>/files/<field_id>")
@login_required
def upload(hid: str, field_id: str):
    hole, _ = require_hole(hid, "edit")
    _editable(hole)
    a = g.db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
    hdr = header_def(g.db, a["header_id"] if a else None) or {"fields": []}
    if not any(fd["id"] == field_id and fd["type"] == "file" for fd in hdr["fields"]):
        raise ApiError(422, "INVALID", "This field does not accept files.")
    f = request.files.get("file")
    if not f:
        raise ApiError(422, "INVALID", "Choose a file.")
    data = f.read()
    if len(data) > current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024:
        raise ApiError(413, "TOO_LARGE", "File is too large.")
    g.db.execute("DELETE FROM files WHERE hole_id = ? AND field_id = ?", [hid, field_id])
    rec = {"id": new_id(), "hole_id": hid, "field_id": field_id, "filename": f.filename or "file",
           "mime": f.mimetype or "application/octet-stream", "size": len(data),
           "sha256": hashlib.sha256(data).hexdigest(), "data": data, "expired": 0,
           "created_by": g.user["id"], "created_at": now()}
    g.db.insert("files", rec)
    vals = loads(hole["header_values"], {})
    vals[field_id] = rec["filename"]
    g.db.update("holes", hid, {"header_values": dumps(vals), "version": hole["version"] + 1,
                               "updated_by": g.user["id"], "updated_at": now()})
    return jsonify(id=rec["id"], filename=rec["filename"], size=rec["size"]), 201


@bp.delete("/holes/<hid>/files/<field_id>")
@login_required
def remove_file(hid: str, field_id: str):
    hole, _ = require_hole(hid, "edit")
    _editable(hole)
    g.db.execute("DELETE FROM files WHERE hole_id = ? AND field_id = ?", [hid, field_id])
    vals = loads(hole["header_values"], {})
    vals.pop(field_id, None)
    g.db.update("holes", hid, {"header_values": dumps(vals), "version": hole["version"] + 1,
                               "updated_by": g.user["id"], "updated_at": now()})
    return jsonify(ok=True)


@bp.get("/files/<fid>")
@login_required
def download(fid: str):
    f = g.db.one("SELECT * FROM files WHERE id = ?", [fid])
    if not f:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if f["hole_id"]:
        require_hole(f["hole_id"])
    else:
        job = g.db.one("SELECT * FROM jobs WHERE output_file_id = ? OR log_file_id = ?", [fid, fid])
        cert = g.db.one("SELECT d.project_id FROM certificates c JOIN dispatches d ON d.id = c.dispatch_id WHERE c.file_id = ?", [fid])
        if cert:
            require_project(cert["project_id"])
        elif not job or (job["created_by"] != g.user["id"] and not g.user["is_admin"]):
            raise ApiError(404, "NOT_FOUND", "Not found.")
    if f["expired"]:
        raise ApiError(410, "EXPIRED", "This file has expired.")
    from ..errors import content_disposition
    return Response(blob(f["data"]), mimetype=f["mime"] or "application/octet-stream",
                    headers={"Content-Disposition": content_disposition(f["filename"])})


@bp.post("/holes/<hid>/clone")
@login_required
def clone(hid: str):
    """Clone modal: copy header values, the selected tables' rows and (optionally) files to a new hole."""
    hole, project = require_hole(hid, "edit")
    d = request.get_json(silent=True) or {}
    activity = g.db.one("SELECT * FROM activities WHERE id = ?", [hole["activity_id"]])
    from ..services import table_access
    writable = {t for t in loads(activity["table_ids"], []) if table_access(g.db, g.user, t) == "rw"}
    if d.get("tableIds") is not None:
        denied = [t for t in d["tableIds"] if t != "coordinates" and t not in writable]
        if denied:
            raise ApiError(403, "READ_ONLY", "You can't clone tables your group can only read or can't see.")
        requested = d["tableIds"]
    else:
        requested = list(writable) + ["coordinates"]
    table_ids = [t for t in requested if t in writable or t == "coordinates"]
    number = (d.get("holeNumber") or "").strip()
    if not number and not activity["auto_increment"]:
        number, k = f"{hole['hole_number']}-copy", 2   # C7: -copy, -copy-2, -copy-3 …
        while number_taken(hole["project_id"], hole["activity_id"], number):
            number, k = f"{hole['hole_number']}-copy-{k}", k + 1
    vals = loads(hole["header_values"], {})
    a = g.db.one("SELECT header_id FROM activities WHERE id = ?", [hole["activity_id"]])
    header = header_def(g.db, a["header_id"] if a else None) or {"fields": []}
    file_fields = {f["id"] for f in header["fields"] if f["type"] == "file"}
    if not d.get("cloneFiles", True):
        vals = {k: v for k, v in vals.items() if k not in file_fields}
    new = create_hole(project, activity, number, vals, status="new")
    t = now()
    for tid in table_ids:
        for r in g.db.all("SELECT * FROM table_rows WHERE hole_id = ? AND table_id = ?", [hid, tid]):
            g.db.insert("table_rows", {"id": new_id(), "hole_id": new["id"], "table_id": tid,
                                       "depth_from": r["depth_from"], "depth_to": r["depth_to"], "vals": r["vals"],
                                       "version": 1, "created_by": g.user["id"], "created_at": t,
                                       "updated_by": g.user["id"], "updated_at": t})
    co = g.db.one("SELECT * FROM hole_coordinates WHERE hole_id = ?", [hid])
    if co and ("coordinates" in table_ids or d.get("tableIds") is None or d.get("cloneCoordinates")):
        g.db.insert("hole_coordinates", {**co, "hole_id": new["id"], "updated_by": g.user["id"], "updated_at": t})
    if d.get("cloneFiles", True):
        for f in g.db.all("SELECT * FROM files WHERE hole_id = ?", [hid]):
            g.db.insert("files", {**f, "id": new_id(), "hole_id": new["id"], "data": blob(f["data"]),
                                  "created_by": g.user["id"], "created_at": t})
    emit(g.db, g.user, "cloned", f"Cloned drill hole {hole['hole_number']} to {new['hole_number']}",
         project_id=project["id"], hole_id=new["id"], target_path=hole_path(g.db, new))
    return jsonify(serialize_hole(g.db, new)), 201
