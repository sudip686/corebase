from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import new_id, now
from ..errors import ApiError
from ..security import admin_required, login_required, require_project
from ..services import emit, serialize_activity

bp = Blueprint("projects", __name__)


def page_args() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = int(request.args.get("size", 20))
    except ValueError:
        raise ApiError(422, "INVALID", "page and size must be numbers") from None
    if not 1 <= size <= 100:   # C29: say so instead of silently using 20
        raise ApiError(422, "INVALID", "size must be between 1 and 100.")
    return page, size


def visible_projects() -> list[dict]:
    if g.user["is_admin"]:
        return g.db.all("SELECT * FROM projects")
    return g.db.all("SELECT p.* FROM projects p WHERE p.id IN (SELECT project_id FROM project_members WHERE user_id = ?) "
                    "OR p.id IN (SELECT project_id FROM project_activity_members WHERE user_id = ?)", [g.user["id"], g.user["id"]])


def _boundaries(p: dict) -> list:
    import json
    try:
        return json.loads(p.get("boundaries") or "[]")
    except ValueError:
        return []


def project_dict(p: dict, full: bool = False) -> dict:
    d = {"id": p["id"], "name": p["name"], "description": p["description"] or "",
         "location": p["location"] or "", "lastUpdated": p["updated_at"], "createdOn": p["created_at"],
         "hasThumbnail": bool(p.get("thumbnail_file_id")), "thumbnailVersion": (p.get("thumbnail_file_id") or "")[:8],
         "boundaryCount": len(_boundaries(p))}
    if full:
        acts = g.db.all("SELECT a.* FROM activities a JOIN project_activities pa ON pa.activity_id = a.id "
                        "WHERE pa.project_id = ? ORDER BY a.name", [p["id"]])
        from ..security import allowed_activities
        allowed = allowed_activities(p["id"])
        users_of = {}
        for r in g.db.all("SELECT am.activity_id, u.id, u.name, u.email FROM project_activity_members am JOIN users u ON u.id = am.user_id "
                          "WHERE am.project_id = ? ORDER BY u.name", [p["id"]]):
            users_of.setdefault(r["activity_id"], []).append({"id": r["id"], "name": r["name"], "email": r["email"]})
        d["activities"] = [serialize_activity(a) | {"users": users_of.get(a["id"], [])} for a in acts
                           if allowed is None or a["id"] in allowed]
        mem = g.db.all("SELECT u.id, u.name, u.email, m.role FROM project_members m JOIN users u ON u.id = m.user_id "
                       "WHERE m.project_id = ? ORDER BY u.name", [p["id"]])
        d["members"] = mem
        d["role"] = p.get("_role")
    return d


@bp.get("/projects")
@login_required
def list_projects():
    page, size = page_args()
    q = request.args.get("q", "").lower().strip()
    items = visible_projects()
    if q:
        items = [p for p in items if q in p["name"].lower() or q in (p["description"] or "").lower()]
    pins = _pins()
    col = {"name": "name", "description": "description", "location": "location", "lastUpdated": "updated_at"}.get(
        request.args.get("sort") or "name", "name")
    items.sort(key=lambda p: (p[col] or "").lower(), reverse=request.args.get("dir") == "desc")  # B10: whole list
    items.sort(key=lambda p: p["id"] not in pins)  # pinned first (stable)
    total = len(items)
    items = items[(page - 1) * size: page * size]
    return jsonify(items=[project_dict(p) | {"pinned": p["id"] in pins} for p in items], page=page, size=size, total=total)


def _pins() -> set[str]:
    return {r["project_id"] for r in g.db.all("SELECT project_id FROM project_pins WHERE user_id = ?", [g.user["id"]])}


@bp.post("/projects/<pid>/pin")
@login_required
def pin(pid: str):
    require_project(pid)
    if pid not in _pins():
        g.db.insert("project_pins", {"user_id": g.user["id"], "project_id": pid, "created_at": now()})
    return jsonify(pinned=True)


@bp.delete("/projects/<pid>/pin")
@login_required
def unpin(pid: str):
    g.db.execute("DELETE FROM project_pins WHERE user_id = ? AND project_id = ?", [g.user["id"], pid])
    return jsonify(pinned=False)


@bp.get("/home")
@login_required
def home():
    projects = {p["id"]: p for p in visible_projects()}
    recent: list[str] = [p for p in _pins() if p in projects][:3]
    for e in g.db.all("SELECT project_id FROM events WHERE actor_id = ? AND project_id IS NOT NULL "
                      "ORDER BY created_at DESC LIMIT 200", [g.user["id"]]):
        pid = e["project_id"]
        if pid in projects and pid not in recent:
            recent.append(pid)
        if len(recent) == 3:
            break
    if len(recent) < 3:
        for p in sorted(projects.values(), key=lambda p: p["updated_at"], reverse=True):
            if p["id"] not in recent:
                recent.append(p["id"])
            if len(recent) == 3:
                break
    return jsonify(recentProjects=[project_dict(projects[i]) for i in recent],
                   recentEvents=_events(limit=50))


def _events(limit: int = 50, project_id: str | None = None, hole_id: str | None = None,
            offset: int = 0) -> list[dict]:
    allowed = {p["id"] for p in visible_projects()}
    sql = "SELECT * FROM events"
    params: list = []
    cond = []
    if project_id:
        cond.append("project_id = ?")
        params.append(project_id)
    if hole_id:
        cond.append("hole_id = ?")
        params.append(hole_id)
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY created_at DESC"
    out = []
    for e in g.db.all(sql, params):
        if e["project_id"] and e["project_id"] not in allowed:
            continue
        if not e["project_id"] and not g.user["is_admin"] and e["actor_id"] != g.user["id"]:
            continue
        out.append({"id": e["id"], "date": e["created_at"], "updated": e["created_at"], "user": e["actor_name"],
                    "verb": e["verb"], "description": e["description"], "projectId": e["project_id"],
                    "holeId": e["hole_id"], "targetPath": e["target_path"], "jobId": e["job_id"]})
    return out[offset: offset + limit]


@bp.get("/events")
@login_required
def events():
    page, size = page_args()
    all_ev = _events(limit=100000, project_id=request.args.get("projectId"), hole_id=request.args.get("holeId"))
    q = (request.args.get("q") or "").strip().lower()   # B15: search the whole history, not one page
    if q:
        all_ev = [e for e in all_ev if q in f"{e['description']} {e['user']} {e.get('targetPath') or ''}".lower()]
    if request.args.get("user"):
        all_ev = [e for e in all_ev if e["user"] == request.args["user"]]
    # C21: From/To are the user's local calendar days (tz = browser offset in minutes, as getTimezoneOffset()).
    from datetime import date, datetime, timedelta, timezone
    try:
        tz = timezone(-timedelta(minutes=int(request.args.get("tz") or 0)))
        def bound(k, days=0):
            v = request.args.get(k)
            if not v:
                return None
            d0 = datetime.combine(date.fromisoformat(v), datetime.min.time(), tz) + timedelta(days=days)
            return d0.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        lo, hi = bound("from"), bound("to", 1)
    except ValueError:
        raise ApiError(422, "INVALID", "Dates must be YYYY-MM-DD.") from None
    norm = lambda x: (x or "").replace("+00:00", "Z")  # noqa: E731
    if lo:
        all_ev = [e for e in all_ev if norm(e["date"]) >= lo]
    if hi:
        all_ev = [e for e in all_ev if norm(e["date"]) < hi]
    return jsonify(items=all_ev[(page - 1) * size: page * size], page=page, size=size, total=len(all_ev))


@bp.post("/projects")
@admin_required
def create_project():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    t = now()
    p = {"id": new_id(), "name": name, "description": d.get("description", ""), "location": d.get("location", ""),
         "created_by": g.user["id"], "created_at": t, "updated_at": t}
    g.db.insert("projects", p)
    emit(g.db, g.user, "project.created", f"Created project {name}", project_id=p["id"], target_path=name)
    p["_role"] = "admin"
    return jsonify(project_dict(p, full=True)), 201


@bp.get("/projects/<pid>")
@login_required
def get_project(pid: str):
    return jsonify(project_dict(require_project(pid), full=True))


@bp.patch("/projects/<pid>")
@admin_required
def update_project(pid: str):
    p = require_project(pid)
    d = request.get_json(silent=True) or {}
    upd = {k: str(d[k]).strip() for k in ("name", "description", "location") if k in d}
    if "name" in upd and not upd["name"]:
        raise ApiError(422, "INVALID", "Name is required.")
    upd["updated_at"] = now()
    g.db.update("projects", pid, upd)
    p = require_project(pid)
    return jsonify(project_dict(p, full=True))


@bp.delete("/projects/<pid>")
@admin_required
def delete_project(pid: str):
    p = require_project(pid)
    confirm = request.args.get("confirm", "")
    if confirm != p["name"]:
        raise ApiError(422, "CONFIRM_MISMATCH", "Please enter the project name to verify deletion.")
    if g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ?", [pid]) or \
            g.db.one("SELECT 1 AS x FROM project_members WHERE project_id = ?", [pid]):
        raise ApiError(409, "IN_USE", "Remove all activities and users from the project before deleting it.")
    g.db.execute("DELETE FROM projects WHERE id = ?", [pid])
    emit(g.db, g.user, "project.deleted", f"Deleted project {p['name']}")
    return jsonify(ok=True)


@bp.post("/projects/<pid>/activities")
@admin_required
def add_activity(pid: str):
    p = require_project(pid)
    aid = (request.get_json(silent=True) or {}).get("activityId")
    a = g.db.one("SELECT * FROM activities WHERE id = ?", [aid])
    if not a:
        raise ApiError(404, "NOT_FOUND", "Activity not found.")
    if not g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, aid]):
        g.db.insert("project_activities", {"project_id": pid, "activity_id": aid})
        g.db.update("projects", pid, {"updated_at": now()})
    return jsonify(project_dict(require_project(pid), full=True))


@bp.delete("/projects/<pid>/activities/<aid>")
@admin_required
def remove_activity(pid: str, aid: str):
    require_project(pid)
    if g.db.one("SELECT 1 AS x FROM holes WHERE project_id = ? AND activity_id = ?", [pid, aid]):
        raise ApiError(409, "IN_USE", "This activity has drill holes in the project. Delete them first.")
    g.db.execute("DELETE FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, aid])
    g.db.execute("DELETE FROM project_activity_members WHERE project_id = ? AND activity_id = ?", [pid, aid])
    return jsonify(project_dict(require_project(pid), full=True))


@bp.put("/projects/<pid>/members")
@admin_required
def set_members(pid: str):
    p = require_project(pid)
    members = (request.get_json(silent=True) or {}).get("members", [])
    before = {m["user_id"] for m in g.db.all("SELECT user_id FROM project_members WHERE project_id = ?", [pid])}
    g.db.execute("DELETE FROM project_members WHERE project_id = ?", [pid])
    for m in members:
        u = g.db.one("SELECT * FROM users WHERE id = ?", [m.get("userId")])
        if not u:
            continue
        role = m.get("role", "editor")
        if role not in ("editor", "reader") or u["user_type"] == "reviewer":
            role = "reader"
        g.db.insert("project_members", {"project_id": pid, "user_id": u["id"], "role": role})
        if u["id"] not in before:
            who = "yourself" if u["id"] == g.user["id"] else u["name"]
            emit(g.db, g.user, "project.member_added", f"Added {who} to {p['name']}", project_id=pid,
                 target_path=p["name"])
    return jsonify(project_dict(require_project(pid), full=True))


@bp.get("/projects/<pid>/schema")
@login_required
def project_schema(pid: str):
    """Header fields and tables of every activity in the project (for export templates, mapping)."""
    from ..services import visible_bundle
    require_project(pid)
    from ..security import allowed_activities
    allowed = allowed_activities(pid)
    return jsonify(activities=[visible_bundle(g.db, pa["activity_id"], g.user) for pa in
                               g.db.all("SELECT activity_id FROM project_activities WHERE project_id = ?", [pid])
                               if allowed is None or pa["activity_id"] in allowed])


@bp.post("/projects/<pid>/clone")
@admin_required
def clone_project(pid: str):
    """Project Actions → Clone: copies description, location, activities and members (no drill holes)."""
    p = g.db.one("SELECT * FROM projects WHERE id = ?", [pid])
    if not p:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    base, n, name = f"Copy of {p['name']}", 1, f"Copy of {p['name']}"
    while g.db.one("SELECT id FROM projects WHERE LOWER(name) = ?", [name.lower()]):
        n += 1
        name = f"{base} ({n})"
    t = now()
    new = {**p, "id": new_id(), "name": name, "created_by": g.user["id"], "created_at": t, "updated_at": t}
    g.db.insert("projects", new)
    for pa in g.db.all("SELECT * FROM project_activities WHERE project_id = ?", [pid]):
        g.db.insert("project_activities", {"project_id": new["id"], "activity_id": pa["activity_id"]})
    for m in g.db.all("SELECT * FROM project_members WHERE project_id = ?", [pid]):
        g.db.insert("project_members", {**m, "project_id": new["id"]})
    emit(g.db, g.user, "project.created", f"Cloned project {p['name']} to {name}", project_id=new["id"], target_path=name)
    return jsonify(project_dict(new, True)), 201


# ---------------------------------------------------------------- thumbnail (OBS-037) and boundaries (OBS-040)
THUMB_TYPES = {"image/jpeg", "image/png"}


@bp.post("/projects/<pid>/thumbnail")
@admin_required
def upload_thumbnail(pid: str):
    """JPG, JPEG or PNG; stored as a 16:9 JPEG (cropped to the centre, at most 640×360)."""
    p = require_project(pid)
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith((".jpg", ".jpeg", ".png")):
        raise ApiError(422, "INVALID", "Choose a JPG, JPEG or PNG image.")
    data = f.read()
    if len(data) > 10 * 1024 * 1024:
        raise ApiError(413, "TOO_LARGE", "The image must be smaller than 10 MB.")
    import io
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("JPEG", "PNG"):
            raise ValueError
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:  # noqa: BLE001 — any decode problem is a bad upload
        raise ApiError(422, "INVALID", "The file is not a readable JPG or PNG image.") from None
    img = ImageOps.fit(img, (640, 360), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    from ..jobs import store_file
    fid = store_file(g.db, f"{p['name']} thumbnail.jpg", out.getvalue(), "image/jpeg", g.user["id"])
    old = p.get("thumbnail_file_id")
    g.db.update("projects", pid, {"thumbnail_file_id": fid, "updated_at": now()})
    if old:
        g.db.execute("DELETE FROM files WHERE id = ?", [old])
    return jsonify(project_dict(g.db.one("SELECT * FROM projects WHERE id = ?", [pid])))


@bp.delete("/projects/<pid>/thumbnail")
@admin_required
def delete_thumbnail(pid: str):
    p = require_project(pid)
    if p.get("thumbnail_file_id"):
        g.db.execute("DELETE FROM files WHERE id = ?", [p["thumbnail_file_id"]])
        g.db.update("projects", pid, {"thumbnail_file_id": None, "updated_at": now()})
    return jsonify(project_dict(g.db.one("SELECT * FROM projects WHERE id = ?", [pid])))


@bp.get("/projects/<pid>/thumbnail")
@login_required
def get_thumbnail(pid: str):
    from flask import Response
    from ..db import blob
    p = require_project(pid)
    f = g.db.one("SELECT data FROM files WHERE id = ?", [p.get("thumbnail_file_id") or ""])
    if not f:
        raise ApiError(404, "NOT_FOUND", "This project has no thumbnail.")
    return Response(blob(f["data"]), mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


def _clean_boundaries(items) -> list:
    if not isinstance(items, list) or len(items) > 200:
        raise ApiError(422, "INVALID", "Boundaries must be a list (at most 200).")
    out = []
    for i, b in enumerate(items):
        pts = (b or {}).get("points") if isinstance(b, dict) else None
        if not isinstance(pts, list) or not 3 <= len(pts) <= 5000:
            raise ApiError(422, "INVALID", f"Boundary {i + 1} needs at least 3 points.")
        clean = []
        for pt in pts:
            try:
                lat, lng = float(pt[0]), float(pt[1])
            except (TypeError, ValueError, IndexError):
                raise ApiError(422, "INVALID", f"Boundary {i + 1} has a point that isn't a latitude/longitude pair.") from None
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ApiError(422, "INVALID", f"Boundary {i + 1} has a point outside the world ({lat}, {lng}).")
            clean.append([round(lat, 7), round(lng, 7)])
        out.append({"id": str(b.get("id") or new_id()), "name": str(b.get("name") or f"Boundary {i + 1}")[:100], "points": clean})
    return out


@bp.get("/projects/<pid>/boundaries")
@login_required
def get_boundaries(pid: str):
    p = require_project(pid)
    return jsonify(items=_boundaries(p), project={"id": p["id"], "name": p["name"]})


@bp.put("/projects/<pid>/boundaries")
@admin_required
def put_boundaries(pid: str):
    import json
    require_project(pid)
    items = _clean_boundaries((request.get_json(silent=True) or {}).get("items"))
    g.db.update("projects", pid, {"boundaries": json.dumps(items), "updated_at": now()})
    emit(g.db, g.user, "updated", f"Updated project boundaries ({len(items)})", project_id=pid)
    return jsonify(items=items)


@bp.post("/projects/<pid>/boundaries/kml")
@admin_required
def parse_kml(pid: str):
    """Upload KML File: returns the polygons found (not saved until the user saves the boundaries)."""
    require_project(pid)
    f = request.files.get("file")
    if not f:
        raise ApiError(422, "INVALID", "Choose a KML file.")
    data = f.read()
    if len(data) > 5 * 1024 * 1024:
        raise ApiError(413, "TOO_LARGE", "The KML file must be smaller than 5 MB.")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ApiError(422, "INVALID", "KML files with DOCTYPE/ENTITY declarations aren't accepted.")
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ApiError(422, "INVALID", "The file is not valid KML.") from None
    local = lambda t: t.rsplit("}", 1)[-1]  # noqa: E731
    items = []
    for pm in (e for e in root.iter() if local(e.tag) == "Placemark"):
        name = next((e.text for e in pm.iter() if local(e.tag) == "name" and e.text), None)
        for poly in (e for e in pm.iter() if local(e.tag) == "Polygon"):
            outer = next((e for e in poly.iter() if local(e.tag) == "outerBoundaryIs"), poly)
            coords = next((e.text for e in outer.iter() if local(e.tag) == "coordinates" and e.text), "")
            pts = []
            for tok in coords.split():
                parts = tok.split(",")
                if len(parts) >= 2:
                    pts.append([parts[1], parts[0]])   # KML is lon,lat[,alt]
            if len(pts) > 3 and pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) >= 3:
                items.append({"name": name or f"Boundary {len(items) + 1}", "points": pts})
    if not items:
        raise ApiError(422, "INVALID", "No polygons were found in the KML file.")
    return jsonify(items=_clean_boundaries(items))


# ---------------------------------------------------------------- Assign/Unassign Users on an activity (OBS-039)
@bp.put("/projects/<pid>/activities/<aid>/users")
@admin_required
def assign_activity_users(pid: str, aid: str):
    require_project(pid)
    a = g.db.one("SELECT a.name FROM activities a JOIN project_activities pa ON pa.activity_id = a.id "
                 "WHERE pa.project_id = ? AND a.id = ?", [pid, aid])
    if not a:
        raise ApiError(404, "NOT_FOUND", "This activity is not part of the project.")
    d = request.get_json(silent=True) or {}
    ids = d.get("userIds")
    if not isinstance(ids, list):
        raise ApiError(422, "INVALID", "userIds must be a list.")
    # "You may enter multiple email addresses separated by commas or semicolons."
    import re
    for email in [e.strip().lower() for e in re.split(r"[,;\s]+", str(d.get("emails") or "")) if e.strip()]:
        u = g.db.one("SELECT id FROM users WHERE email = ?", [email])
        if not u:
            raise ApiError(422, "INVALID", f"No user with the email {email}.")
        ids.append(u["id"])
    users = []
    for uid in dict.fromkeys(ids):
        u = g.db.one("SELECT id, name, active FROM users WHERE id = ?", [uid])
        if not u or not u["active"]:
            raise ApiError(422, "INVALID", "Only active users can be assigned.")
        users.append(u)
    before = {r["user_id"] for r in g.db.all("SELECT user_id FROM project_activity_members WHERE project_id = ? AND activity_id = ?", [pid, aid])}
    g.db.execute("DELETE FROM project_activity_members WHERE project_id = ? AND activity_id = ?", [pid, aid])
    for u in users:
        g.db.insert("project_activity_members", {"project_id": pid, "activity_id": aid, "user_id": u["id"]})
    after = {u["id"] for u in users}
    if before != after:
        emit(g.db, g.user, "updated", f"Assigned {len(after)} user(s) to {a['name']}", project_id=pid)
    return jsonify(project_dict(require_project(pid), full=True))
