"""Activity Groups (table permissions) and personal API tokens."""
from __future__ import annotations

import hashlib
import secrets

from flask import Blueprint, g, jsonify, request

from ..db import new_id, now
from ..errors import ApiError
from ..security import admin_required, login_required

bp = Blueprint("groups", __name__)


def group_dict(r: dict) -> dict:
    members = g.db.all("SELECT u.id, u.name, u.email FROM group_members m JOIN users u ON u.id = m.user_id WHERE m.group_id = ? ORDER BY u.name", [r["id"]])
    tables = g.db.all("SELECT t.id, t.name, tg.access FROM table_groups tg JOIN table_defs t ON t.id = tg.table_id WHERE tg.group_id = ? ORDER BY t.name", [r["id"]])
    return {"id": r["id"], "name": r["name"], "description": r["description"] or "", "createdOn": r["created_at"],
            "members": members, "tables": tables}


@bp.get("/config/groups")
@admin_required
def groups():
    return jsonify(items=[group_dict(r) for r in g.db.all("SELECT * FROM activity_groups ORDER BY name")])


@bp.post("/config/groups")
@admin_required
def create_group():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    if g.db.one("SELECT id FROM activity_groups WHERE LOWER(name) = ?", [name.lower()]):
        raise ApiError(409, "NAME_TAKEN", "A group with this name already exists.")
    r = {"id": new_id(), "name": name, "description": str(d.get("description", "")), "created_at": now()}
    g.db.insert("activity_groups", r)
    return jsonify(group_dict(r)), 201


@bp.put("/config/groups/<gid>/members")
@admin_required
def set_members(gid: str):
    r = g.db.one("SELECT * FROM activity_groups WHERE id = ?", [gid])
    if not r:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    ids = [u for u in (request.get_json(silent=True) or {}).get("userIds") or [] if g.db.one("SELECT id FROM users WHERE id = ?", [u])]
    g.db.execute("DELETE FROM group_members WHERE group_id = ?", [gid])
    for u in dict.fromkeys(ids):
        g.db.insert("group_members", {"group_id": gid, "user_id": u})
    return jsonify(group_dict(r))


@bp.delete("/config/groups/<gid>")
@admin_required
def delete_group(gid: str):
    if g.db.one("SELECT table_id FROM table_groups WHERE group_id = ? LIMIT 1", [gid]) or \
            g.db.one("SELECT user_id FROM group_members WHERE group_id = ? LIMIT 1", [gid]):
        raise ApiError(409, "IN_USE", "Remove this group from its tables and users before deleting it.")
    g.db.execute("DELETE FROM activity_groups WHERE id = ?", [gid])
    return jsonify(ok=True)


@bp.get("/config/tables/<tid>/groups")
@admin_required
def table_groups(tid: str):
    return jsonify(items=g.db.all("SELECT tg.group_id AS id, ag.name, tg.access FROM table_groups tg JOIN activity_groups ag ON ag.id = tg.group_id "
                                  "WHERE tg.table_id = ? ORDER BY ag.name", [tid]))


@bp.put("/config/tables/<tid>/groups")
@admin_required
def assign_groups(tid: str):
    """Assign Groups: [{groupId, access: rw|ro}] — only one group may be read-write."""
    if not g.db.one("SELECT id FROM table_defs WHERE id = ?", [tid]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    items = (request.get_json(silent=True) or {}).get("groups") or []
    if sum(1 for i in items if i.get("access") == "rw") > 1:
        raise ApiError(422, "INVALID", "Only one group can have read-write access to a table.")
    g.db.execute("DELETE FROM table_groups WHERE table_id = ?", [tid])
    for i in items:
        if g.db.one("SELECT id FROM activity_groups WHERE id = ?", [i.get("groupId")]):
            g.db.insert("table_groups", {"table_id": tid, "group_id": i["groupId"], "access": "rw" if i.get("access") == "rw" else "ro"})
    return table_groups(tid)


# ---------------------------------------------------------------- personal API tokens
def hash_token(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


@bp.get("/me/tokens")
@login_required
def tokens():
    return jsonify(items=[{"id": t["id"], "name": t["name"], "prefix": t["prefix"], "createdOn": t["created_at"], "lastUsedOn": t["last_used_at"]}
                          for t in g.db.all("SELECT * FROM api_tokens WHERE user_id = ? AND revoked = 0 ORDER BY created_at DESC", [g.user["id"]])])


@bp.post("/me/tokens")
@login_required
def create_token():
    name = str((request.get_json(silent=True) or {}).get("name", "")).strip() or "API token"
    tok = "cbt_" + secrets.token_urlsafe(32)
    g.db.insert("api_tokens", {"id": new_id(), "user_id": g.user["id"], "name": name[:100], "token_hash": hash_token(tok),
                               "prefix": tok[:10], "created_at": now(), "revoked": 0})
    return jsonify(token=tok, name=name), 201


@bp.delete("/me/tokens/<tid>")
@login_required
def revoke_token(tid: str):
    g.db.execute("UPDATE api_tokens SET revoked = 1 WHERE id = ? AND user_id = ?", [tid, g.user["id"]])
    return jsonify(ok=True)
