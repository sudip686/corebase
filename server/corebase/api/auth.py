from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from ..errors import ApiError
from ..security import hash_password, login_required, make_token, verify_password

bp = Blueprint("auth", __name__)


def me_dict(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "name": u["name"], "isAdmin": bool(u["is_admin"]),
            "userType": u["user_type"], "build": current_app.config["BUILD"]}


@bp.post("/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).lower().strip()
    user = g.db.one("SELECT * FROM users WHERE email = ?", [email])
    if not user or not user["active"] or not verify_password(str(data.get("password", "")), user["password_hash"]):
        raise ApiError(401, "INVALID_LOGIN", "Email or password is incorrect.")
    from .users import is_expired
    if is_expired(user):   # BR-ACC-03
        raise ApiError(403, "SUBSCRIPTION_EXPIRED", "Your subscription has expired. Contact your administrator.")
    return jsonify(token=make_token(user["id"], user.get("token_version")), user=me_dict(user))


@bp.get("/me")
@login_required
def me():
    return jsonify(me_dict(g.user))


@bp.post("/me/password")
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    if not verify_password(str(data.get("current", "")), g.user["password_hash"]):
        raise ApiError(400, "INVALID_PASSWORD", "Current password is incorrect.")
    new = str(data.get("new", ""))
    if len(new) < 8:
        raise ApiError(422, "WEAK_PASSWORD", "New password must be at least 8 characters.")
    tv = int(g.user.get("token_version") or 0) + 1
    g.db.update("users", g.user["id"], {"password_hash": hash_password(new), "token_version": tv})
    return jsonify(ok=True, token=make_token(g.user["id"], tv))  # other sessions are signed out


@bp.post("/download-token")
@login_required
def download_token():
    """B24: a 60-second token valid for one GET download path (files, CSV exports)."""
    path = str((request.get_json(silent=True) or {}).get("path") or "")
    from ..security import is_download_path, make_download_token
    if not is_download_path(path):
        raise ApiError(422, "INVALID", "Give the download path.")
    return jsonify(token=make_download_token(g.user, path))
