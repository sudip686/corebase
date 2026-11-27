"""Round-2 audit fixes: C2, C3, C7, C8, C9, C10, C12, C16, C17, C19, C21, C29, OBS-024 merged/results columns."""
import io
import zipfile

from openpyxl import load_workbook

from corebase.jobs import run_pending
from test_fixtures_poc import _hole, north
from test_import_export_templates import upload
from test_m2_features import ready_hole


def _zip(api, app, url, body):
    j = api.post(url, body)
    assert j.status_code == 202, j.json
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    assert job["status"] == "succeeded", job
    r = api.get(f"/api/files/{job['outputFileId']}")
    return job, r, zipfile.ZipFile(io.BytesIO(r.data))


def test_c2_unicode_download_names(api, app):
    proj, act, lith, rc = north(api)
    api.put(f"/api/projects/{proj['id']}", {"name": "矿区 – Nord"})
    h = _hole(api, proj, act, "DH-1")
    _job, r, _z = _zip(api, app, f"/api/projects/{proj['id']}/exports", {"holeIds": [h["id"]]})
    cd = r.headers["Content-Disposition"]
    assert r.status_code == 200 and "filename*=UTF-8''" in cd and cd.encode("latin-1")


def test_c3_preview_lists_existing_holes(api):
    proj, act, lith, rc = north(api)
    _hole(api, proj, act, "DH-004")
    data = {"activityId": act["id"], "files": (io.BytesIO(b"HoleID,From_m,To_m,RockType\nDH-004,0,5,BAS\nDH-099,0,5,BAS\n"), "l.csv")}
    r = api.post(f"/api/projects/{proj['id']}/imports/preview", data=data, content_type="multipart/form-data")
    assert r.status_code == 200, r.json
    assert r.json["existingHoles"] == ["DH-004"]


def test_c7_c8_c12_clone_names_and_template_validation(api):
    proj, act, lith, rc = north(api)   # manual numbering
    h = _hole(api, proj, act, "MAN-1")
    a = api.post(f"/api/holes/{h['id']}/clone", {}).json
    b = api.post(f"/api/holes/{h['id']}/clone", {})
    assert a["holeNumber"] == "MAN-1-copy" and b.status_code == 201 and b.json["holeNumber"] == "MAN-1-copy-2"
    base = {"projectId": proj["id"], "name": "T", "files": [{"name": "x", "source": lith["id"]}]}
    assert api.post("/api/export-templates", {**base, "grid": "nope"}).status_code == 422
    assert api.post("/api/export-templates", {**base, "includeMetadata": "no"}).status_code == 422
    assert api.post("/api/export-templates", {**base, "quoting": "none"}).status_code == 422


def test_c9_c10_xlsx_numbers_and_lossy_encoding(api, app):
    proj, act, lith, rc = north(api)
    h = _hole(api, proj, act, "DH-1")
    api.post(f"/api/holes/{h['id']}/tables/{lith['id']}/rows/batch",
             {"upserts": [{"from": "0", "to": "10", "values": {rc["RockType"]: "BAS", rc["Comment"]: "=HYPERLINK(1) 地质"}}]})
    job, _r, z = _zip(api, app, f"/api/projects/{proj['id']}/exports",
                      {"holeIds": [h["id"]], "destinations": ["csv", "xlsx"], "encoding": "windows-1252"})
    assert "replaced" in job["summary"]
    wb = load_workbook(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith(".xlsx")))))
    ws = wb[next(n for n in wb.sheetnames if "Lithology" in n)]
    assert ws.cell(2, 2).value == 0 and ws.cell(2, 3).value == 10
    assert ws.cell(2, 5).data_type == "s" and ws.cell(2, 5).value.startswith("=HYPERLINK")


def test_c16_c21_c29_errors(api):
    r = api.put("/api/auth/login", {})
    assert r.status_code == 405 and r.headers["Content-Type"].startswith("application/problem+json")
    assert api.get("/api/events?from=garbage").status_code == 422
    assert api.get("/api/projects?size=500").status_code == 422
    assert api.get("/api/events?from=2000-01-01&tz=-330").status_code == 200


def test_c17_hidden_values_not_newly_entered(api):
    proj, act, lith, rc = north(api)
    h = _hole(api, proj, act, "DH-1")
    lst = next(x for x in api.get("/api/config/lists").json["items"] if x["name"] == "Rock Type")
    vals = api.get(f"/api/config/lists/{lst['id']}").json["values"]
    url = f"/api/holes/{h['id']}/tables/{lith['id']}/rows/batch"
    row = api.post(url, {"upserts": [{"from": "0", "to": "10", "values": {rc["RockType"]: "GRN"}}]}).json
    api.put(f"/api/config/lists/{lst['id']}", {"values": [{**v, "active": v["value"] != "GRN"} for v in vals]})
    assert api.post(url, {"upserts": [{"from": "10", "to": "20", "values": {rc["RockType"]: "GRN"}}]}).status_code == 422
    rid = (row.get("rows") or row.get("items") or [{}])[0].get("id")
    if rid:   # stored hidden value stays valid when other cells change
        assert api.post(url, {"upserts": [{"id": rid, "values": {rc["Comment"]: "ok"}}]}).status_code == 200


def test_c19_depth_table_not_checked_against_target(api):
    proj, hole, tables = ready_hole(api)
    lith = next(t for t in tables if t["special_type"] == "lithology")
    api.put(f"/api/config/tables/{lith['id']}", {"determines_depth": True})
    aid = api.get(f"/api/holes/{hole['id']}").json["activityId"]
    api.put(f"/api/config/activities/{aid}", {"target_depth": "5"})
    b = f"/api/holes/{hole['id']}/tables/{lith['id']}"
    api.post(f"{b}/rows/batch", {"upserts": [{"from": "0", "to": "50"}]})
    assert not any(i["ruleId"] == "BR-INT-02" for r in api.get(b).json["rows"] for i in r["issues"])


def test_obs_024_merged_and_result_columns(api, app):
    proj, hole, tables = ready_hole(api)
    lith = next(t for t in tables if t["special_type"] == "lithology")
    samp = next(t for t in tables if t["special_type"] == "samples")
    lc = lith["columns"][0]
    b = f"/api/holes/{hole['id']}/tables"
    api.post(f"{b}/{lith['id']}/rows/batch", {"upserts": [{"from": "0", "to": "10", "values": {}}]})
    api.post(f"{b}/{samp['id']}/rows/batch", {"upserts": [{"from": "2", "to": "4"}]})
    tpl = api.post("/api/export-templates", {"projectId": proj["id"], "name": "M", "files": [
        {"name": "s", "source": samp["id"], "columns": [f"{lith['id']}.{lc['id']}", "<sample_result_columns>"], "allColumns": False}]})
    assert tpl.status_code == 201, tpl.json
    assert tpl.json["files"][0]["columns"] == [f"{lith['id']}.{lc['id']}", "<sample_result_columns>"]
    _j, _r, z = _zip(api, app, f"/api/projects/{proj['id']}/exports", {"holeIds": [hole["id"]], "templateId": tpl.json["id"]})
    head = z.read("s.csv").decode().split("\r\n")[0]
    assert f'"{lith["name"]}.{lc["name"]}"' in head
