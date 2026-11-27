"""Sampling: configuration (analytes, lab services, reference material, workflows), sample dispatch,
lab certificate import with QAQC checks, result status changes, release, hole results and QAQC chart data."""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal

from flask import Blueprint, Response, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..domain import qaqc
from ..errors import ApiError, content_disposition
from ..jobs import read_csv, store_file, xlsx_sheets
from ..security import admin_required, login_required, require_hole, require_project
from ..services import activity_bundle, emit, rows_for, user_name
from .projects import page_args

bp = Blueprint("sampling", __name__)
STATUS_LABEL = {"imported": "Imported", "passed": "Passed", "warning": "Warning", "failed": "Failed",
                "accepted_with_failure": "Accepted with failure", "undefined": "Undefined"}
TYPE_CODES = {"orig": "ORIG", "original": "ORIG", "fdup": "FDUP", "field duplicate": "FDUP", "dup": "FDUP",
              "std": "STD", "standard": "STD", "standard (crm)": "STD", "crm": "STD", "blk": "BLK", "blank": "BLK"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# ================================================================ configuration
def analyte_dict(a):
    return {"id": a["id"], "code": a["code"], "name": a["name"] or "", "unit": a["unit"],
            "lowerDl": a["lower_dl"] or "", "upperDl": a["upper_dl"] or ""}


def service_dict(s):
    return {"id": s["id"], "code": s["code"], "laboratory": s["laboratory"] or "", "serviceType": s["service_type"],
            "description": s["description"] or "", "analyteIds": loads(s["analyte_ids"], [])}


def crm_dict(c):
    return {"id": c["id"], "code": c["code"], "kind": c["kind"], "supplier": c["supplier"] or "",
            "certified": loads(c["certified"], {})}


def workflow_dict(w):
    from ..services import header_def
    return {"id": w["id"], "name": w["name"], "description": w["description"] or "",
            "serviceIds": loads(w["service_ids"], []), "modifiedOn": w["updated_at"], "headerId": w.get("header_id") or "",
            "header": header_def(g.db, w.get("header_id")) if w.get("header_id") else None}


def _dec(v, label, required=False):
    if v in (None, ""):
        if required:
            raise ApiError(422, "INVALID", f"{label} is required.")
        return ""
    try:
        Decimal(str(v))
    except Exception:  # noqa: BLE001
        raise ApiError(422, "INVALID", f"{label} must be a number.") from None
    return str(v)


def _unique(table: str, col: str, val: str, exclude: str | None = None):
    r = g.db.one(f"SELECT id FROM {table} WHERE LOWER({col}) = ?", [val.lower()])
    if r and r["id"] != exclude:
        raise ApiError(409, "NAME_TAKEN", f"'{val}' already exists.")


@bp.get("/sampling/config")
@login_required
def sampling_config():
    return jsonify(analytes=[analyte_dict(a) for a in g.db.all("SELECT * FROM analytes ORDER BY code")],
                   services=[service_dict(s) for s in g.db.all("SELECT * FROM lab_services ORDER BY code")],
                   crms=[crm_dict(c) for c in g.db.all("SELECT * FROM crms ORDER BY code")],
                   workflows=[workflow_dict(w) for w in g.db.all("SELECT * FROM workflows ORDER BY name")])


@bp.post("/config/analytes")
@admin_required
def create_analyte():
    d = request.get_json(silent=True) or {}
    code = str(d.get("code", "")).strip()
    if not code or not str(d.get("unit", "")).strip():
        raise ApiError(422, "INVALID", "Code and Unit are required.")
    _unique("analytes", "code", code)
    a = {"id": new_id(), "code": code, "name": str(d.get("name", "")).strip(), "unit": str(d["unit"]).strip(),
         "lower_dl": _dec(d.get("lowerDl"), "Lower detection limit"), "upper_dl": _dec(d.get("upperDl"), "Upper detection limit"),
         "created_at": now()}
    g.db.insert("analytes", a)
    return jsonify(analyte_dict(a)), 201


@bp.put("/config/analytes/<aid>")
@admin_required
def save_analyte(aid):
    a = g.db.one("SELECT * FROM analytes WHERE id = ?", [aid])
    if not a:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd = {}
    if "code" in d:
        upd["code"] = str(d["code"]).strip()
        _unique("analytes", "code", upd["code"], aid)
    for k, col in (("name", "name"), ("unit", "unit")):
        if k in d:
            upd[col] = str(d[k]).strip()
    if "lowerDl" in d:
        upd["lower_dl"] = _dec(d["lowerDl"], "Lower detection limit")
    if "upperDl" in d:
        upd["upper_dl"] = _dec(d["upperDl"], "Upper detection limit")
    g.db.update("analytes", aid, upd)
    return jsonify(analyte_dict({**a, **upd}))


def _service_fields(d, exclude=None):
    out = {}
    if "code" in d:
        out["code"] = str(d["code"]).strip()
        if not out["code"]:
            raise ApiError(422, "INVALID", "Code is required.")
        _unique("lab_services", "code", out["code"], exclude)
    if "laboratory" in d:
        out["laboratory"] = str(d["laboratory"] or "").strip()
    if "description" in d:
        out["description"] = str(d["description"] or "").strip()
    if "serviceType" in d:
        if d["serviceType"] not in ("prep", "analysis"):
            raise ApiError(422, "INVALID", "Service Type must be Sample Prep or Sample Analysis.")
        out["service_type"] = d["serviceType"]
    if "analyteIds" in d:
        known = {a["id"] for a in g.db.all("SELECT id FROM analytes")}
        out["analyte_ids"] = dumps([a for a in d["analyteIds"] if a in known])
    return out


@bp.post("/config/lab-services")
@admin_required
def create_service():
    d = request.get_json(silent=True) or {}
    row = {"id": new_id(), "code": "", "laboratory": "", "service_type": "analysis", "description": "", "analyte_ids": "[]",
           "created_at": now()}
    row.update(_service_fields({"code": d.get("code", ""), **d}))
    g.db.insert("lab_services", row)
    return jsonify(service_dict(row)), 201


@bp.put("/config/lab-services/<sid>")
@admin_required
def save_service(sid):
    s = g.db.one("SELECT * FROM lab_services WHERE id = ?", [sid])
    if not s:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    upd = _service_fields(request.get_json(silent=True) or {}, sid)
    g.db.update("lab_services", sid, upd)
    return jsonify(service_dict({**s, **upd}))


def _crm_fields(d, exclude=None):
    out = {}
    if "code" in d:
        out["code"] = str(d["code"]).strip()
        if not out["code"]:
            raise ApiError(422, "INVALID", "Code is required.")
        _unique("crms", "code", out["code"], exclude)
    if "kind" in d:
        if d["kind"] not in ("standard", "blank"):
            raise ApiError(422, "INVALID", "Type must be Standard or Blank.")
        out["kind"] = d["kind"]
    if "supplier" in d:
        out["supplier"] = str(d["supplier"] or "").strip()
    if "certified" in d:
        known = {a["id"] for a in g.db.all("SELECT id FROM analytes")}
        cert = {}
        for aid, v in (d["certified"] or {}).items():
            if aid in known and (v.get("expected") not in (None, "")):
                cert[aid] = {"expected": _dec(v.get("expected"), "Expected value", True),
                             "sd": _dec(v.get("sd"), "Standard deviation", True)}
        out["certified"] = dumps(cert)
    return out


@bp.post("/config/crms")
@admin_required
def create_crm():
    d = request.get_json(silent=True) or {}
    row = {"id": new_id(), "code": "", "kind": "standard", "supplier": "", "certified": "{}", "created_at": now()}
    row.update(_crm_fields({"code": d.get("code", ""), **d}))
    g.db.insert("crms", row)
    return jsonify(crm_dict(row)), 201


@bp.put("/config/crms/<cid>")
@admin_required
def save_crm(cid):
    c = g.db.one("SELECT * FROM crms WHERE id = ?", [cid])
    if not c:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    upd = _crm_fields(request.get_json(silent=True) or {}, cid)
    g.db.update("crms", cid, upd)
    return jsonify(crm_dict({**c, **upd}))


@bp.post("/config/workflows")
@admin_required
def create_workflow():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    if not name:
        raise ApiError(422, "INVALID", "Name is required.")
    _unique("workflows", "name", name)
    known = {s["id"] for s in g.db.all("SELECT id FROM lab_services")}
    t = now()
    hid = d.get("headerId") or None
    if hid and not g.db.one("SELECT id FROM headers WHERE id = ?", [hid]):
        raise ApiError(422, "INVALID", "Unknown dispatch header.")
    w = {"id": new_id(), "name": name, "description": str(d.get("description", "")).strip(), "header_id": hid,
         "service_ids": dumps([s for s in d.get("serviceIds") or [] if s in known]), "created_at": t, "updated_at": t}
    g.db.insert("workflows", w)
    return jsonify(workflow_dict(w)), 201


@bp.put("/config/workflows/<wid>")
@admin_required
def save_workflow(wid):
    w = g.db.one("SELECT * FROM workflows WHERE id = ?", [wid])
    if not w:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    d = request.get_json(silent=True) or {}
    upd = {"updated_at": now()}
    if "name" in d:
        upd["name"] = str(d["name"]).strip()
        _unique("workflows", "name", upd["name"], wid)
    if "description" in d:
        upd["description"] = str(d["description"] or "")
    if "serviceIds" in d:
        known = {s["id"] for s in g.db.all("SELECT id FROM lab_services")}
        upd["service_ids"] = dumps([s for s in d["serviceIds"] if s in known])
    if "headerId" in d:
        if d["headerId"] and not g.db.one("SELECT id FROM headers WHERE id = ?", [d["headerId"]]):
            raise ApiError(422, "INVALID", "Unknown dispatch header.")
        upd["header_id"] = d["headerId"] or None
    g.db.update("workflows", wid, upd)
    return jsonify(workflow_dict({**w, **upd}))


@bp.delete("/config/<kind>/<oid>")
@admin_required
def delete_config(kind, oid):
    table = {"analytes": "analytes", "lab-services": "lab_services", "crms": "crms", "workflows": "workflows"}.get(kind)
    if not table:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    if kind == "workflows" and g.db.one("SELECT id FROM dispatches WHERE workflow_id = ? LIMIT 1", [oid]):
        raise ApiError(409, "IN_USE", "This workflow is used by a sample dispatch and cannot be deleted.")
    if kind == "analytes" and g.db.one("SELECT id FROM results WHERE analyte_id = ? LIMIT 1", [oid]):
        raise ApiError(409, "IN_USE", "This analyte has results and cannot be deleted.")
    g.db.execute(f"DELETE FROM {table} WHERE id = ?", [oid])
    return jsonify(ok=True)


# ================================================================ samples in holes
def _sample_columns(table: dict) -> dict:
    by = {_norm(c["name"]): c["id"] for c in table["columns"]}
    pick = lambda *names: next((by[n] for n in names if n in by), None)  # noqa: E731
    return {"id": pick("samplenumber", "sampleid", "sample"), "type": pick("sampletype", "type"),
            "crm": pick("crmcode", "crm", "standardcode"), "parent": pick("parentsample", "parent", "originalsample")}


def project_samples(project_id: str, hole_ids: list[str] | None = None) -> list[dict]:
    out = []
    holes = g.db.all("SELECT * FROM holes WHERE project_id = ?", [project_id])
    for h in holes:
        if hole_ids is not None and h["id"] not in hole_ids:
            continue
        b = activity_bundle(g.db, h["activity_id"])
        for t in b["tables"]:
            if t["special_type"] != "samples":
                continue
            cols = _sample_columns(t)
            if not cols["id"]:
                continue
            for r in rows_for(g.db, h["id"], t["id"]):
                v = loads(r["vals"], {})
                sid = str(v.get(cols["id"]) or "").strip()
                if not sid:
                    continue
                typ = TYPE_CODES.get(str(v.get(cols["type"]) or "").strip().lower(), "ORIG") if cols["type"] else "ORIG"
                out.append({"sampleId": sid, "holeId": h["id"], "holeNumber": h["hole_number"], "rowId": r["id"],
                            "from": r["depth_from"], "to": r["depth_to"], "type": typ,
                            "crm": str(v.get(cols["crm"]) or "").strip() if cols["crm"] else "",
                            "parent": str(v.get(cols["parent"]) or "").strip() if cols["parent"] else ""})
    return out


def dispatched_ids(project_id: str) -> set[str]:
    """Sample numbers already in a dispatch of this project (numbers are unique per project)."""
    return {r["sample_id"] for r in g.db.all("SELECT s.sample_id FROM dispatch_samples s JOIN dispatches d ON d.id = s.dispatch_id "
                                             "WHERE d.project_id = ?", [project_id])}


@bp.get("/projects/<pid>/samples")
@login_required
def list_samples(pid):
    require_project(pid)
    used = dispatched_ids(pid)
    items = project_samples(pid)
    for s in items:
        s["dispatched"] = s["sampleId"] in used
    counts: dict[str, int] = {}
    for s in items:
        counts[s["sampleId"]] = counts.get(s["sampleId"], 0) + 1
    for s in items:
        s["duplicateId"] = counts[s["sampleId"]] > 1
    return jsonify(items=items)


# ================================================================ dispatches
def dispatch_dict(d, full=False):
    w = g.db.one("SELECT name FROM workflows WHERE id = ?", [d["workflow_id"]])
    n = g.db.one("SELECT COUNT(*) AS n FROM dispatch_samples WHERE dispatch_id = ?", [d["id"]])["n"]
    out = {"id": d["id"], "projectId": d["project_id"], "number": d["number"], "workflowId": d["workflow_id"],
           "workflowName": w["name"] if w else "", "laboratory": d["laboratory"] or "", "notes": d["notes"] or "",
           "status": d["status"], "sampleCount": n, "createdBy": user_name(g.db, d["created_by"]),
           "createdOn": d["created_at"], "dispatchedOn": d.get("dispatched_at"), "releasedOn": d.get("released_at"),
           "headerValues": loads(d.get("header_values"), {})}
    if full:
        wf = g.db.one("SELECT * FROM workflows WHERE id = ?", [d["workflow_id"]])
        out["header"] = workflow_dict(wf)["header"] if wf else None
        out["headerIssues"] = _dispatch_header_issues(out["header"], out["headerValues"])
        out["samples"] = [{"id": s["id"], "sampleId": s["sample_id"], "holeId": s["hole_id"], "from": s["depth_from"],
                           "to": s["depth_to"], "type": s["sample_type"], "crm": s["crm_code"] or "", "parent": s["parent_sample"] or "",
                           "holeNumber": (g.db.one("SELECT hole_number FROM holes WHERE id = ?", [s["hole_id"]]) or {}).get("hole_number", "")}
                          for s in g.db.all("SELECT * FROM dispatch_samples WHERE dispatch_id = ? ORDER BY sample_id", [d["id"]])]
        out["certificates"] = [{"id": c["id"], "version": c["version"], "filename": c["filename"], "fileId": c["file_id"],
                                "createdOn": c["created_at"], "createdBy": user_name(g.db, c["created_by"])}
                               for c in g.db.all("SELECT * FROM certificates WHERE dispatch_id = ? ORDER BY version DESC", [d["id"]])]
        out["analytes"] = [analyte_dict(a) for a in _workflow_analytes(d["workflow_id"])]
        out["results"] = [{"id": r["id"], "sampleId": r["sample_id"], "analyteId": r["analyte_id"], "raw": r["raw"],
                           "value": r["value"], "status": r["status"], "reason": r["reason"] or "", "released": bool(r["released"])}
                          for r in g.db.all("SELECT * FROM results WHERE dispatch_id = ? AND is_current = 1", [d["id"]])]
    return out


def _dispatch_header_issues(header, values):
    from ..domain import validation as V
    from ..services import list_values_map
    return [i.as_dict() for i in V.validate_header(header["fields"], values, list_values_map(g.db))] if header else []


def _clean_header_values(header, raw):
    from ..domain import validation as V
    out = {}
    for f in (header or {}).get("fields", []):
        if f["type"] != "file" and f["id"] in (raw or {}):
            v = V.coerce_value(f, raw[f["id"]])
            if v is not None:
                out[f["id"]] = v
    return out


def _workflow_analytes(workflow_id):
    w = g.db.one("SELECT service_ids FROM workflows WHERE id = ?", [workflow_id])
    ids = []
    for sid in loads(w["service_ids"], []) if w else []:
        s = g.db.one("SELECT analyte_ids FROM lab_services WHERE id = ?", [sid])
        for a in loads(s["analyte_ids"], []) if s else []:
            if a not in ids:
                ids.append(a)
    return [a for a in (g.db.one("SELECT * FROM analytes WHERE id = ?", [i]) for i in ids) if a]


def _get_dispatch(did, level="read"):
    d = g.db.one("SELECT * FROM dispatches WHERE id = ?", [did])
    if not d:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    require_project(d["project_id"], level)
    return d


@bp.get("/projects/<pid>/dispatches")
@login_required
def list_dispatches(pid):
    require_project(pid)
    page, size = page_args()
    rows = g.db.all("SELECT * FROM dispatches WHERE project_id = ? ORDER BY created_at DESC", [pid])
    q = (request.args.get("q") or "").lower()
    if q:
        rows = [d for d in rows if q in d["number"].lower() or q in (d["laboratory"] or "").lower()]
    eligible = [s for s in project_samples(pid) if s["sampleId"] not in dispatched_ids(pid)]
    has_wf = bool(g.db.one("SELECT id FROM workflows LIMIT 1"))
    reason = "" if eligible and has_wf else ("Create an analysis workflow in Site Settings → Sampling first." if not has_wf
                                             else "There are no samples to dispatch. Add sample numbers to a samples table first.")
    return jsonify(items=[dispatch_dict(d) for d in rows[(page - 1) * size: page * size]], total=len(rows),
                   canCreate=not reason, reason=reason, eligibleCount=len(eligible))


@bp.post("/projects/<pid>/dispatches")
@login_required
def create_dispatch(pid):
    require_project(pid, "edit")
    d = request.get_json(silent=True) or {}
    if not g.db.one("SELECT id FROM workflows WHERE id = ?", [d.get("workflowId")]):
        raise ApiError(422, "INVALID", "Choose an analysis workflow.")
    # OBS-034: when an activity lists its sample analysis flows, dispatches of its holes must use one of them
    from ..services import activity_sampling
    for hid in d.get("holeIds") or []:
        h = g.db.one("SELECT activity_id FROM holes WHERE id = ? AND project_id = ?", [hid, pid])
        a = g.db.one("SELECT name, sampling FROM activities WHERE id = ?", [h["activity_id"]]) if h else None
        if a:
            sm = activity_sampling(a)
            flows = sm["primaryFlows"] + sm["secondaryFlows"]
            if flows and d["workflowId"] not in flows:
                raise ApiError(422, "WORKFLOW_NOT_IN_ACTIVITY", f"This analysis workflow isn't one of the sample analysis flows of {a['name']}.")
    used = dispatched_ids(pid)
    wanted = set(d.get("sampleIds") or [])
    samples = [s for s in project_samples(pid, d.get("holeIds")) if s["sampleId"] not in used
               and (not wanted or s["sampleId"] in wanted)]
    seen = set()
    for s in samples:
        if s["sampleId"] in seen:
            raise ApiError(422, "DUPLICATE_SAMPLE", f"Sample number {s['sampleId']} is used more than once. Fix it before dispatching.")
        seen.add(s["sampleId"])
    if not samples:
        raise ApiError(422, "NO_SAMPLES", "There are no undispatched samples in the selected drill holes.")
    nums = [int(r["number"][4:]) for r in g.db.all("SELECT number FROM dispatches WHERE project_id = ?", [pid]) if r["number"][4:].isdigit()]
    n = max(nums, default=0) + 1
    wf = workflow_dict(g.db.one("SELECT * FROM workflows WHERE id = ?", [d["workflowId"]]))
    row = {"id": new_id(), "project_id": pid, "number": f"DSP-{n:04d}", "workflow_id": d["workflowId"],
           "laboratory": str(d.get("laboratory") or "").strip(), "notes": str(d.get("notes") or "").strip(),
           "status": "draft", "created_by": g.user["id"], "created_at": now(),
           "header_values": dumps(_clean_header_values(wf["header"], d.get("headerValues")))}
    g.db.insert("dispatches", row)
    for s in samples:
        g.db.insert("dispatch_samples", {"id": new_id(), "dispatch_id": row["id"], "sample_id": s["sampleId"], "hole_id": s["holeId"],
                                         "row_id": s["rowId"], "depth_from": s["from"], "depth_to": s["to"], "sample_type": s["type"],
                                         "crm_code": s["crm"], "parent_sample": s["parent"]})
    emit(g.db, g.user, "dispatch.created", f"Created sample dispatch {row['number']} ({len(samples)} samples)", project_id=pid)
    return jsonify(dispatch_dict(row, True)), 201


@bp.get("/dispatches/<did>")
@login_required
def get_dispatch(did):
    return jsonify(dispatch_dict(_get_dispatch(did), True))


@bp.delete("/dispatches/<did>")
@login_required
def delete_dispatch(did):
    d = _get_dispatch(did, "edit")
    if d["status"] != "draft":
        raise ApiError(409, "NOT_DRAFT", "Only draft dispatches can be deleted.")
    g.db.execute("DELETE FROM dispatch_samples WHERE dispatch_id = ?", [did])
    g.db.execute("DELETE FROM dispatches WHERE id = ?", [did])
    return jsonify(ok=True)


@bp.patch("/dispatches/<did>/header")
@login_required
def save_dispatch_header(did):
    d = _get_dispatch(did, "edit")
    if d["status"] != "draft":
        raise ApiError(409, "NOT_DRAFT", "The dispatch header can only be changed while the dispatch is a draft.")
    wf = g.db.one("SELECT * FROM workflows WHERE id = ?", [d["workflow_id"]])
    header = workflow_dict(wf)["header"] if wf else None
    vals = {**loads(d.get("header_values"), {}), **_clean_header_values(header, (request.get_json(silent=True) or {}).get("values"))}
    for f in (header or {}).get("fields", []):
        if f["id"] in ((request.get_json(silent=True) or {}).get("values") or {}) and vals.get(f["id"]) in (None, ""):
            vals.pop(f["id"], None)
    g.db.update("dispatches", did, {"header_values": dumps(vals)})
    return jsonify(dispatch_dict(g.db.one("SELECT * FROM dispatches WHERE id = ?", [did]), True))


@bp.post("/dispatches/<did>/dispatch")
@login_required
def send_dispatch(did):
    d = _get_dispatch(did, "edit")
    if d["status"] != "draft":
        raise ApiError(409, "NOT_DRAFT", "This dispatch has already been sent.")
    wf = g.db.one("SELECT * FROM workflows WHERE id = ?", [d["workflow_id"]])
    missing = _dispatch_header_issues(workflow_dict(wf)["header"] if wf else None, loads(d.get("header_values"), {}))
    if missing:
        raise ApiError(422, "HEADER_INCOMPLETE", "Complete the dispatch header before dispatching.", errors=missing)
    g.db.update("dispatches", did, {"status": "dispatched", "dispatched_at": now()})
    emit(g.db, g.user, "dispatch.sent", f"Dispatched {d['number']} to {d['laboratory'] or 'the laboratory'}", project_id=d["project_id"])
    return jsonify(dispatch_dict({**d, "status": "dispatched", "dispatched_at": now()}, True))


@bp.get("/dispatches/<did>/submittal.csv")
@login_required
def submittal(did):
    d = _get_dispatch(did)
    info = dispatch_dict(d, True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["Dispatch", info["number"], "Laboratory", info["laboratory"], "Workflow", info["workflowName"]])
    for f in (info["header"] or {}).get("fields", []):
        w.writerow([f["name"], info["headerValues"].get(f["id"], "")])
    w.writerow(["Sample ID", "Sample Type", "CRM Code", "Hole", "From", "To"])
    for s in info["samples"]:
        w.writerow([s["sampleId"], s["type"], s["crm"], s["holeNumber"], s["from"] or "", s["to"] or ""])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": content_disposition(f"{info['number']} submittal.csv")})


# ---------------------------------------------------------------- certificates
def _status_for(sample, analyte, value, crms_by_code, values_by_sample):
    if sample["sample_type"] == "STD":
        crm = crms_by_code.get((sample["crm_code"] or "").lower())
        cert = loads(crm["certified"], {}).get(analyte["id"]) if crm else None
        if not cert:
            return "undefined", "No certified value for this standard"
        status, z = qaqc.check_standard(value, Decimal(cert["expected"]), Decimal(cert["sd"]))
        return status, "" if z is None else f"z = {z:.2f}"
    if sample["sample_type"] == "BLK":
        return qaqc.check_blank(value, Decimal(analyte["lower_dl"]) if analyte["lower_dl"] else None), ""
    if sample["sample_type"] == "FDUP" and sample["parent_sample"]:
        orig = values_by_sample.get((sample["parent_sample"], analyte["id"]))
        if value is None or orig is None:
            return "undefined", "Original sample result missing"
        rd = qaqc.relative_difference(value, orig)
        if rd is None:
            return "undefined", ""
        return ("passed" if rd <= Decimal("0.2") else "warning" if rd <= Decimal("0.3") else "failed"), f"RD = {rd * 100:.0f}%"
    return "imported", ""


CERT_INFO_COLUMNS = {"date", "batch", "batchno", "lab", "laboratory", "method", "unit", "units", "comment", "comments",
                     "notes", "note", "type", "sampletype", "qc", "qctype", "from", "to", "hole", "holeid", "holenumber",
                     "received", "datereceived", "reported", "datereported", "certificate", "certificateno", "jobno",
                     "job", "weight", "wt", "wtkg", "recwt", "status", "description", "project", "client", "order"}


@bp.post("/dispatches/<did>/certificates")
@login_required
def import_certificate(did):
    d = _get_dispatch(did, "edit")
    if d["status"] == "draft":
        raise ApiError(409, "NOT_DISPATCHED", "Dispatch the samples before importing a certificate.")
    f = request.files.get("file")
    if not f:
        raise ApiError(422, "INVALID", "Choose a certificate .csv or .xlsx file.")
    data = f.read()
    if (f.filename or "").lower().endswith(".xlsx"):
        try:
            sheets = xlsx_sheets(data)
        except ValueError as e:
            raise ApiError(422, "INVALID", f"{f.filename}: {e}.") from None
        rows = sheets[0][1] if sheets else []
    else:
        rows = read_csv(data)
    if len(rows) < 2:
        raise ApiError(422, "INVALID", "The certificate has no result rows.")
    head = [h.strip() for h in rows[0]]
    keys = [_norm(h) for h in head]
    sidx = next((i for i, k in enumerate(keys) if k in ("sampleid", "sample", "samplenumber", "sampleno", "clientid")), None)
    if sidx is None:
        raise ApiError(422, "INVALID", "No Sample ID column found in the certificate.")
    analytes = _workflow_analytes(d["workflow_id"])
    amap = {}
    for i, k in enumerate(keys):
        for a in analytes:
            c = _norm(a["code"])
            if k == c or k.startswith(c) and k[len(c):] in ("ppm", "ppb", "pct", "gt", _norm(a["unit"])):
                amap[i] = a
    if not amap:
        raise ApiError(422, "INVALID", "No analyte columns of this workflow were found (expected e.g. "
                       + ", ".join(a["code"] for a in analytes) + ").")
    # BR-QC-05 / AT-QC-02: every result column must be in the workflow; information columns are allowed
    unknown_cols = [head[i] for i, k in enumerate(keys) if k and i != sidx and i not in amap and k not in CERT_INFO_COLUMNS]
    if unknown_cols:
        raise ApiError(422, "UNKNOWN_COLUMNS", "Unknown result column(s) not in the workflow: " + ", ".join(unknown_cols) + ".",
                       extra={"columns": unknown_cols})
    samples = {s["sample_id"]: s for s in g.db.all("SELECT * FROM dispatch_samples WHERE dispatch_id = ?", [did])}
    unknown = []
    parsed = []
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        r = r + [""] * (len(head) - len(r))
        sid = r[sidx].strip()
        if sid not in samples:
            unknown.append(sid)
            continue
        for i, a in amap.items():
            val, note = qaqc.parse_result(r[i])
            parsed.append((sid, a, r[i].strip(), val, note))
    version = (g.db.one("SELECT MAX(version) AS v FROM certificates WHERE dispatch_id = ?", [did])["v"] or 0) + 1
    fid = store_file(g.db, f.filename or "certificate.csv", data, "text/csv", g.user["id"])
    cid = new_id()
    g.db.insert("certificates", {"id": cid, "dispatch_id": did, "version": version, "filename": f.filename,
                                 "file_id": fid, "created_by": g.user["id"], "created_at": now()})
    values = {(sid, a["id"]): val for sid, a, _, val, _ in parsed}
    crms = {c["code"].lower(): c for c in g.db.all("SELECT * FROM crms")}
    counts: dict[str, int] = {}
    for sid, a, raw, val, note in parsed:
        status, why = _status_for(samples[sid], a, val, crms, values)
        g.db.execute("UPDATE results SET is_current = 0 WHERE dispatch_id = ? AND sample_id = ? AND analyte_id = ?", [did, sid, a["id"]])
        g.db.insert("results", {"id": new_id(), "dispatch_id": did, "certificate_id": cid, "sample_id": sid, "analyte_id": a["id"],
                                "raw": raw, "value": None if val is None else str(val), "status": status,
                                "reason": "; ".join(x for x in (note, why) if x), "is_current": 1, "released": 0})
        counts[status] = counts.get(status, 0) + 1
    g.db.update("dispatches", did, {"status": "results"})
    emit(g.db, g.user, "certificate.imported", f"Imported certificate v{version} for {d['number']}", project_id=d["project_id"])
    return jsonify(version=version, results=len(parsed), statusCounts=counts, unknownSamples=unknown,
                   dispatch=dispatch_dict({**d, "status": "results"}, True)), 201


@bp.post("/dispatches/<did>/results/status")
@login_required
def change_status(did):
    d = _get_dispatch(did, "edit")
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    if status not in qaqc.STATUSES:
        raise ApiError(422, "INVALID", "Unknown status.")
    reason = str(body.get("reason") or "").strip()
    if not reason:  # BR-QC-04: every manual status change needs a reason and is audited
        raise ApiError(422, "REASON_REQUIRED", "Give a reason for changing the status.")
    n, t = 0, now()
    for rid in body.get("resultIds") or []:
        r = g.db.one("SELECT * FROM results WHERE id = ? AND dispatch_id = ?", [rid, did])
        if r:
            g.db.execute("UPDATE results SET status = ?, reason = ? WHERE id = ?", [status, reason, rid])
            g.db.insert("result_status_history", {"id": new_id(), "result_id": rid, "dispatch_id": did,
                                                  "old_status": r["status"], "new_status": status, "reason": reason,
                                                  "changed_by": g.user["id"], "changed_at": t})
            n += 1
    emit(g.db, g.user, "results.status", f"Changed {n} result(s) of {d['number']} to {STATUS_LABEL[status]}", project_id=d["project_id"])
    return jsonify(dispatch_dict(d, True))


@bp.get("/dispatches/<did>/results/<rid>/history")
@login_required
def result_history(did, rid):
    _get_dispatch(did)
    rows = g.db.all("SELECT * FROM result_status_history WHERE dispatch_id = ? AND result_id = ? ORDER BY changed_at",
                    [did, rid])
    return jsonify(items=[{"from": r["old_status"], "to": r["new_status"], "reason": r["reason"],
                           "by": user_name(g.db, r["changed_by"]), "on": r["changed_at"]} for r in rows])


@bp.post("/dispatches/<did>/release")
@admin_required
def release(did):
    d = _get_dispatch(did, "edit")
    rows = g.db.all("SELECT * FROM results WHERE dispatch_id = ? AND is_current = 1", [did])
    held = [r for r in rows if r["status"] == "failed"]
    ok = [r for r in rows if r["status"] != "failed"]
    for r in ok:
        g.db.execute("UPDATE results SET released = 1 WHERE id = ?", [r["id"]])
    g.db.update("dispatches", did, {"released_at": now()})
    emit(g.db, g.user, "results.released", f"Released {len(ok)} result(s) of {d['number']}", project_id=d["project_id"])
    return jsonify(released=len(ok), held=len(held), dispatch=dispatch_dict(g.db.one("SELECT * FROM dispatches WHERE id = ?", [did]), True))


# ---------------------------------------------------------------- results on holes + QAQC
@bp.get("/holes/<hid>/results")
@login_required
def hole_results(hid):
    hole, _ = require_hole(hid)
    rows = g.db.all("SELECT r.*, s.depth_from, s.depth_to, s.sample_type FROM results r JOIN dispatch_samples s "
                    "ON s.dispatch_id = r.dispatch_id AND s.sample_id = r.sample_id "
                    "WHERE s.hole_id = ? AND r.is_current = 1 AND r.released = 1", [hid])
    analytes = {a["id"]: analyte_dict(a) for a in g.db.all("SELECT * FROM analytes")}
    samples: dict[str, dict] = {}
    for r in rows:
        s = samples.setdefault(r["sample_id"], {"sampleId": r["sample_id"], "from": r["depth_from"], "to": r["depth_to"],
                                                "type": r["sample_type"], "values": {}})
        s["values"][r["analyte_id"]] = {"raw": r["raw"], "value": r["value"], "status": r["status"]}
    used = sorted({a for s in samples.values() for a in s["values"]}, key=lambda a: analytes[a]["code"])
    return jsonify(analytes=[analytes[a] for a in used],
                   samples=sorted(samples.values(), key=lambda s: float(s["from"] or 0)))


@bp.get("/reporting/qaqc")
@login_required
def qaqc_data():
    """Points for QAQC charts. kind = standard | blank | duplicate."""
    from .projects import visible_projects
    allowed = {p["id"] for p in visible_projects()}
    pid = request.args.get("projectId")
    if pid and pid not in allowed:
        raise ApiError(404, "NOT_FOUND", "Not found.")
    kind, analyte_id, crm_code = request.args.get("kind", "standard"), request.args.get("analyteId"), request.args.get("crm", "")
    a = g.db.one("SELECT * FROM analytes WHERE id = ?", [analyte_id]) if analyte_id else None
    if not a:
        raise ApiError(422, "INVALID", "Choose an analyte.")
    rows = g.db.all("SELECT r.*, s.sample_type, s.crm_code, s.parent_sample, d.number, d.project_id, c.created_at AS cert_date "
                    "FROM results r JOIN dispatch_samples s ON s.dispatch_id = r.dispatch_id AND s.sample_id = r.sample_id "
                    "JOIN dispatches d ON d.id = r.dispatch_id JOIN certificates c ON c.id = r.certificate_id "
                    "WHERE r.is_current = 1 AND r.analyte_id = ?", [analyte_id])
    rows = [r for r in rows if r["project_id"] in allowed and (not pid or r["project_id"] == pid)]
    rows.sort(key=lambda r: (r["cert_date"], r["sample_id"]))
    out = {"analyte": analyte_dict(a), "kind": kind, "points": []}
    if kind == "standard":
        crm = g.db.one("SELECT * FROM crms WHERE LOWER(code) = ?", [crm_code.lower()])
        cert = loads(crm["certified"], {}).get(analyte_id) if crm else None
        out["certified"] = cert
        for r in rows:
            if r["sample_type"] == "STD" and (r["crm_code"] or "").lower() == crm_code.lower() and r["value"] is not None:
                z = (Decimal(r["value"]) - Decimal(cert["expected"])) / Decimal(cert["sd"]) if cert else None
                out["points"].append({"sampleId": r["sample_id"], "dispatch": r["number"], "date": r["cert_date"],
                                      "value": float(r["value"]), "z": None if z is None else float(z), "status": r["status"]})
    elif kind == "blank":
        out["limit"] = float(Decimal(a["lower_dl"]) * 5) if a["lower_dl"] else None
        for r in rows:
            if r["sample_type"] == "BLK" and r["value"] is not None:
                out["points"].append({"sampleId": r["sample_id"], "dispatch": r["number"], "date": r["cert_date"],
                                      "value": float(r["value"]), "status": r["status"]})
    else:
        vals = {r["sample_id"]: r for r in rows}
        for r in rows:
            if r["sample_type"] == "FDUP" and r["parent_sample"] in vals and r["value"] is not None and vals[r["parent_sample"]]["value"] is not None:
                out["points"].append({"sampleId": r["sample_id"], "parent": r["parent_sample"], "dispatch": r["number"],
                                      "original": float(vals[r["parent_sample"]]["value"]), "duplicate": float(r["value"]),
                                      "status": r["status"]})
    return jsonify(out)
