from __future__ import annotations

import re

from flask import Blueprint, g, jsonify, request

from ..db import new_id, now
from ..errors import ApiError
from ..security import admin_required, hash_password, login_required

bp = Blueprint("users", __name__)

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def user_dict(u: dict) -> dict:
    return {"id": u["id"], "name": u["name"], "email": u["email"], "isAdmin": bool(u["is_admin"]),
            "userType": u["user_type"], "active": bool(u["active"]), "createdOn": u["created_at"]}


@bp.get("/users")
@admin_required
def list_users():
    return jsonify(items=[user_dict(u) for u in g.db.all("SELECT * FROM users ORDER BY name")])


@bp.post("/users")
@admin_required
def create_user():
    d = request.get_json(silent=True) or {}
    email = str(d.get("email", "")).lower().strip()
    name = str(d.get("name", "")).strip()
    pw = str(d.get("password", ""))
    if not EMAIL.match(email) or not name:
        raise ApiError(422, "INVALID", "Name and a valid email are required.")
    if len(pw) < 8:
        raise ApiError(422, "WEAK_PASSWORD", "Temporary password must be at least 8 characters.")
    if g.db.one("SELECT id FROM users WHERE email = ?", [email]):
        raise ApiError(409, "EMAIL_TAKEN", "A user with this email already exists.")
    utype = d.get("userType", "user")
    if utype not in ("user", "reviewer", "cross_shifter"):
        raise ApiError(422, "INVALID", "Unknown user type.")
    u = {"id": new_id(), "email": email, "name": name, "password_hash": hash_password(pw),
         "is_admin": 1 if (d.get("isAdmin") and utype != "reviewer") else 0, "user_type": utype,
         "active": 1, "created_at": now()}
    g.db.insert("users", u)
    return jsonify(user_dict(u)), 201


@bp.patch("/users/<uid>")
@admin_required
def update_user(uid: str):
    u = g.db.one("SELECT * FROM users WHERE id = ?", [uid])
    if not u:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd: dict = {}
    if "name" in d:
        upd["name"] = str(d["name"]).strip() or u["name"]
    if "isAdmin" in d:
        if u["user_type"] == "reviewer" and d["isAdmin"]:
            raise ApiError(422, "INVALID", "Reviewers cannot be granted admin privileges.")
        if uid == g.user["id"] and not d["isAdmin"]:
            raise ApiError(422, "INVALID", "You cannot revoke your own admin privileges.")
        upd["is_admin"] = 1 if d["isAdmin"] else 0
    if "active" in d:
        if uid == g.user["id"] and not d["active"]:
            raise ApiError(422, "INVALID", "You cannot deactivate yourself.")
        upd["active"] = 1 if d["active"] else 0
    if d.get("password"):
        if len(str(d["password"])) < 8:
            raise ApiError(422, "WEAK_PASSWORD", "Password must be at least 8 characters.")
        upd["password_hash"] = hash_password(str(d["password"]))
        upd["token_version"] = int(u.get("token_version") or 0) + 1
    if upd:
        g.db.update("users", uid, upd)
    return jsonify(user_dict(g.db.one("SELECT * FROM users WHERE id = ?", [uid])))


# ---------------------------------------------------------------- feedback (B18)
@bp.post("/feedback")
@login_required
def leave_feedback():
    d = request.get_json(silent=True) or {}
    text = str(d.get("text") or "").strip()
    if not text:
        raise ApiError(422, "INVALID", "Write some feedback first.")
    g.db.insert("feedback", {"id": new_id(), "user_id": g.user["id"], "user_name": g.user["name"], "text": text[:5000],
                             "page": str(d.get("page") or "")[:300], "created_at": now()})
    return jsonify(ok=True), 201


@bp.get("/feedback")
@admin_required
def list_feedback():
    rows = g.db.all("SELECT * FROM feedback ORDER BY created_at DESC")
    return jsonify(items=[{"id": r["id"], "user": r["user_name"], "text": r["text"], "page": r["page"] or "",
                           "createdOn": r["created_at"]} for r in rows])
