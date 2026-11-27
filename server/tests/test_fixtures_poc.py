"""AT-POC-05 / AT-POC-06 against docs/06-quality/fixtures (skipped when the local docs are absent),
plus AT-QC-02 / AT-QC-04 and Export Options validation (AT-PAR-08, B19)."""
import io
import json
import os
import zipfile

import pytest

from corebase.jobs import run_pending
from test_import_export_templates import upload

FX = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "06-quality", "fixtures")
need_fx = pytest.mark.skipif(not os.path.isdir(FX), reason="fixtures live in the local docs folder")


def _fx(name, mode="rb"):
    with open(os.path.join(FX, name), mode) as f:
        return f.read()


def north(api):
    """config_north.json built through the API (the Lithology From/To are the table's interval columns)."""
    rt = api.post("/api/config/lists", {"name": "Rock Type", "category": "Lithology"}).json
    api.put(f"/api/config/lists/{rt['id']}", {"values": [{"value": "BAS", "description": "Basalt", "colour": "#2F4F4F"},
                                                         {"value": "GRN", "description": "Granite", "colour": "#F4A460"}]})
    hdr = api.post("/api/config/headers", {"name": "North Drilling Header", "fields": [
        {"name": "Planned Depth", "type": "numeric", "min": 0, "max": 3000, "precision": 1}]}).json
    lith = api.post("/api/config/tables", {"name": "Lithology", "rule_type": "interval", "special_type": "lithology",
                                           "allow_gaps": False, "allow_overlaps": False, "allow_duplicates": False,
                                           "overlap_policy": "reject",
                                           "columns": [{"name": "RockType", "type": "list", "list_id": rt["id"], "required": True},
                                                       {"name": "Comment", "type": "text"}]}).json
    act = api.post("/api/config/activities", {"name": "North Drilling", "header_id": hdr["id"], "table_ids": [lith["id"]],
                                              "auto_increment": False}).json
    proj = api.post("/api/projects", {"name": "North"}).json
    api.post(f"/api/projects/{proj['id']}/activities", {"activityId": act["id"]})
    return proj, act, lith, {c["name"]: c["id"] for c in lith["columns"]}


def _hole(api, proj, act, number):
    h = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": act["id"], "holeNumber": number}).json
    assert api.post(f"/api/holes/{h['id']}/status", {"status": "in_progress"}).status_code == 200
    return h


@need_fx
def test_at_poc_05_invalid_import_log_matches_fixture(api, app):
    proj, act, lith, _ = north(api)
    _hole(api, proj, act, "DH-004")
    j = upload(api, proj["id"], act["id"], [("import_invalid_lithology.csv", _fx("import_invalid_lithology.csv"))],
               mapping=json.dumps({"import_invalid_lithology.csv": {"target": lith["id"]}}))
    assert j.status_code == 202, j.json
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    assert job["status"] == "failed"
    log = api.get(f"/api/files/{job['logFileId']}").data.decode("utf-8-sig").replace("\r\n", "\n").strip().split("\n")
    exp = _fx("expected_import_log.csv", "r").replace("\r\n", "\n").strip().split("\n")
    assert [log[0]] + [ln for ln in log[1:] if ",block," in ln] == exp
    hid = next(h["id"] for h in api.get(f"/api/projects/{proj['id']}/holes").json["items"] if h["holeNumber"] == "DH-004")
    assert api.get(f"/api/holes/{hid}/tables/{lith['id']}").json["rows"] == []   # 0 rows committed


def _export(api, app, proj, hole, tpl):
    j = api.post(f"/api/projects/{proj['id']}/exports", {"holeIds": [hole["id"]], "templateId": tpl["id"]})
    assert j.status_code == 202, j.json
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    assert job["status"] == "succeeded", job
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{job['outputFileId']}").data))
    return z, z.namelist()


@need_fx
def test_at_poc_06_template_export_byte_identical_to_golden(api, app):
    proj, act, lith, rc = north(api)
    h1 = _hole(api, proj, act, "DH-001")
    h3 = _hole(api, proj, act, "DH-003")
    base = f"/api/holes/{h1['id']}/tables/{lith['id']}/rows/batch"
    assert api.post(base, {"upserts": [{"from": "0", "to": "10", "values": {rc["RockType"]: "BAS"}},
                                       {"from": "10", "to": "20", "values": {rc["RockType"]: "GRN"}}]}).status_code == 200
    api.post(f"/api/holes/{h3['id']}/tables/{lith['id']}/rows/batch",
             {"upserts": [{"from": "0", "to": "4", "values": {rc["RockType"]: "GRN", rc["Comment"]: 'Gneiss, "banded" – São Tomé'}}]})
    labels = {"hole": "Hole", "from": "From_m", "to": "To_m"}
    tpl = api.post("/api/export-templates", {"projectId": proj["id"], "name": "POC Litho", "quoting": "all", "encoding": "utf-8",
                                            "dateFormat": "iso", "files": [{"name": "litho", "source": lith["id"],
                                                                            "columns": [rc["RockType"]], "labels": labels}]})
    assert tpl.status_code == 201, tpl.json
    z, names = _export(api, app, proj, h1, tpl.json)
    assert names == ["litho.csv"]
    assert z.read("litho.csv") == _fx("golden/export_DH-001.csv")
    tq = api.post("/api/export-templates", {"projectId": proj["id"], "name": "POC Quoting", "quoting": "all", "encoding": "utf-8",
                                           "files": [{"name": "q", "source": lith["id"], "columns": [rc["RockType"], rc["Comment"]],
                                                      "labels": labels}]}).json
    z, _ = _export(api, app, proj, h3, tq)
    assert z.read("q.csv") == _fx("golden/export_DH-003_quoting.csv")


def test_b19_removing_all_columns_keeps_only_key_columns(api, app):
    proj, act, lith, rc = north(api)
    h = _hole(api, proj, act, "DH-001")
    api.post(f"/api/holes/{h['id']}/tables/{lith['id']}/rows/batch", {"upserts": [{"from": "0", "to": "10", "values": {rc["RockType"]: "BAS"}}]})
    tpl = api.post("/api/export-templates", {"projectId": proj["id"], "name": "Keys", "files": [
        {"name": "k", "source": lith["id"], "columns": [], "allColumns": False}]}).json
    z, _ = _export(api, app, proj, h, tpl)
    assert z.read("k.csv").decode().split("\r\n")[0] == '"Hole Number","From","To"'


def test_export_options_validated_and_applied(api, app):
    proj, act, lith, rc = north(api)
    h = _hole(api, proj, act, "DH-001")
    url = f"/api/projects/{proj['id']}/exports"
    assert api.post(url, {"holeIds": [h["id"]], "colour": "red"}).status_code == 422          # unknown option
    assert api.post(url, {"holeIds": [h["id"]], "encoding": "ebcdic"}).status_code == 422
    assert api.post(url, {"holeIds": [h["id"]], "destinations": ["pdf"]}).status_code == 422
    j = api.post(url, {"holeIds": [h["id"]], "destinations": ["csv", "xlsx"], "encoding": "utf-8-bom", "quoting": "nonnumeric",
                       "includeSystemFields": False, "includeMetadata": True, "includeId": True})
    assert j.status_code == 202
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{job['outputFileId']}").data))
    assert any(n.endswith(".xlsx") for n in z.namelist())
    hdr = z.read(next(n for n in z.namelist() if n.endswith("North Drilling Header.csv")))
    assert hdr.startswith(b"\xef\xbb\xbf")
    first = hdr.decode("utf-8-sig").split("\r\n")[0]
    assert first.startswith('"ID","Hole Number","Status","State"') and '"Created By"' in first  # metadata adds Status/State


def dispatched(api):
    from test_sampling import setup_samples  # noqa: PLC0415
    proj, hole, _st, _c = setup_samples(api)
    wf = api.get("/api/sampling/config").json["workflows"][0]
    d = api.post(f"/api/projects/{proj['id']}/dispatches", {"workflowId": wf["id"], "laboratory": "Demo Lab", "holeIds": [hole["id"]]}).json
    vals = {f["id"]: {"Client Contact": "Jo Lab", "Priority": "RUSH"}[f["name"]]
            for f in wf["header"]["fields"] if f["name"] in ("Client Contact", "Priority")}
    api.patch(f"/api/dispatches/{d['id']}/header", {"values": vals})
    assert api.post(f"/api/dispatches/{d['id']}/dispatch").status_code == 200
    return d, "S001", "Au_ppm"


def test_at_qc_02_and_04(api):
    d, sid, analyte = dispatched(api)
    bad = f"Sample ID,{analyte},Mystery_ppm\n{sid},0.5,1\n".encode()
    r = api.post(f"/api/dispatches/{d['id']}/certificates", data={"file": (io.BytesIO(bad), "cert.csv")},
                 content_type="multipart/form-data")
    assert r.status_code == 422 and "Mystery_ppm" in r.json["detail"], r.json
    ok = f"Sample ID,{analyte},Batch\n{sid},0.5,B1\n".encode()
    r = api.post(f"/api/dispatches/{d['id']}/certificates", data={"file": (io.BytesIO(ok), "cert.csv")},
                 content_type="multipart/form-data")
    assert r.status_code == 201, r.json
    rid = r.json["dispatch"]["results"][0]["id"]
    st = f"/api/dispatches/{d['id']}/results/status"
    assert api.post(st, {"resultIds": [rid], "status": "passed"}).status_code == 422       # reason always required
    assert api.post(st, {"resultIds": [rid], "status": "failed", "reason": "Lab error"}).status_code == 200
    hist = api.get(f"/api/dispatches/{d['id']}/results/{rid}/history").json["items"]
    assert hist[-1]["to"] == "failed" and hist[-1]["reason"] == "Lab error" and hist[-1]["by"]
