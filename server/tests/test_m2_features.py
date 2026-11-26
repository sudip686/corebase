from test_api_flow import demo, fill_header


def ready_hole(api):
    proj, aid = demo(api)
    hole = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
    h = fill_header(api, hole)
    assert api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"}).status_code == 200
    tables = h["bundle"]["tables"]
    return proj, hole, tables


def rows(api, hole, tid):
    return api.get(f"/api/holes/{hole['id']}/tables/{tid}").json["rows"]


def put_rows(api, hole, tid, pairs):
    return api.post(f"/api/holes/{hole['id']}/tables/{tid}/rows/batch",
                    {"upserts": [{"from": f, "to": t} for f, t in pairs]}).json


def test_event_wording_matches_reference(api):
    proj, hole, _ = ready_hole(api)
    api.post("/api/holes/state", {"holeIds": [hole["id"]], "state": "locked"})
    ev = [e["description"] for e in api.get(f"/api/events?projectId={proj['id']}").json["items"]]
    assert f"Created drill hole {hole['holeNumber']}" in ev
    assert f"Changed drill hole {hole['holeNumber']} status to in progress" in ev
    assert f"Changed drill hole {hole['holeNumber']} state from active to locked" in ev


def test_merge_split_insert_copy(api):
    _, hole, tables = ready_hole(api)
    lith, samples = tables[0]["id"], tables[1]["id"]
    st = put_rows(api, hole, lith, [("0", "2"), ("2", "5"), ("5", "9")])
    ids = [r["id"] for r in st["rows"]]
    url = f"/api/holes/{hole['id']}/tables/{lith}/rows"
    # merge first two keeping the second's data
    assert api.post(url + "/merge", {"rowIds": ids[:1], "keepRowId": ids[0]}).status_code == 422
    st = api.post(url + "/merge", {"rowIds": ids[:2], "keepRowId": ids[1]}).json
    assert [(r["from"], r["to"]) for r in st["rows"]] == [("0", "5"), ("5", "9")]
    assert st["rows"][0]["id"] == ids[1]
    # split
    assert api.post(url + "/split", {"rowId": ids[1], "depth": "5"}).status_code == 422
    st = api.post(url + "/split", {"rowId": ids[1], "depth": "1.5"}).json
    assert [(r["from"], r["to"]) for r in st["rows"]] == [("0", "1.5"), ("1.5", "5"), ("5", "9")]
    # insert below last → From prefilled with its To, To empty (flagged)
    last = st["rows"][-1]["id"]
    st = api.post(url + "/insert", {"rowId": last, "position": "below"}).json
    new = st["rows"][-1]
    assert new["from"] == "9" and new["to"] in (None, "")
    assert "To is required." in [i["message"] for i in new["issues"]]
    # copy boundaries into Sample Details
    st = api.post(f"/api/holes/{hole['id']}/tables/{samples}/rows/copy", {"sourceTableId": lith}).json
    assert st["copied"] == 3
    assert [(r["from"], r["to"]) for r in st["rows"]] == [("0", "1.5"), ("1.5", "5"), ("5", "9")]
    assert api.post(f"/api/holes/{hole['id']}/tables/{samples}/rows/copy", {"sourceTableId": lith}).json["copied"] == 0


def test_clone(api):
    proj, hole, tables = ready_hole(api)
    lith = tables[0]["id"]
    put_rows(api, hole, lith, [("0", "3")])
    put_rows(api, hole, tables[1]["id"], [("0", "1")])
    r = api.post(f"/api/holes/{hole['id']}/clone", {"tableIds": [lith], "cloneFiles": True})
    assert r.status_code == 201, r.json
    c = r.json
    assert c["holeNumber"] != hole["holeNumber"] and c["status"] == "new"
    full = api.get(f"/api/holes/{c['id']}").json
    assert full["headerValues"] == api.get(f"/api/holes/{hole['id']}").json["headerValues"]
    assert len(rows(api, c, lith)) == 1
    assert rows(api, c, tables[1]["id"]) == []
    ev = [e["description"] for e in api.get(f"/api/events?projectId={proj['id']}").json["items"]]
    assert f"Cloned drill hole {hole['holeNumber']} to {c['holeNumber']}" in ev


def test_posts_and_replies(app, api):
    proj, hole, _ = ready_hole(api)
    assert api.post("/api/posts", {"body": "  "}).status_code == 422
    p = api.post("/api/posts", {"body": "Core box 3 missing", "holeId": hole["id"]}).json
    assert p["link"]["type"] == "hole" and p["link"]["label"].endswith(hole["holeNumber"])
    api.post("/api/posts", {"body": "Found it", "parentId": p["id"]})
    api.post("/api/posts", {"body": "Admins only", "visibility": "admins"})
    items = api.get("/api/posts").json["items"]
    assert [x["body"] for x in items][:2] == ["Admins only", "Core box 3 missing"]
    assert items[1]["replies"][0]["body"] == "Found it"
    # an outsider sees neither the project post nor the admin-only post
    api.post("/api/users", {"email": "o@test.local", "name": "Out Sider", "password": "Outsider1!"})
    c = app.test_client()
    tok = c.post("/api/auth/login", json={"email": "o@test.local", "password": "Outsider1!"}).json["token"]
    assert c.get("/api/posts", headers={"Authorization": f"Bearer {tok}"}).json["items"] == []
    assert c.delete(f"/api/posts/{p['id']}", headers={"Authorization": f"Bearer {tok}"}).status_code == 404
    assert api.delete(f"/api/posts/{p['id']}").status_code == 200
    assert len(api.get("/api/posts").json["items"]) == 1
