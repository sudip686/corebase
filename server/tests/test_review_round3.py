"""B10 sort, B15 search, B18 feedback, B23 notifications, B24 download tokens."""
from test_m2_features import ready_hole


def test_b10_register_sorts_whole_result_before_paging(api):
    proj, hole, _ = ready_hole(api)
    aid = api.get(f"/api/holes/{hole['id']}").json["activityId"]
    for n in ("ZZ-9", "AA-1", "MM-5"):
        h = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
        api.post(f"/api/holes/{h['id']}/rename", {"holeNumber": n})
    first = api.get(f"/api/projects/{proj['id']}/holes?size=10&page=1&sort=holeNumber&dir=desc").json["items"][0]
    assert first["holeNumber"] == "ZZ-9"
    assert api.get(f"/api/projects/{proj['id']}/holes?sort=nope").status_code == 422


def test_b15_events_and_jobs_search_server_side(api):
    proj, hole, _ = ready_hole(api)
    hn = api.get(f"/api/holes/{hole['id']}").json["holeNumber"]
    r = api.get(f"/api/events?q={hn}&size=10").json
    assert r["total"] >= 1 and all(hn in (e["description"] + (e.get("targetPath") or "")) for e in r["items"])
    assert api.get("/api/events?q=zzzz-no-such").json["total"] == 0
    assert api.get("/api/jobs?q=zzzz-no-such").json["total"] == 0


def test_b18_feedback_is_stored_for_admins(api):
    assert api.post("/api/feedback", {"text": ""}).status_code == 422
    assert api.post("/api/feedback", {"text": "Grid is great", "page": "#/home"}).status_code == 201
    assert api.get("/api/feedback").json["items"][0]["text"] == "Grid is great"


def test_b24_download_token_is_path_bound(api, app):
    proj, hole, _ = ready_hole(api)
    assert api.post("/api/download-token", {"path": f"/api/projects/{proj['id']}"}).status_code == 422   # not a download route
    tok = api.post("/api/download-token", {"path": "/api/files/nope"}).json["token"]
    c = app.test_client()
    # C1: a download token is never a session token
    assert c.post(f"/api/holes/{hole['id']}/rename", json={"holeNumber": "HACK"}, headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    lst = api.get("/api/config/lists").json["items"][0]
    t2 = api.post("/api/download-token", {"path": f"/api/config/lists/{lst['id']}/export"}).json["token"]
    assert c.get(f"/api/config/lists/{lst['id']}/export?dl={t2}").status_code == 200
    assert c.get(f"/api/config/lists/{lst['id']}/export?dl={tok}").status_code == 401     # other path
    sess = api.token if hasattr(api, "token") else None
    if sess:
        assert c.get(f"/api/config/lists/{lst['id']}/export?access_token={sess}").status_code == 401


def test_br_int_02_07_hole_08(api):
    proj, hole, tables = ready_hole(api)
    lith = next(t for t in tables if t["special_type"] == "lithology")
    other = next(t for t in tables if t["special_type"] == "samples")
    api.put(f"/api/config/tables/{lith['id']}", {"determines_depth": True})
    api.put(f"/api/config/tables/{other['id']}", {"link_lithology": True})
    b = f"/api/holes/{hole['id']}/tables"
    api.post(f"{b}/{lith['id']}/rows/batch", {"upserts": [{"from": "0", "to": "10"}, {"from": "10", "to": "20"}]})
    assert api.get(f"/api/holes/{hole['id']}").json["actualDepth"] == "20"
    api.post(f"{b}/{other['id']}/rows/batch", {"upserts": [{"from": "0", "to": "10"}, {"from": "10", "to": "25"}]})
    codes = [(r["from"], i["ruleId"]) for r in api.get(f"{b}/{other['id']}").json["rows"] for i in r["issues"]]  # noqa
    assert ("10", "BR-INT-02") in codes and ("10", "BR-INT-07") in codes   # 25 > 20 and 25 is no lithology boundary
    assert not any(f == "0" and rid in ("BR-INT-02", "BR-INT-07") for f, rid in codes)
