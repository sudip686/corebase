"""New features: user subscriptions (OBS-035, BR-ACC-03), project thumbnail/boundaries, per-activity users,
activity sampling setup, post visibility to specific users."""


def test_user_subscription_and_expiry(api, app):
    u = api.post("/api/users", {"name": "Ann Logger", "email": "ann@x.io", "password": "Passw0rd!", "period": "monthly",
                                "expires": "2099-01-01"}).json
    assert u["subscription"] == "Shift" and u["periodLabel"] == "Monthly" and u["expires"] == "2099-01-01" and not u["expired"]
    c = app.test_client()
    tok = c.post("/api/auth/login", json={"email": "ann@x.io", "password": "Passw0rd!"}).json["token"]
    assert api.patch(f"/api/users/{u['id']}", {"expires": "2001-01-01"}).json["expired"] is True
    r = c.post("/api/auth/login", json={"email": "ann@x.io", "password": "Passw0rd!"})
    assert r.status_code == 403 and r.json["code"] == "SUBSCRIPTION_EXPIRED"
    assert c.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401   # existing session ends
    me = api.get("/api/me").json
    assert api.patch(f"/api/users/{me['id']}", {"expires": "2001-01-01"}).status_code == 422
    assert api.patch(f"/api/users/{u['id']}", {"active": False}).json["subscription"] == "Inactive"
    assert api.patch(f"/api/users/{u['id']}", {"expires": "nope"}).status_code == 422


def _png(w=1200, h=400):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(b, "PNG")
    return b.getvalue()


def test_project_thumbnail_and_boundaries(api):
    import io
    from PIL import Image
    p = api.post("/api/projects", {"name": "Thumbs"}).json
    r = api.post(f"/api/projects/{p['id']}/thumbnail", data={"file": (io.BytesIO(_png()), "a.png")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["hasThumbnail"]
    img = Image.open(io.BytesIO(api.get(f"/api/projects/{p['id']}/thumbnail").data))
    assert img.size == (640, 360) and img.format == "JPEG"
    bad = api.post(f"/api/projects/{p['id']}/thumbnail", data={"file": (io.BytesIO(b"not an image"), "a.png")}, content_type="multipart/form-data")
    assert bad.status_code == 422
    assert api.delete(f"/api/projects/{p['id']}/thumbnail").json["hasThumbnail"] is False
    sq = [[-1.0, 36.0], [-1.0, 36.1], [-1.1, 36.1], [-1.1, 36.0]]
    assert api.put(f"/api/projects/{p['id']}/boundaries", {"items": [{"name": "Lease", "points": sq[:2]}]}).status_code == 422
    assert api.put(f"/api/projects/{p['id']}/boundaries", {"items": [{"name": "Lease", "points": [[95, 1], [1, 1], [2, 2]]}]}).status_code == 422
    r = api.put(f"/api/projects/{p['id']}/boundaries", {"items": [{"name": "Lease", "points": sq}]})
    assert r.status_code == 200 and api.get(f"/api/projects/{p['id']}/boundaries").json["items"][0]["name"] == "Lease"
    kml = b'''<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>Block A</name>
      <Polygon><outerBoundaryIs><LinearRing><coordinates>36.0,-1.0,0 36.1,-1.0,0 36.1,-1.1,0 36.0,-1.0,0</coordinates></LinearRing></outerBoundaryIs></Polygon>
      </Placemark></Document></kml>'''
    r = api.post(f"/api/projects/{p['id']}/boundaries/kml", data={"file": (io.BytesIO(kml), "b.kml")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["items"][0]["name"] == "Block A" and r.json["items"][0]["points"][0] == [-1.0, 36.0]
    assert len(r.json["items"][0]["points"]) == 3
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><kml>&a;</kml>'
    assert api.post(f"/api/projects/{p['id']}/boundaries/kml", data={"file": (io.BytesIO(evil), "e.kml")}, content_type="multipart/form-data").status_code == 422


def _login(app, email, pw="Passw0rd!"):
    c = app.test_client()
    tok = c.post("/api/auth/login", json={"email": email, "password": pw}).json["token"]

    class C:
        def get(self, url):
            return c.get(url, headers={"Authorization": f"Bearer {tok}"})

        def post(self, url, body=None):
            return c.post(url, json=body or {}, headers={"Authorization": f"Bearer {tok}"})
    return C()


def test_per_activity_user_assignment(api, app):
    proj = api.post("/api/projects", {"name": "Split"}).json
    a0 = api.get("/api/config/activities").json["items"][0]
    a1 = api.post("/api/config/activities", {"name": "Second Activity", "header_id": a0.get("header_id"), "table_ids": []}).json
    acts = [a0, a1]
    for a in acts:
        api.post(f"/api/projects/{proj['id']}/activities", {"activityId": a["id"]})
    h0 = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": acts[0]["id"], "holeNumber": "A-1"}).json
    h1 = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": acts[1]["id"], "holeNumber": "B-1"}).json
    u = api.post("/api/users", {"name": "Act User", "email": "act@x.io", "password": "Passw0rd!"}).json
    r = api.put(f"/api/projects/{proj['id']}/activities/{acts[0]['id']}/users", {"userIds": [], "emails": "act@x.io;"})
    assert r.status_code == 200 and r.json["activities"][[a["id"] for a in r.json["activities"]].index(acts[0]["id"])]["users"][0]["id"] == u["id"]
    c = _login(app, "act@x.io")
    assert [p["id"] for p in c.get("/api/projects?size=100").json["items"]] == [proj["id"]]
    assert [h["holeNumber"] for h in c.get(f"/api/projects/{proj['id']}/holes").json["items"]] == ["A-1"]
    assert c.get(f"/api/holes/{h0['id']}").status_code == 200
    assert c.get(f"/api/holes/{h1['id']}").status_code == 404
    assert c.post(f"/api/projects/{proj['id']}/holes", {"activityId": acts[1]["id"], "holeNumber": "B-2"}).status_code == 404
    assert len(c.get(f"/api/projects/{proj['id']}/schema").json["activities"]) == 1
    assert api.put(f"/api/projects/{proj['id']}/activities/{acts[0]['id']}/users", {"userIds": [], "emails": "nobody@x.io"}).status_code == 422


def test_activity_sampling_setup(api):
    from test_m2_features import ready_hole
    proj, hole, tables = ready_hole(api)
    aid = api.get(f"/api/holes/{hole['id']}").json["activityId"]
    wfs = api.get("/api/sampling/config").json["workflows"]
    samp = next(t for t in tables if t["special_type"] == "samples")
    lith = next(t for t in tables if t["special_type"] == "lithology")
    bad = api.put(f"/api/config/activities/{aid}", {"sampling": {"sampleTypes": ["CRM"], "controlTypes": ["crm"]}})
    assert bad.status_code == 422
    assert api.put(f"/api/config/activities/{aid}", {"sampling": {"primaryFlows": ["nope"]}}).status_code == 422
    r = api.put(f"/api/config/activities/{aid}", {"sampling": {"sampleTypes": ["Original", "original"], "controlTypes": ["CRM", "Field Blank"],
                                                               "primaryFlows": [wfs[0]["id"]], "rankedColumns": [{"tableId": lith["id"], "columnId": lith["columns"][0]["id"]}]}})
    assert r.status_code == 200, r.json
    sm = api.get(f"/api/config/activities/{aid}").json["sampling"]
    assert sm["sampleTypes"] == ["Original"] and sm["controlTypes"] == ["CRM", "Field Blank"] and sm["primaryFlows"] == [wfs[0]["id"]]
    tcol = next((c for c in samp["columns"] if c["name"].lower().replace(" ", "") in ("sampletype", "type")), None)
    if tcol:
        b = f"/api/holes/{hole['id']}/tables/{samp['id']}"
        api.post(f"{b}/rows/batch", {"upserts": [{"from": "0", "to": "1", "values": {tcol["id"]: "Weird"}}]})
        assert any(i["ruleId"] == "BR-SMP-TYPE" for r_ in api.get(b).json["rows"] for i in r_["issues"])
    other = api.post("/api/config/workflows", {"name": "Other flow", "headerId": wfs[0].get("headerId") or None}).json
    if other.get("id"):
        r = api.post(f"/api/projects/{proj['id']}/dispatches", {"workflowId": other["id"], "laboratory": "L", "holeIds": [hole["id"]]})
        assert r.status_code == 422 and r.json["code"] == "WORKFLOW_NOT_IN_ACTIVITY"


def test_posts_visible_to_specific_users(api, app):
    proj = api.post("/api/projects", {"name": "Posts P"}).json
    a = api.post("/api/users", {"name": "Amy", "email": "amy@x.io", "password": "Passw0rd!"}).json
    b = api.post("/api/users", {"name": "Bob", "email": "bob@x.io", "password": "Passw0rd!"}).json
    api.put(f"/api/projects/{proj['id']}/members", {"members": [{"userId": a["id"], "role": "editor"}, {"userId": b["id"], "role": "editor"}]})
    aud = [u["id"] for u in api.get(f"/api/posts/audience?projectId={proj['id']}").json["items"]]
    assert a["id"] in aud and b["id"] in aud
    assert api.post("/api/posts", {"body": "x", "visibility": "users", "viewerIds": []}).status_code == 422
    p = api.post("/api/posts", {"body": "For Amy only", "visibility": "users", "viewerIds": [a["id"]], "projectId": proj["id"]}).json
    assert p["viewers"][0]["name"] == "Amy"
    ca, cb = _login(app, "amy@x.io"), _login(app, "bob@x.io")
    assert any(x["id"] == p["id"] for x in ca.get("/api/posts").json["items"])
    assert not any(x["id"] == p["id"] for x in cb.get("/api/posts").json["items"])
    assert cb.post("/api/posts", {"body": "sneaky reply", "parentId": p["id"]}).status_code == 404
    assert ca.post("/api/posts", {"body": "reply", "parentId": p["id"]}).status_code == 201
    # a user without access to the linked project is dropped from the list
    c = api.post("/api/users", {"name": "Cid", "email": "cid@x.io", "password": "Passw0rd!"}).json
    r = api.post("/api/posts", {"body": "y", "visibility": "users", "viewerIds": [c["id"]], "projectId": proj["id"]})
    assert r.status_code == 422
