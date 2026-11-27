"""Posts (comments) with replies, optional link to a project or drill hole, Visible By."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import new_id, now
from ..errors import ApiError
from ..security import login_required, require_hole, require_project
from ..services import hole_path, user_name
from .projects import page_args, visible_projects

bp = Blueprint("posts", __name__)
VISIBILITY = {"everyone": "Everyone", "admins": "Administrators", "users": "Specific users"}


def _viewers(post_id: str) -> list[str]:
    return [r["user_id"] for r in g.db.all("SELECT user_id FROM post_viewers WHERE post_id = ?", [post_id])]


def _can_see(p: dict, allowed: set[str]) -> bool:
    if p["visibility"] == "admins" and not g.user["is_admin"] and p["author_id"] != g.user["id"]:
        return False
    if p["visibility"] == "users" and not g.user["is_admin"] and p["author_id"] != g.user["id"] \
            and g.user["id"] not in _viewers(p["parent_id"] or p["id"]):
        return False   # OBS-072 Visible By: specific users
    return not p["project_id"] or p["project_id"] in allowed


def _user_can_access(user: dict, project_id: str | None, hole: dict | None) -> bool:
    """OBS-072 note: users with no access to the linked object are removed from the Visible By list."""
    if not project_id or user["is_admin"]:
        return True
    if g.db.one("SELECT 1 AS x FROM project_members WHERE project_id = ? AND user_id = ?", [project_id, user["id"]]):
        return True
    q = "SELECT 1 AS x FROM project_activity_members WHERE project_id = ? AND user_id = ?"
    args = [project_id, user["id"]]
    if hole:
        q += " AND activity_id = ?"
        args.append(hole["activity_id"])
    return bool(g.db.one(q, args))


@bp.get("/posts/audience")
@login_required
def audience():
    """Users the current user can pick for "Visible By" (active users with access to the linked object)."""
    project_id, hole = request.args.get("projectId") or None, None
    if request.args.get("holeId"):
        hole, _ = require_hole(request.args["holeId"])
        project_id = hole["project_id"]
    elif project_id:
        require_project(project_id)
    users = [u for u in g.db.all("SELECT * FROM users WHERE active = 1 ORDER BY name") if u["id"] != g.user["id"]
             and _user_can_access(u, project_id, hole)]
    return jsonify(items=[{"id": u["id"], "name": u["name"]} for u in users])


def post_dict(p: dict, replies: list | None = None) -> dict:
    link = None
    if p["hole_id"]:
        h = g.db.one("SELECT * FROM holes WHERE id = ?", [p["hole_id"]])
        link = {"type": "hole", "id": p["hole_id"], "label": hole_path(g.db, h) if h else "(deleted)"}
    elif p["project_id"]:
        pr = g.db.one("SELECT name FROM projects WHERE id = ?", [p["project_id"]])
        link = {"type": "project", "id": p["project_id"], "label": pr["name"] if pr else "(deleted)"}
    d = {"id": p["id"], "body": p["body"], "author": user_name(g.db, p["author_id"]), "authorId": p["author_id"],
         "visibility": p["visibility"], "link": link,
         "viewers": [{"id": v, "name": user_name(g.db, v)} for v in _viewers(p["id"])] if p["visibility"] == "users" and not p["parent_id"] else [], "parentId": p["parent_id"], "createdOn": p["created_at"],
         "canDelete": bool(g.user["is_admin"]), "canEdit": p["author_id"] == g.user["id"],
         "edited": bool(p.get("edited"))}
    if replies is not None:
        d["replies"] = replies
    return d


@bp.get("/posts")
@login_required
def list_posts():
    page, size = page_args()
    allowed = {p["id"] for p in visible_projects()}
    sql, params = "SELECT * FROM posts WHERE parent_id IS NULL", []
    if request.args.get("projectId"):
        sql += " AND project_id = ?"
        params.append(request.args["projectId"])
    if request.args.get("holeId"):
        sql += " AND hole_id = ?"
        params.append(request.args["holeId"])
    rows = [p for p in g.db.all(sql + " ORDER BY created_at DESC", params) if _can_see(p, allowed)]
    q = (request.args.get("q") or "").lower()
    if q:
        rows = [p for p in rows if q in p["body"].lower()]
    items = []
    for p in rows[(page - 1) * size: page * size]:
        reps = g.db.all("SELECT * FROM posts WHERE parent_id = ? ORDER BY created_at", [p["id"]])
        items.append(post_dict(p, [post_dict(r) for r in reps]))
    return jsonify(items=items, total=len(rows), page=page, size=size)


@bp.post("/posts")
@login_required
def create_post():
    d = request.get_json(silent=True) or {}
    body = str(d.get("body", "")).strip()
    if not body:
        raise ApiError(422, "INVALID", "Write a comment first.")
    parent = None
    project_id, hole_id = d.get("projectId") or None, d.get("holeId") or None
    if d.get("parentId"):
        parent = g.db.one("SELECT * FROM posts WHERE id = ?", [d["parentId"]])
        if not parent or not _can_see(parent, {p["id"] for p in visible_projects()}):
            raise ApiError(404, "NOT_FOUND", "Not found.")
        project_id, hole_id = parent["project_id"], parent["hole_id"]
    elif hole_id:
        hole, _ = require_hole(hole_id)
        project_id = hole["project_id"]
    elif project_id:
        require_project(project_id)
    vis = d.get("visibility", "everyone")
    if vis not in VISIBILITY:
        raise ApiError(422, "INVALID", "Unknown visibility.")
    viewers: list[str] = []
    if vis == "users" and not parent:
        hole_row = g.db.one("SELECT * FROM holes WHERE id = ?", [hole_id]) if hole_id else None
        for uid in dict.fromkeys(d.get("viewerIds") or []):
            u = g.db.one("SELECT * FROM users WHERE id = ? AND active = 1", [uid])
            if u and u["id"] != g.user["id"] and _user_can_access(u, project_id, hole_row):
                viewers.append(u["id"])
        if not viewers:
            raise ApiError(422, "INVALID", "Choose at least one user who can see the linked object.")
    t = now()
    p = {"id": new_id(), "author_id": g.user["id"], "body": body[:5000], "parent_id": parent["id"] if parent else None,
         "project_id": project_id, "hole_id": hole_id, "visibility": parent["visibility"] if parent else vis,
         "created_at": t, "updated_at": t}
    g.db.insert("posts", p)
    for uid in viewers:
        g.db.insert("post_viewers", {"post_id": p["id"], "user_id": uid})
    return jsonify(post_dict(p, [] if not parent else None)), 201


@bp.delete("/posts/<pid>")
@login_required
def delete_post(pid: str):
    p = g.db.one("SELECT * FROM posts WHERE id = ?", [pid])
    if not p or not _can_see(p, {x["id"] for x in visible_projects()}):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if not g.user["is_admin"]:
        raise ApiError(403, "FORBIDDEN", "Posts can be edited but not deleted. An administrator can remove a post.")
    g.db.execute("DELETE FROM posts WHERE parent_id = ?", [pid])
    g.db.execute("DELETE FROM post_viewers WHERE post_id = ?", [pid])
    g.db.execute("DELETE FROM posts WHERE id = ?", [pid])
    return jsonify(ok=True)


@bp.put("/posts/<pid>")
@login_required
def edit_post(pid: str):
    p = g.db.one("SELECT * FROM posts WHERE id = ?", [pid])
    if not p or not _can_see(p, {x["id"] for x in visible_projects()}):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if p["author_id"] != g.user["id"]:
        raise ApiError(403, "FORBIDDEN", "You can only edit your own posts.")
    body = str((request.get_json(silent=True) or {}).get("body", "")).strip()
    if not body:
        raise ApiError(422, "INVALID", "Write a comment first.")
    g.db.update("posts", pid, {"body": body[:5000], "updated_at": now(), "edited": 1})
    return jsonify(post_dict(g.db.one("SELECT * FROM posts WHERE id = ?", [pid])))


# ---------------------------------------------------------------- notifications (bell)
@bp.get("/notifications")
@login_required
def notifications():
    """Replies to my posts, posts that @mention me, my finished jobs and holes assigned to me."""
    allowed = {x["id"] for x in visible_projects()}
    me, name = g.user["id"], g.user["name"]
    seen = g.db.one("SELECT notifications_seen_at FROM users WHERE id = ?", [me])["notifications_seen_at"] or ""
    items = []
    mine = {r["id"] for r in g.db.all("SELECT id FROM posts WHERE author_id = ?", [me])}
    for p in g.db.all("SELECT * FROM posts WHERE author_id != ? ORDER BY created_at DESC LIMIT 300", [me]):
        if not _can_see(p, allowed):
            continue
        if p["parent_id"] in mine:
            items.append({"kind": "reply", "text": f"{user_name(g.db, p['author_id'])} replied: {p['body'][:120]}", "date": p["created_at"], "link": "/events?tab=posts"})
        elif f"@{name}".lower() in p["body"].lower():
            items.append({"kind": "mention", "text": f"{user_name(g.db, p['author_id'])} mentioned you: {p['body'][:120]}", "date": p["created_at"], "link": "/events?tab=posts"})
    for j in g.db.all("SELECT * FROM jobs WHERE created_by = ? AND status IN ('succeeded', 'failed') ORDER BY finished_at DESC LIMIT 50", [me]):
        items.append({"kind": "job", "text": f"{j['name']}: {'finished' if j['status'] == 'succeeded' else 'failed'}", "date": j["finished_at"] or j["created_at"], "link": "/events?tab=jobs"})
    for e in g.db.all("SELECT * FROM events WHERE verb = 'assigned' AND actor_id != ? ORDER BY created_at DESC LIMIT 100", [me]):
        if e["project_id"] in allowed and e["description"].endswith(f" to {name}"):  # B23: exact name, not a substring
            items.append({"kind": "assigned", "text": e["description"], "date": e["created_at"], "link": f"/holes/{e['hole_id']}"})
    items.sort(key=lambda i: i["date"] or "", reverse=True)
    items = items[:50]
    for i in items:
        i["unread"] = (i["date"] or "") > seen
    return jsonify(items=items, unread=sum(1 for i in items if i["unread"]))


@bp.post("/notifications/seen")
@login_required
def notifications_seen():
    g.db.execute("UPDATE users SET notifications_seen_at = ? WHERE id = ?", [now(), g.user["id"]])
    return jsonify(ok=True)
