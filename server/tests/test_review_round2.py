"""Regression tests for the independent parity review (B1–B9, B13, B14)."""
import io

from corebase.jobs import run_pending
from test_assign_filters_social import editor
from test_import_export_templates import upload
from test_m2_features import ready_hole, rows


def _lith(tables):
    return next(t for t in tables if t["name"] == "Lithostructural Log")


def _list_col(t):
    return next(c for c in t["columns"] if c["type"] == "list")


def test_b1_hidden_list_value_keeps_existing_data_valid(api):
    proj, hole, tables = ready_hole(api)
    t = _lith(tables)
    col = _list_col(t)
    lst = api.get(f"/api/config/lists/{col['list_id']}").json
    val = lst["values"][0]["value"]
    api.post(f"/api/holes/{hole['id']}/tables/{t['id']}/rows/batch", {"upserts": [{"from": "0", "to": "5", "values": {col["id"]: val}}]})
    vals = [{**v, "active": v["value"] != val} for v in lst["values"]]
    assert api.put(f"/api/config/lists/{col['list_id']}", {"values": vals}).status_code == 200
    r = rows(api, hole, t["id"])
    assert not any("is not a value in list" in i["message"] for x in r for i in x["issues"]), r
    # a NEW entry of the hidden value is still refused (only offered values for new data)
    opts = api.get(f"/api/holes/{hole['id']}").json["bundle"]["lists"][col["list_id"]]
    assert next(o for o in opts if o["value"] == val)["active"] is False


def test_b3_block_rules_apply_to_every_write_path(api, app):
    proj, hole, tables = ready_hole(api)
    t = _lith(tables)
    rule = api.post("/api/config/validations", {"name": "Max 20 m", "scope": "table", "targetId": t["id"], "severity": "block",
                                                "formula": "{To} - {From} <= 20", "message": "Interval longer than 20 m"}).json
    base = f"/api/holes/{hole['id']}/tables/{t['id']}/rows"
    assert api.post(base + "/batch", {"upserts": [{"from": "0", "to": "30"}]}).status_code == 422
    r = api.post(base + "/generate", {"start": "100", "end": "160", "interval": "60"})
    assert r.status_code == 422 and r.json["code"] == "ROW_REJECTED"
    assert rows(api, hole, t["id"]) == []          # rolled back
    api.post(base + "/batch", {"upserts": [{"from": "0", "to": "10"}, {"from": "10", "to": "20"}]})
    ids = [x["id"] for x in rows(api, hole, t["id"])]
    r = api.post(base + "/merge", {"rowIds": ids, "keepRowId": ids[0]})   # would become 0–20: OK
    assert r.status_code == 200
    api.post(base + "/batch", {"upserts": [{"from": "20", "to": "40"}]})
    ids = [x["id"] for x in rows(api, hole, t["id"])]
    assert api.post(base + "/merge", {"rowIds": ids, "keepRowId": ids[0]}).status_code == 422   # 0–40
    # import goes through the same rules
    hn = api.get(f"/api/holes/{hole['id']}").json["holeNumber"]
    csv = f"HoleID,From,To\n{hn},0,50\n".encode()
    j = upload(api, proj["id"], hole["activityId"] if "activityId" in hole else api.get(f"/api/holes/{hole['id']}").json["activityId"],
               [("lith.csv", csv)], mapping='{"lith.csv": {"target": "%s"}}' % t["id"])
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    assert job["status"] == "failed", job
    log = api.get(f"/api/files/{job['logFileId']}").data.decode("utf-8-sig")
    assert "Interval longer than 20 m" in log
    api.delete(f"/api/config/validations/{rule['id']}")


def test_b3_reject_overlap_policy_on_create_rows(api):
    proj, hole, tables = ready_hole(api)
    t = _lith(tables)
    api.put(f"/api/config/tables/{t['id']}", {"overlap_policy": "reject"})
    base = f"/api/holes/{hole['id']}/tables/{t['id']}/rows"
    api.post(base + "/batch", {"upserts": [{"from": "0", "to": "10"}]})
    # Create Rows skips the overlapping part; the split of an existing row stays valid
    r = api.post(base + "/generate", {"start": "5", "end": "15", "interval": "5"})
    assert r.status_code == 200 and r.json["skipped"] == 1 and r.json["created"] == 1
    api.put(f"/api/config/tables/{t['id']}", {"overlap_policy": "error"})


def test_b4_create_rows_twice_does_not_duplicate(api):
    proj, hole, tables = ready_hole(api)
    t = _lith(tables)
    url = f"/api/holes/{hole['id']}/tables/{t['id']}/rows/generate"
    assert api.post(url, {"start": "0", "end": "10", "interval": "1"}).json["created"] == 10
    r = api.post(url, {"start": "0", "end": "10", "interval": "1"}).json
    assert r["created"] == 0 and r["skipped"] == 10
    assert len(rows(api, hole, t["id"])) == 10


def test_b5_partial_upsert_keeps_other_values(api):
    proj, hole, tables = ready_hole(api)
    t = _lith(tables)
    col = _list_col(t)
    txt = next((c for c in t["columns"] if c["type"] == "text"), None)
    val = api.get(f"/api/config/lists/{col['list_id']}").json["values"][0]["value"]
    base = f"/api/holes/{hole['id']}/tables/{t['id']}/rows/batch"
    api.post(base, {"upserts": [{"from": "0", "to": "5", "values": {col["id"]: val}}]})
    row = rows(api, hole, t["id"])[0]
    patch = {"id": row["id"], "version": row["version"]}
    if txt:
        patch["values"] = {txt["id"]: "hello"}
    assert api.post(base, {"upserts": [patch]}).status_code == 200
    row2 = rows(api, hole, t["id"])[0]
    assert (row2["from"], row2["to"], row2["values"].get(col["id"])) == ("0", "5", val)
    if txt:
        assert row2["values"][txt["id"]] == "hello"
    # stale version still conflicts
    assert api.post(base, {"upserts": [{"id": row["id"], "version": row["version"], "to": "6"}]}).status_code == 409


def test_b7_clone_respects_read_only_groups(app, api):
    proj, hole, tables = ready_hole(api)
    lith = _lith(tables)
    u, c, h = editor(app, api, proj)
    lab = api.post("/api/config/groups", {"name": "Samplers"}).json
    api.put(f"/api/config/tables/{lith['id']}/groups", {"groups": [{"groupId": lab["id"], "access": "ro"}]})
    api.put(f"/api/config/groups/{lab['id']}/members", {"userIds": [u["id"]]})
    r = c.post(f"/api/holes/{hole['id']}/clone", json={"tableIds": [lith["id"]]}, headers=h)
    assert r.status_code == 403
    r = c.post(f"/api/holes/{hole['id']}/clone", json={}, headers=h)
    assert r.status_code == 201
    assert api.get(f"/api/holes/{r.json['id']}/tables/{lith['id']}").json["rows"] == []


def test_b9_delete_blocked_when_samples_dispatched(api, app):
    proj, hole, tables = ready_hole(api)
    samples = next(t for t in tables if t["special_type"] == "samples")
    sid = next(c["id"] for c in samples["columns"] if c["name"] == "Sample Number")
    api.post(f"/api/holes/{hole['id']}/tables/{samples['id']}/rows/batch", {"upserts": [{"from": "0", "to": "1", "values": {sid: "Z-1"}}]})
    wf = api.get("/api/sampling/config").json["workflows"][0]
    d = api.post(f"/api/projects/{proj['id']}/dispatches", {"workflowId": wf["id"], "laboratory": "Lab", "holeIds": [hole["id"]]}).json
    assert d["sampleCount"] == 1
    hn = api.get(f"/api/holes/{hole['id']}").json["holeNumber"]
    r = api.delete(f"/api/holes/{hole['id']}?confirm={hn}")
    assert r.status_code == 409 and r.json["code"] == "HAS_DISPATCHED_SAMPLES"


def test_b8_import_duplicate_sample_numbers_fail(api, app):
    proj, hole, tables = ready_hole(api)
    samples = next(t for t in tables if t["special_type"] == "samples")
    sid = next(c["id"] for c in samples["columns"] if c["name"] == "Sample Number")
    api.post(f"/api/holes/{hole['id']}/tables/{samples['id']}/rows/batch", {"upserts": [{"from": "0", "to": "1", "values": {sid: "DUP-1"}}]})
    aid = api.get(f"/api/holes/{hole['id']}").json["activityId"]
    csv = b"HoleID,From,To,Sample Number\nNEW-1,0,1,DUP-1\n"
    j = upload(api, proj["id"], aid, [("s.csv", csv)], mapping='{"s.csv": {"target": "%s"}}' % samples["id"])
    run_pending(app)
    job = api.get(f"/api/jobs/{j.json['id']}").json
    assert job["status"] == "failed"
    assert "DUPLICATE_SAMPLE" in api.get(f"/api/files/{job['logFileId']}").data.decode("utf-8-sig")


def test_b2_b14_manual_numbers_and_case_insensitive(api):
    proj, hole, tables = ready_hole(api)
    aid = api.get(f"/api/holes/{hole['id']}").json["activityId"]
    hn = api.get(f"/api/holes/{hole['id']}").json["holeNumber"]
    r = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid, "holeNumber": hn.lower()})
    assert r.status_code == 409
    other = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
    assert api.post(f"/api/holes/{other['id']}/rename", {"holeNumber": hn.lower()}).status_code == 409
    act = api.get(f"/api/config/activities/{aid}").json
    api.put(f"/api/config/activities/{aid}", {**act, "auto_increment": False})
    assert api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).status_code == 422
    r = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid, "holeNumber": "DDH-7"})
    assert r.status_code == 201 and r.json["holeNumber"] == "DDH-7"


def test_b13_numeric_precision_rounds_half_up():
    from corebase.domain.validation import coerce_value
    assert coerce_value({"type": "numeric", "precision": 0}, "12.5") == "13"
    assert coerce_value({"type": "numeric", "precision": 2}, "1.005") == "1.01"
    assert coerce_value({"type": "numeric"}, "12.5") == "12.5"
