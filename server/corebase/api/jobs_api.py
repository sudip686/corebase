"""Import / export job creation, job list (Events → Jobs tab), downloads."""
from __future__ import annotations

import json

from flask import Blueprint, current_app, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..errors import ApiError
from ..jobs import job_name, store_file
from ..security import login_required, require_hole, require_project
from .projects import page_args

bp = Blueprint("jobs", __name__)


def job_dict(j: dict) -> dict:
    return {"id": j["id"], "type": j["type"], "name": j["name"], "projectId": j["project_id"],
            "status": j["status"], "progress": j["progress"], "summary": j.get("error_summary") or "",
            "outputFileId": j.get("output_file_id"), "logFileId": j.get("log_file_id"),
            "createdOn": j["created_at"], "startedOn": j.get("started_at"), "finishedOn": j.get("finished_at"),
            "expiresOn": j.get("expires_at")}


def _existing(key: str | None):
    if not key:
        return None
    return g.db.one("SELECT * FROM jobs WHERE idempotency_key = ?", [f"{g.user['id']}:{key}"])


def _new_job(kind: str, project: dict, params: dict, key: str | None) -> dict:
    j = {"id": new_id(), "type": kind, "name": job_name(project["name"], kind), "project_id": project["id"],
         "status": "queued", "progress": 0, "params": dumps(params),
         "idempotency_key": f"{g.user['id']}:{key}" if key else None, "created_by": g.user["id"],
         "created_at": now()}
    g.db.insert("jobs", j)
    return j


@bp.post("/projects/<pid>/imports")
@login_required
def create_import(pid: str):
    project = require_project(pid, "edit")
    key = request.headers.get("Idempotency-Key") or request.form.get("idempotencyKey")
    if (prev := _existing(key)):
        return jsonify(job_dict(prev)), 200
    activity_id = request.form.get("activityId", "")
    if not g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, activity_id]):
        raise ApiError(422, "INVALID", "Choose an activity of this project.")
    files = request.files.getlist("files")
    if not files:
        raise ApiError(422, "INVALID", "Choose at least one .csv file.")
    ids = []
    limit = current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    for f in files:
        if not (f.filename or "").lower().endswith(".csv"):
            raise ApiError(422, "INVALID", f"{f.filename} is not a .csv file.")
        data = f.read()
        if len(data) > limit:
            raise ApiError(413, "TOO_LARGE", f"{f.filename} is too large.")
        ids.append(store_file(g.db, f.filename, data, "text/csv", g.user["id"]))
    try:
        mapping = json.loads(request.form.get("mapping") or "{}")
    except ValueError:
        raise ApiError(422, "INVALID", "Mapping must be JSON.") from None
    j = _new_job("import", project, {"activityId": activity_id, "fileIds": ids, "mapping": mapping}, key)
    return jsonify(job_dict(j)), 202


@bp.post("/projects/<pid>/exports")
@login_required
def create_export(pid: str):
    project = require_project(pid)
    d = request.get_json(silent=True) or {}
    key = request.headers.get("Idempotency-Key") or d.get("idempotencyKey")
    if (prev := _existing(key)):
        return jsonify(job_dict(prev)), 200
    hole_ids = d.get("holeIds") or []
    if not hole_ids:
        raise ApiError(422, "INVALID", "Select at least one hole to export.")
    for hid in hole_ids:
        hole, _ = require_hole(hid)
        if hole["project_id"] != pid:
            raise ApiError(422, "INVALID", "All holes must belong to this project.")
    params = {"holeIds": hole_ids, "quoting": "all" if d.get("quoting") == "all" else "minimal",
              "dateFormat": "mdy" if d.get("dateFormat") == "mdy" else "iso"}
    j = _new_job("export", project, params, key)
    return jsonify(job_dict(j)), 202


@bp.get("/jobs")
@login_required
def list_jobs():
    page, size = page_args()
    sql, params = "SELECT * FROM jobs", []
    if not g.user["is_admin"]:
        sql += " WHERE created_by = ?"
        params.append(g.user["id"])
    rows = g.db.all(sql + " ORDER BY created_at DESC", params)
    return jsonify(items=[job_dict(j) for j in rows[(page - 1) * size: page * size]], total=len(rows),
                   page=page, size=size)


@bp.get("/jobs/<jid>")
@login_required
def get_job(jid: str):
    j = g.db.one("SELECT * FROM jobs WHERE id = ?", [jid])
    if not j or (j["created_by"] != g.user["id"] and not g.user["is_admin"]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    return jsonify(job_dict(j))
