"""AI assistant endpoints: status, admin config, model self-registration, ask, direct tool run (admin)."""
from __future__ import annotations

import hmac
import json
import os
import time

from flask import Blueprint, g, jsonify, request

from .. import ai
from ..db import dumps, new_id, now
from ..errors import ApiError
from ..security import admin_required, login_required

bp = Blueprint("ai", __name__)
_PING: dict = {"at": 0.0, "url": "", "res": None}


def _valid_url(url: str) -> str:
    url = (url or "").strip()
    if url and not (url.startswith("https://") or url.startswith("http://")):
        raise ApiError(422, "INVALID", "The model URL must start with https:// (or http:// for a local server).")
    return url


def _public(cfg: dict) -> dict:
    return {"enabled": cfg["enabled"], "url": cfg["url"], "model": cfg["model"], "hasKey": bool(cfg["key"]),
            "registeredAt": cfg["registeredAt"], "registerEnabled": bool(os.environ.get("AI_REGISTER_SECRET"))}


@bp.get("/ai/status")
@login_required
def status():
    cfg = ai.config()
    res = {"online": False}
    if cfg["enabled"] and cfg["url"]:
        if _PING["url"] != cfg["url"] or time.time() - _PING["at"] > 30 or request.args.get("fresh"):
            _PING.update(at=time.time(), url=cfg["url"], res=ai.ping(cfg))
        res = _PING["res"]
    return jsonify(enabled=cfg["enabled"] and bool(cfg["url"]), online=res.get("online", False),
                   error=res.get("error"), model=cfg["model"] or (res.get("models") or [""])[0])


@bp.get("/ai/config")
@admin_required
def get_config():
    return jsonify(_public(ai.config()))


@bp.put("/ai/config")
@admin_required
def put_config():
    d = request.get_json(silent=True) or {}
    cfg = ai.config()
    new = {"enabled": bool(d.get("enabled", cfg["enabled"])), "url": _valid_url(d.get("url", cfg["url"])),
           "model": str(d.get("model", cfg["model"]) or "").strip()[:200], "key": cfg["key"],
           "registeredAt": cfg["registeredAt"]}
    if "key" in d:  # write-only; "" clears it
        new["key"] = str(d["key"] or "").strip()
    ai.set_setting("ai", new)
    _PING["at"] = 0
    return jsonify(_public(ai.config()))


@bp.post("/ai/test")
@admin_required
def test():
    cfg = ai.config()
    p = ai.ping(cfg)
    if not p.get("online"):
        return jsonify(ok=False, error=p.get("error")), 200
    t0 = time.time()
    try:
        msg = ai.chat(cfg, [{"role": "user", "content": "Reply with the single word: ready"}], None)
    except ApiError as e:
        return jsonify(ok=False, error=e.detail, models=p.get("models")), 200
    return jsonify(ok=True, models=p.get("models"), reply=ai.clean_answer(msg.get("content") or "")[:200],
                   ms=int((time.time() - t0) * 1000))


@bp.post("/ai/register")
def register():
    """Called by the model notebook on start-up with its new tunnel URL. Needs AI_REGISTER_SECRET."""
    secret = os.environ.get("AI_REGISTER_SECRET", "")
    given = request.headers.get("X-CoreBase-AI-Secret", "")
    if not secret or len(secret) < 16:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if not hmac.compare_digest(secret.encode(), given.encode()):
        raise ApiError(403, "FORBIDDEN", "Wrong secret.")
    d = request.get_json(silent=True) or {}
    url = _valid_url(d.get("url"))
    if not url:
        raise ApiError(422, "INVALID", "url is required.")
    cfg = ai.config()
    ai.set_setting("ai", {"enabled": True, "url": url, "key": str(d.get("key") or ""), "model": str(d.get("model") or cfg["model"] or ""),
                          "registeredAt": now(), "contextTokens": d.get("contextTokens")})
    _PING["at"] = 0
    return jsonify(ok=True)


@bp.post("/ai/ask")
@login_required
def ask():
    d = request.get_json(silent=True) or {}
    q = str(d.get("question") or "").strip()
    if not q:
        raise ApiError(422, "INVALID", "Type a question.")
    if len(q) > 2000:
        raise ApiError(422, "INVALID", "Question is too long (2000 characters max).")
    since = g.db.one("SELECT COUNT(*) AS n FROM ai_log WHERE user_id = ? AND created_at > ?",
                     [g.user["id"], time.strftime("%Y-%m-%dT%H:%M", time.gmtime(time.time() - 3600))])["n"]
    if since >= int(os.environ.get("AI_HOURLY_LIMIT", "60")):
        raise ApiError(429, "RATE_LIMITED", "Too many questions in the last hour. Try again later.")
    hist = d.get("history") if isinstance(d.get("history"), list) else []
    entry = {"id": new_id(), "user_id": g.user["id"], "question": q, "created_at": now()}
    res = ai.ask(q, hist)
    g.db.insert("ai_log", {**entry, "answer": res["answer"], "steps": dumps(res["steps"]), "ms": res["ms"], "ok": 1})
    return jsonify(res)


@bp.post("/ai/tool")
@admin_required
def tool():
    """Run one assistant tool directly (admin): for testing what the model would see."""
    d = request.get_json(silent=True) or {}
    args = d.get("args") or {}
    if isinstance(args, str):
        args = json.loads(args)
    return jsonify(ai.run_tool(str(d.get("name") or ""), args))
