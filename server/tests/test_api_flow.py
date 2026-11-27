import io
import zipfile

from corebase.jobs import run_pending


def demo(api):
    p = api.get("/api/projects").json["items"][0]
    proj = api.get(f"/api/projects/{p['id']}").json
    return proj, proj["activities"][0]["id"]


def fill_header(api, hole):
    h = api.get(f"/api/holes/{hole['id']}").json
    fields = h["bundle"]["header"]["fields"]
    lists = h["bundle"]["lists"]
    vals = {}
    for f in fields:
        if not f.get("required"):
            continue
        vals[f["id"]] = {"text": "North", "numeric": "45", "date": "2026-01-05",
                         "list": (lists.get(f.get("list_id")) or [{"value": ""}])[0]["value"]}.get(f["type"], "x")
    r = api.patch(f"/api/holes/{hole['id']}/header", {"values": vals})
    assert r.status_code == 200, r.json
    assert r.json["headerIssues"] == []
    return h


def test_login_rejects_bad_password(app):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"email": "admin@test.local", "password": "nope"}).status_code == 401
    assert c.get("/api/projects").status_code == 401


def test_hole_lifecycle_and_rows(api):
    proj, aid = demo(api)
    r = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid})
    assert r.status_code == 201, r.json
    hole = r.json
    assert hole["holeNumber"] == "MX-000" and hole["status"] == "new"
    assert api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json["holeNumber"] == "MX-001"

    # In Progress is gated by required header fields
    r = api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"})
    assert r.status_code == 422 and r.json["code"] == "HEADER_INCOMPLETE"
    h = fill_header(api, hole)
    tid = h["bundle"]["tables"][0]["id"]
    # tables not editable while New
    assert api.post(f"/api/holes/{hole['id']}/tables/{tid}/rows/batch", {"upserts": []}).status_code == 409
    assert api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"}).status_code == 200

    # rows with errors are saved and flagged
    r = api.post(f"/api/holes/{hole['id']}/tables/{tid}/rows/batch",
                 {"upserts": [{"id": "tmp1", "from": "0", "to": "10"}, {"id": "tmp2", "from": "5", "to": "15"}]})
    assert r.status_code == 200, r.json
    assert len(r.json["rows"]) == 2
    all_msgs = [i["message"] for row in r.json["rows"] for i in row["issues"]]
    assert "Overlap 5 - 10 is not allowed." in all_msgs
    assert set(r.json["idMap"]) == {"tmp1", "tmp2"}

    # Create Rows
    r = api.post(f"/api/holes/{hole['id']}/tables/{tid}/rows/generate", {"start": "15", "end": "20", "interval": "2"})
    assert r.status_code == 200 and r.json["summary"]["rowCount"] == 5

    # Locked = read only, cannot delete
    assert api.post("/api/holes/state", {"holeIds": [hole["id"]], "state": "locked"}).status_code == 200
    assert api.patch(f"/api/holes/{hole['id']}/header", {"values": {}}).status_code == 423
    assert api.delete(f"/api/holes/{hole['id']}?confirm=MX-000").status_code == 423
    api.post("/api/holes/state", {"holeIds": [hole["id"]], "state": "active"})
    assert api.delete(f"/api/holes/{hole['id']}?confirm=wrong").status_code == 422
    assert api.delete(f"/api/holes/{hole['id']}?confirm=MX-000").status_code == 200

    ev = [e["description"] for e in api.get(f"/api/events?projectId={proj['id']}").json["items"]]
    assert "Created drill hole MX-000" in ev and "Deleted drill hole MX-000" in ev


def test_reject_policy_blocks_overlap(api):
    proj, aid = demo(api)
    hole = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
    h = fill_header(api, hole)
    api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"})
    t = h["bundle"]["tables"][0]
    full = api.get(f"/api/config/tables/{t['id']}").json
    assert api.put(f"/api/config/tables/{t['id']}", {"overlap_policy": "reject"}).status_code == 200
    url = f"/api/holes/{hole['id']}/tables/{t['id']}/rows/batch"
    assert api.post(url, {"upserts": [{"from": "0", "to": "10"}]}).status_code == 200
    r = api.post(url, {"upserts": [{"from": "5", "to": "12"}]})
    assert r.status_code == 422 and r.json["code"] == "ROW_REJECTED"
    assert len(api.get(f"/api/holes/{hole['id']}/tables/{t['id']}").json["rows"]) == 1
    assert full["usedIn"]


def test_import_all_or_nothing_and_export(app, api):
    proj, aid = demo(api)
    bad = b"HoleID,From_m,To_m\r\nDH-004,0,10\r\nDH-004,10,abc\r\nDH-004,20,15\r\n"
    r = api.post(f"/api/projects/{proj['id']}/imports", headers={"Idempotency-Key": "k1"},
                 data={"activityId": aid, "files": (io.BytesIO(bad), "lith.csv")},
                 content_type="multipart/form-data")
    assert r.status_code == 202, r.json
    assert run_pending(app)
    job = api.get(f"/api/jobs/{r.json['id']}").json
    assert job["status"] == "failed" and job["logFileId"]
    log = api.get(f"/api/files/{job['logFileId']}").data.decode("utf-8-sig")
    assert "BR-INT-01,block,To must be greater than From" in log and "TYPE_NUMERIC,block,Value must be a number" in log
    assert api.get(f"/api/projects/{proj['id']}/holes").json["total"] == 0

    good = b"HoleID,From_m,To_m\r\nDH-002,0,5.5\r\nDH-002,5.5,12\r\n"
    r = api.post(f"/api/projects/{proj['id']}/imports", headers={"Idempotency-Key": "k2"},
                 data={"activityId": aid, "files": (io.BytesIO(good), "lith.csv")},
                 content_type="multipart/form-data")
    again = api.post(f"/api/projects/{proj['id']}/imports", headers={"Idempotency-Key": "k2"},
                     data={"activityId": aid, "files": (io.BytesIO(good), "lith.csv")},
                     content_type="multipart/form-data")
    assert again.json["id"] == r.json["id"]
    run_pending(app)
    assert api.get(f"/api/jobs/{r.json['id']}").json["status"] == "succeeded"
    holes = api.get(f"/api/projects/{proj['id']}/holes").json["items"]
    assert [h["holeNumber"] for h in holes] == ["DH-002"]

    r = api.post(f"/api/projects/{proj['id']}/exports", {"holeIds": [holes[0]["id"]], "quoting": "all"})
    assert r.status_code == 202
    assert " Drill hole export" in r.json["name"]
    run_pending(app)
    job = api.get(f"/api/jobs/{r.json['id']}").json
    assert job["status"] == "succeeded" and job["expiresOn"]
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{job['outputFileId']}").data))
    lith = next(n for n in z.namelist() if "Lithostructural" in n)
    body = z.read(lith).decode("utf-8-sig")
    assert '"DH-002","0","5.5"' in body and "\r\n" in body


def test_reader_cannot_edit(app, api):
    proj, aid = demo(api)
    r = api.post("/api/users", {"email": "r@test.local", "name": "Reader", "password": "Reader123!"})
    assert r.status_code == 201, r.json
    uid = r.json["id"]
    assert api.put(f"/api/projects/{proj['id']}/members", {"members": [{"userId": uid, "role": "reader"}]}).status_code == 200
    c = app.test_client()
    tok = c.post("/api/auth/login", json={"email": "r@test.local", "password": "Reader123!"}).json["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert c.get("/api/projects", headers=h).json["total"] == 1
    r = c.post(f"/api/projects/{proj['id']}/holes", json={"activityId": aid}, headers=h)
    assert r.status_code == 403 and r.json["code"] == "READ_ONLY"
    assert c.get("/api/config/lists", headers=h).status_code == 403


def test_config_crud(api):
    r = api.post("/api/config/lists", {"name": "Colours"})
    assert r.status_code == 201
    lid = r.json["id"]
    r = api.put(f"/api/config/lists/{lid}", {"values": [{"value": "Red"}, {"value": "Red"}]})
    assert r.status_code == 422
    assert len(api.put(f"/api/config/lists/{lid}", {"values": [{"value": "Red"}, {"value": "Blue"}]}).json["values"]) == 2
    t = api.post("/api/config/tables", {"name": "Structure", "columns": [{"name": "Angle", "type": "numeric", "max": 90}]})
    assert t.status_code == 201 and t.json["columns"][0]["name"] == "Angle"
    assert api.post("/api/config/tables", {"name": "structure"}).status_code == 409
    assert api.delete(f"/api/config/lists/{lid}").status_code == 200


def test_spa_and_health(app):
    c = app.test_client()
    assert c.get("/healthz").json["status"] == "ok"
