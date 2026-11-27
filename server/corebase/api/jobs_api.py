"""Import / export job creation, job list (Events → Jobs tab), downloads."""
from __future__ import annotations

import json

from flask import Blueprint, current_app, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..errors import ApiError
from ..jobs import COORD_DEFS, expand_upload, job_name, plan_file, read_csv, store_file
from ..services import activity_bundle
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


def _new_job(kind: str, project: dict, params: dict, key: str | None, activity_name: str | None = None) -> dict:
    j = {"id": new_id(), "type": kind, "name": job_name(project["name"], kind, activity_name), "project_id": project["id"],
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
    from ..security import require_activity
    require_activity(pid, activity_id)
    files = request.files.getlist("files")
    if not files:
        raise ApiError(422, "INVALID", "Choose at least one .csv or .xlsx file.")
    ids = []
    for name, data in _expanded(files):
        ids.append(store_file(g.db, name, data, "text/csv", g.user["id"]))
    try:
        mapping = json.loads(request.form.get("mapping") or "{}")
    except ValueError:
        raise ApiError(422, "INVALID", "Mapping must be JSON.") from None
    existing = request.form.get("existing", "update")
    if existing not in ("update", "create_only"):
        raise ApiError(422, "INVALID", "Unknown option for existing holes.")
    j = _new_job("import", project, {"activityId": activity_id, "fileIds": ids, "mapping": mapping,
                                     "existing": existing}, key,
                 (g.db.one("SELECT name FROM activities WHERE id = ?", [activity_id]) or {}).get("name"))
    return jsonify(job_dict(j)), 202


def _expanded(files) -> list[tuple[str, bytes]]:
    """Uploaded .csv / .xlsx files → [(name, csv bytes)], one entry per worksheet; names must be unique."""
    limit = current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    out: list[tuple[str, bytes]] = []
    for f in files:
        name = f.filename or ""
        if not name.lower().endswith((".csv", ".xlsx")):
            raise ApiError(422, "INVALID", f"{name} is not a .csv or .xlsx file.")
        data = f.read()
        if len(data) > limit:
            raise ApiError(413, "TOO_LARGE", f"{name} is too large.")
        try:
            out += expand_upload(name, data)
        except ValueError as e:
            raise ApiError(422, "INVALID", f"{name}: {e}.") from None
    names = [n for n, _ in out]
    dup = next((n for n in names if names.count(n) > 1), None)
    if dup:
        raise ApiError(422, "INVALID", f"Two uploads produce the same file name {dup}. Rename one and try again.")
    return out


@bp.post("/projects/<pid>/imports/preview")
@login_required
def preview_import(pid: str):
    """Mapping step: suggest a target and column mapping for each file (nothing is stored)."""
    require_project(pid, "edit")
    activity_id = request.form.get("activityId", "")
    if not g.db.one("SELECT 1 AS x FROM project_activities WHERE project_id = ? AND activity_id = ?", [pid, activity_id]):
        raise ApiError(422, "INVALID", "Choose an activity of this project.")
    from ..security import require_activity
    require_activity(pid, activity_id)
    b = activity_bundle(g.db, activity_id)
    targets = [{"id": "header", "name": b["header"]["name"] or "Header", "kind": "header",
                "fields": [{"id": f["id"], "name": f["name"], "type": f["type"], "required": f.get("required", False)}
                           for f in b["header"]["fields"] if f["type"] != "file"]}]
    targets.append({"id": "coordinates", "name": "Coordinates", "kind": "coordinates",
                    "fields": [{"id": d["id"], "name": d["name"], "type": d["type"], "required": d["id"] in ("x", "y")}
                               for d in COORD_DEFS]})
    targets += [{"id": t["id"], "name": t["name"], "kind": t["rule_type"],
                 "fields": [{"id": c["id"], "name": c["name"], "type": c["type"], "required": c.get("required", False)}
                            for c in t["columns"]]} for t in b["tables"]]
    files = []
    existing: dict[str, str] = {}
    for fname, data in _expanded(request.files.getlist("files")):
        rows = read_csv(data)
        if not rows:
            files.append({"name": fname, "columns": [], "sample": [], "rowCount": 0, "error": "File is empty"})
            continue
        head = [h.strip() for h in rows[0]]
        plan = plan_file(head, {}, b["header"]["fields"], b["tables"])
        col = lambda i: head[i] if i is not None else ""  # noqa: E731
        if plan["hole_idx"] is not None:   # C3: tell the dialog which holes already exist
            for r in rows[1:]:
                n = (r[plan["hole_idx"]] if plan["hole_idx"] < len(r) else "").strip()
                if n and n.lower() not in existing:
                    if g.db.one("SELECT id FROM holes WHERE project_id = ? AND activity_id = ? AND LOWER(hole_number) = ?",
                                [pid, activity_id, n.lower()]):
                        existing[n.lower()] = n
        files.append({"name": fname, "columns": head, "sample": rows[1:4], "rowCount": max(0, len(rows) - 1),
                      "error": plan["error"][1] if plan["error"] else None,
                      "mapping": {"target": plan["target"], "holeColumn": col(plan["hole_idx"]),
                                  "fromColumn": col(plan["from_idx"]), "toColumn": col(plan["to_idx"]),
                                  "columns": {head[i]: d["id"] for i, d in plan["colmap"].items()} |
                                             {h: "" for h in plan["unmapped"]}}})
    return jsonify(targets=targets, files=files, existingHoles=sorted(existing.values()))


EXPORT_KEYS = {"holeIds", "templateId", "idempotencyKey", "destinations", "grid", "encoding", "dateFormat", "quoting",
               "includeSystemFields", "includeId", "includeFiles", "includeChildFiles", "includeMetadata"}


def export_options(d: dict) -> dict:
    """Export Options modal (OBS-069). Unknown parameters are rejected rather than ignored."""
    from ..jobs import ENCODINGS, QUOTINGS
    extra = sorted(set(d) - EXPORT_KEYS)
    if extra:
        raise ApiError(422, "INVALID", f"Unknown export option: {extra[0]}.")
    dest = d.get("destinations") or ["csv"]
    if not isinstance(dest, list) or not dest or any(x not in ("csv", "xlsx") for x in dest):
        raise ApiError(422, "INVALID", "Destination must be CSV File and/or Excel File.")
    out = {"destinations": dest,
           "encoding": d.get("encoding") or "utf-8", "quoting": d.get("quoting") or "all",
           "dateFormat": d.get("dateFormat") or "mdy", "grid": d.get("grid") or "default"}
    if out["encoding"] not in ENCODINGS:
        raise ApiError(422, "INVALID", "Unknown file encoding.")
    if out["quoting"] not in QUOTINGS:
        raise ApiError(422, "INVALID", "Unknown CSV quoting option.")
    if out["dateFormat"] not in ("iso", "mdy", "dmy"):
        raise ApiError(422, "INVALID", "Unknown date format.")
    if out["grid"] != "default" and not g.db.one("SELECT id FROM grids WHERE id = ?", [out["grid"]]):
        raise ApiError(422, "INVALID", "Unknown grid.")
    for k in ("includeSystemFields", "includeId", "includeFiles", "includeChildFiles", "includeMetadata"):
        if k in d:
            out[k] = bool(d[k])
    return out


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
    params = {"holeIds": hole_ids, **export_options(d)}
    if d.get("templateId"):
        t = g.db.one("SELECT * FROM export_templates WHERE id = ? AND project_id = ?", [d["templateId"], pid])
        if not t or not (t["shared"] or t["created_by"] == g.user["id"] or g.user["is_admin"]):
            raise ApiError(422, "INVALID", "Unknown export template.")
        opts = loads(t.get("options"), {}) if t.get("options") else {}
        params["template"] = {"files": loads(t["files"], []), "includeFiles": bool(t["include_files"]),
                              "quoting": t["quoting"], "dateFormat": t["date_format"],
                              "encoding": t.get("encoding") or "utf-8", **opts}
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
    q = (request.args.get("q") or "").strip().lower()   # B15: server-side search
    if q:
        rows = [j for j in rows if q in f"{j['name']} {j['type']} {j.get('error_summary') or ''}".lower()]
    pnames = {p["id"]: p["name"] for p in g.db.all("SELECT id, name FROM projects")}
    return jsonify(items=[job_dict(j) | {"projectName": pnames.get(j["project_id"], "")} for j in rows[(page - 1) * size: page * size]], total=len(rows),
                   page=page, size=size)


@bp.get("/jobs/<jid>")
@login_required
def get_job(jid: str):
    j = g.db.one("SELECT * FROM jobs WHERE id = ?", [jid])
    if not j or (j["created_by"] != g.user["id"] and not g.user["is_admin"]):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    return jsonify(job_dict(j))
