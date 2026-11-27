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
    return g.db.all("SELECT p.* FROM projects p JOIN project_members m ON m.project_id = p.id WHERE m.user_id = ?",
                    [g.user["id"]])


def project_dict(p: dict, full: bool = False) -> dict:
    d = {"id": p["id"], "name": p["name"], "description": p["description"] or "",
         "location": p["location"] or "", "lastUpdated": p["updated_at"], "createdOn": p["created_at"]}
    if full:
        acts = g.db.all("SELECT a.* FROM activities a JOIN project_activities pa ON pa.activity_id = a.id "
                        "WHERE pa.project_id = ? ORDER BY a.name", [p["id"]])
        d["activities"] = [serialize_activity(a) for a in acts]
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
    return jsonify(activities=[visible_bundle(g.db, pa["activity_id"], g.user) for pa in
                               g.db.all("SELECT activity_id FROM project_activities WHERE project_id = ?", [pid])])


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
