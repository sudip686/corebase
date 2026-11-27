"""Passwords, tokens, current user and permission helpers."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from functools import wraps

import jwt
from flask import current_app, g, request

from .errors import ApiError


# ---------------------------------------------------------------- passwords (stdlib scrypt)
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        salt, dk = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
        test = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=len(dk))
        return hmac.compare_digest(test, dk)
    except Exception:
        return False


# ---------------------------------------------------------------- tokens
def make_token(user_id: str, token_version: int = 0) -> str:
    cfg = current_app.config
    payload = {"sub": user_id, "tv": int(token_version or 0), "iat": int(time.time()), "exp": int(time.time()) + cfg["TOKEN_TTL_SECONDS"]}
    return jwt.encode(payload, cfg["SECRET_KEY"], algorithm="HS256")


DOWNLOAD_TTL = 60


def is_download_path(path: str) -> bool:
    """Only file and CSV/list export routes can be opened with a ?dl= token."""
    import re
    return bool(re.fullmatch(r"/api/files/[\w-]+|/api/[\w/-]+\.csv|/api/[\w/-]+/export", path))


def make_download_token(user: dict, path: str) -> str:
    payload = {"sub": user["id"], "tv": int(user.get("token_version") or 0), "typ": "dl", "dl": path,
               "exp": int(time.time()) + DOWNLOAD_TTL}
    return jwt.encode(payload, current_app.config["SECRET_KEY"], algorithm="HS256")


def _user_from_download_token(tok: str) -> dict | None:
    try:
        payload = jwt.decode(tok, current_app.config["SECRET_KEY"], algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "dl" or payload.get("dl") != request.path or not isinstance(payload.get("sub"), str) \
            or not is_download_path(request.path):
        return None
    user = g.db.one("SELECT * FROM users WHERE id = ? AND active = 1", [payload["sub"]])
    return user if user and int(payload.get("tv", 0)) == int(user.get("token_version") or 0) else None


def _user_from_token() -> dict | None:
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    # B24: browser-opened downloads carry a short-lived, single-path ?dl= token, never the session JWT
    if token is None and request.method == "GET" and request.args.get("dl"):
        return _user_from_download_token(request.args["dl"])
    if not token:
        return None
    if token.startswith("cbt_"):  # personal API token
        import hashlib
        t = g.db.one("SELECT * FROM api_tokens WHERE token_hash = ? AND revoked = 0", [hashlib.sha256(token.encode()).hexdigest()])
        if not t:
            return None
        from .db import now
        g.db.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", [now(), t["id"]])
        return g.db.one("SELECT * FROM users WHERE id = ? AND active = 1", [t["user_id"]])
    try:
        payload = jwt.decode(token, current_app.config["SECRET_KEY"], algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if not isinstance(payload.get("sub"), str) or "dl" in payload or payload.get("typ") == "dl":
        return None  # C1: download tokens are never session tokens
    user = g.db.one("SELECT * FROM users WHERE id = ? AND active = 1", [payload["sub"]])
    if user:
        from .api.users import is_expired
        if is_expired(user):
            return None  # BR-ACC-03: an expired subscription ends existing sessions too
    if user and int(payload.get("tv", 0)) != int(user.get("token_version") or 0):
        return None  # password changed or sessions revoked since this token was issued
    return user


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        user = _user_from_token()
        if not user:
            raise ApiError(401, "UNAUTHENTICATED", "Please sign in.")
        g.user = user
        return fn(*a, **kw)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not g.user["is_admin"]:
            raise ApiError(403, "FORBIDDEN", "Only administrators can do this.")
        return fn(*a, **kw)
    return wrapper


# ---------------------------------------------------------------- project access
def project_role(project_id: str) -> str | None:
    """'admin' | 'editor' | 'reader' | None (no access)."""
    u = g.user
    if u["is_admin"]:
        return "admin"
    m = g.db.one("SELECT role FROM project_members WHERE project_id = ? AND user_id = ?", [project_id, u["id"]])
    if not m:
        # OBS-039: a user assigned only to some activities of the project works on those activities
        if not g.db.one("SELECT 1 AS x FROM project_activity_members WHERE project_id = ? AND user_id = ?", [project_id, u["id"]]):
            return None
        return "reader" if u["user_type"] == "reviewer" else "editor"
    if u["user_type"] == "reviewer":
        return "reader"
    return m["role"]


def allowed_activities(project_id: str) -> set[str] | None:
    """None = every activity of the project (admins and project-level users); otherwise the activities
    the user is assigned to (OBS-039 Assign/Unassign Users on an activity row)."""
    u = g.user
    if u["is_admin"] or g.db.one("SELECT 1 AS x FROM project_members WHERE project_id = ? AND user_id = ?", [project_id, u["id"]]):
        return None
    return {r["activity_id"] for r in g.db.all("SELECT activity_id FROM project_activity_members WHERE project_id = ? AND user_id = ?",
                                                [project_id, u["id"]])}


def require_activity(project_id: str, activity_id: str) -> None:
    allowed = allowed_activities(project_id)
    if allowed is not None and activity_id not in allowed:
        raise ApiError(404, "NOT_FOUND", "Not found.")


def require_project(project_id: str, level: str = "read") -> dict:
    """Return the project or raise 404 (no existence leak) / 403 (read-only user)."""
    project = g.db.one("SELECT * FROM projects WHERE id = ?", [project_id])
    role = project_role(project_id) if project else None
    if not project or not role:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if level == "edit" and role == "reader":
        raise ApiError(403, "READ_ONLY", "You have read-only access to this project.")
    project["_role"] = role
    return project


def require_hole(hole_id: str, level: str = "read") -> tuple[dict, dict]:
    hole = g.db.one("SELECT * FROM holes WHERE id = ?", [hole_id])
    if not hole:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    project = require_project(hole["project_id"], level)
    require_activity(hole["project_id"], hole["activity_id"])
    return hole, project
