"""Export Templates: named, reusable export layouts per project (files, columns, CSV options)."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..errors import ApiError
from ..security import login_required, require_project
from ..services import activity_bundle, user_name
from .projects import page_args, visible_projects

bp = Blueprint("export_templates", __name__)


def tpl_dict(t: dict) -> dict:
    p = g.db.one("SELECT name FROM projects WHERE id = ?", [t["project_id"]])
    return {"id": t["id"], "projectId": t["project_id"], "projectName": p["name"] if p else "", "type": "drillhole",
            "name": t["name"], "code": t["code"] or "", "description": t["description"] or "", "shared": bool(t["shared"]),
            "quoting": t["quoting"], "dateFormat": t["date_format"], "includeFiles": bool(t["include_files"]),
            "encoding": t.get("encoding") or "utf-8", **_opts(t),
            "files": loads(t["files"], []), "createdBy": user_name(g.db, t["created_by"]),
            "createdOn": t["created_at"], "modifiedOn": t["updated_at"], "canEdit": _can_edit(t)}


OPTION_KEYS = ("destinations", "grid", "includeMetadata", "includeChildFiles", "includeSystemFields", "includeId")


def _opts(t: dict) -> dict:
    o = loads(t.get("options"), {}) if t.get("options") else {}
    return {"destinations": o.get("destinations") or ["csv"], "grid": o.get("grid") or "default",
            "includeMetadata": bool(o.get("includeMetadata")), "includeChildFiles": bool(o.get("includeChildFiles")),
            "includeSystemFields": bool(o.get("includeSystemFields", False)), "includeId": bool(o.get("includeId"))}


def _can_edit(t: dict) -> bool:
    return bool(g.user["is_admin"]) or t["created_by"] == g.user["id"]


def _visible(t: dict, allowed: set[str]) -> bool:
    return t["project_id"] in allowed and (t["shared"] or t["created_by"] == g.user["id"] or g.user["is_admin"])


def _get(tid: str) -> dict:
    t = g.db.one("SELECT * FROM export_templates WHERE id = ?", [tid])
    if not t or not _visible(t, {p["id"] for p in visible_projects()}):
        raise ApiError(404, "NOT_FOUND", "Not found.")
    return t


def _clean(d: dict, project_id: str, cur_options: str | None = None) -> dict:
    out = {}
    if "name" in d:
        out["name"] = str(d["name"]).strip()
        if not out["name"]:
            raise ApiError(422, "INVALID", "Name is required.")
    for k in ("code", "description"):
        if k in d:
            out[k] = str(d[k] or "").strip()
    if "shared" in d:
        out["shared"] = 1 if d["shared"] else 0
    if "includeFiles" in d:
        if not isinstance(d["includeFiles"], bool):
            raise ApiError(422, "INVALID", "includeFiles must be true or false.")
        out["include_files"] = 1 if d["includeFiles"] else 0
    from ..jobs import ENCODINGS, QUOTINGS
    if "quoting" in d:
        if d["quoting"] not in QUOTINGS:
            raise ApiError(422, "INVALID", "Unknown CSV quoting option.")
        out["quoting"] = d["quoting"]
    if "encoding" in d:
        if d["encoding"] not in ENCODINGS:
            raise ApiError(422, "INVALID", "Unknown file encoding.")
        out["encoding"] = d["encoding"]
    if any(k in d for k in OPTION_KEYS):
        cur = loads(cur_options, {}) if cur_options else {}
        for k in OPTION_KEYS:
            if k in d:
                cur[k] = d[k]
        for k in ("includeMetadata", "includeChildFiles", "includeSystemFields", "includeId"):   # C12
            if k in d and not isinstance(d[k], bool):
                raise ApiError(422, "INVALID", f"{k} must be true or false.")
        dest = cur.get("destinations") or ["csv"]
        if not isinstance(dest, list) or not dest or any(x not in ("csv", "xlsx") for x in dest):
            raise ApiError(422, "INVALID", "Destination must be CSV Files and/or Excel Files.")
        if (cur.get("grid") or "default") != "default" and not g.db.one("SELECT id FROM grids WHERE id = ?", [cur["grid"]]):
            raise ApiError(422, "INVALID", "Unknown grid.")   # C8
        out["options"] = dumps(cur)
    if "dateFormat" in d:
        out["date_format"] = d["dateFormat"] if d["dateFormat"] in ("iso", "mdy", "dmy") else "iso"
    if "files" in d:
        valid = {"header", "coordinates"}
        cols: dict[str, set] = {"header": set(), "coordinates": set()}
        for pa in g.db.all("SELECT activity_id FROM project_activities WHERE project_id = ?", [project_id]):
            b = activity_bundle(g.db, pa["activity_id"])
            cols["header"] |= {f["id"] for f in b["header"]["fields"]}
            for t in b["tables"]:
                valid.add(t["id"])
                cols[t["id"]] = {c["id"] for c in t["columns"]}
        files = []
        for f in d["files"] or []:
            if f.get("source") not in valid:
                raise ApiError(422, "INVALID", "Each output file needs a table from this project.")
            name = str(f.get("name") or "").strip()
            if not name:
                raise ApiError(422, "INVALID", "Each output file needs a name.")
            ok = cols.get(f["source"], set())
            labels = {str(k): str(v).strip() for k, v in (f.get("labels") or {}).items()
                      if str(v).strip() and (k in ("hole", "from", "to", "depth", "grid", "x", "y", "z") or k in ok or "." in k)}
            files.append({"id": f.get("id") or new_id(), "name": name, "source": f["source"],
                          # OBS-024: own columns, merged "{tableId}.{columnId}" columns and <sample_result_columns>
                          "columns": [c for c in f.get("columns") or [] if c in ok or c == "<sample_result_columns>" or
                                      ("." in c and c.split(".", 1)[1] in cols.get(c.split(".", 1)[0], set()))],
                          # B19: removing every column keeps the file to its key columns, not all columns
                          "allColumns": bool(f.get("allColumns", not f.get("columns"))), "labels": labels})
        out["files"] = dumps(files)
    return out


@bp.get("/export-templates")
@login_required
def list_templates():
    page, size = page_args()
    allowed = {p["id"] for p in visible_projects()}
    rows = [t for t in g.db.all("SELECT * FROM export_templates ORDER BY name") if _visible(t, allowed)]
    if request.args.get("projectId"):
        rows = [t for t in rows if t["project_id"] == request.args["projectId"]]
    q = (request.args.get("q") or "").lower()
    if q:
        rows = [t for t in rows if q in (t["name"] + " " + (t["description"] or "")).lower()]
    return jsonify(items=[tpl_dict(t) for t in rows[(page - 1) * size: page * size]], total=len(rows), page=page, size=size)


@bp.get("/export-templates/<tid>")
@login_required
def get_template(tid: str):
    return jsonify(tpl_dict(_get(tid)))


@bp.post("/export-templates")
@login_required
def create_template():
    d = request.get_json(silent=True) or {}
    require_project(d.get("projectId", ""))
    if not str(d.get("name", "")).strip():
        raise ApiError(422, "INVALID", "Name is required.")
    t = now()
    row = {"id": new_id(), "project_id": d["projectId"], "name": "", "code": "", "description": "", "shared": 1,
           "quoting": "all", "date_format": "mdy", "encoding": "utf-8", "include_files": 0, "files": "[]",
           "created_by": g.user["id"], "created_at": t, "updated_at": t}
    row.update(_clean(d, d["projectId"]))
    g.db.insert("export_templates", row)
    return jsonify(tpl_dict(row)), 201


@bp.put("/export-templates/<tid>")
@login_required
def save_template(tid: str):
    t = _get(tid)
    if not _can_edit(t):
        raise ApiError(403, "READ_ONLY", "Only the owner or an administrator can change this template.")
    upd = _clean(request.get_json(silent=True) or {}, t["project_id"], t.get("options"))
    upd["updated_at"] = now()
    g.db.update("export_templates", tid, upd)
    return jsonify(tpl_dict(_get(tid)))


@bp.delete("/export-templates/<tid>")
@login_required
def delete_template(tid: str):
    t = _get(tid)
    if not _can_edit(t):
        raise ApiError(403, "READ_ONLY", "Only the owner or an administrator can delete this template.")
    g.db.execute("DELETE FROM export_templates WHERE id = ?", [tid])
    return jsonify(ok=True)
