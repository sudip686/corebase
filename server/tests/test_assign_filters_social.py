import json

from test_api_flow import demo
from test_m2_features import ready_hole


def editor(app, api, proj, email="ed@test.local"):
    u = api.post("/api/users", {"email": email, "name": "Eddie Editor", "password": "Editor123!"}).json
    members = [{"userId": m["id"], "role": m["role"]} for m in api.get(f"/api/projects/{proj['id']}").json["members"]]
    api.put(f"/api/projects/{proj['id']}/members", {"members": members + [{"userId": u["id"], "role": "editor"}]})
    c = app.test_client()
    tok = c.post("/api/auth/login", json={"email": email, "password": "Editor123!"}).json["token"]
    return u, c, {"Authorization": f"Bearer {tok}"}


def test_assignment_locks_for_others(app, api):
    proj, hole, tables = ready_hole(api)
    u, c, h = editor(app, api, proj)
    admin_id = api.get("/api/me").json["id"]
    assert api.post("/api/holes/assign", {"holeIds": [hole["id"]], "userId": admin_id}).status_code == 200
    row = api.get(f"/api/projects/{proj['id']}/holes").json["items"][0]
    assert row["assignedTo"]["id"] == admin_id
    r = c.patch(f"/api/holes/{hole['id']}/header", json={"values": {}}, headers=h)
    assert r.status_code == 423 and "assigned to" in r.json["detail"]
    r = c.post(f"/api/holes/{hole['id']}/tables/{tables[0]['id']}/rows/batch", json={"upserts": [{"from": "0", "to": "1"}]}, headers=h)
    assert r.status_code == 423
    # reassign to the editor, who can now edit
    api.post("/api/holes/assign", {"holeIds": [hole["id"]], "userId": u["id"]})
    assert c.patch(f"/api/holes/{hole['id']}/header", json={"values": {}}, headers=h).status_code == 200
    assert api.post("/api/holes/assign", {"holeIds": [hole["id"]], "userId": "nobody"}).status_code == 422
    ev = [e["description"] for e in api.get(f"/api/events?holeId={hole['id']}").json["items"]]
    assert f"Assigned drill hole {hole['holeNumber']} to Eddie Editor" in ev
    n = c.get("/api/notifications", headers=h).json
    assert n["unread"] >= 1 and any(i["kind"] == "assigned" for i in n["items"])
    c.post("/api/notifications/seen", headers=h)
    assert c.get("/api/notifications", headers=h).json["unread"] == 0


def test_register_filters(api):
    proj, aid = demo(api)
    a = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
    b = api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json
    full = api.get(f"/api/holes/{a['id']}").json
    pname = next(f for f in full["bundle"]["header"]["fields"] if f["name"] == "Prospect_Name")
    api.patch(f"/api/holes/{a['id']}/header", {"values": {pname["id"]: "Kibo North"}})
    grid = api.get("/api/grids").json["items"][0]
    api.put(f"/api/holes/{b['id']}/coordinates", {"gridId": grid["id"], "x": "36", "y": "-3"})

    def q(*flt):
        return [h["holeNumber"] for h in api.get(f"/api/projects/{proj['id']}/holes?filters={json.dumps(list(flt))}").json["items"]]
    assert q({"field": f"header:{pname['id']}", "value": "kibo"}) == [a["holeNumber"]]
    assert q({"field": f"header:{pname['id']}", "op": "empty"}) == [b["holeNumber"]]
    assert q({"field": "hasCoordinates", "value": True}) == [b["holeNumber"]]
    assert q({"field": "isAssigned", "value": False}) == [a["holeNumber"], b["holeNumber"]]
    assert q({"field": "holeNumber", "value": b["holeNumber"][-3:]}) == [b["holeNumber"]]
    assert q({"field": "status", "value": "in_progress"}) == []


def test_pins_and_post_edit(app, api):
    proj, aid = demo(api)
    p2 = api.post("/api/projects", {"name": "AAA First"}).json
    assert [p["name"] for p in api.get("/api/projects").json["items"]][0] == "AAA First"
    api.post(f"/api/projects/{proj['id']}/pin")
    items = api.get("/api/projects").json["items"]
    assert items[0]["name"] == "Demo Project" and items[0]["pinned"]
    assert api.get("/api/home").json["recentProjects"][0]["id"] == proj["id"]
    api.delete(f"/api/projects/{proj['id']}/pin")
    assert api.get("/api/projects").json["items"][0]["id"] == p2["id"]
    post = api.post("/api/posts", {"body": "first"}).json
    r = api.put(f"/api/posts/{post['id']}", {"body": "first (edited)"})
    assert r.status_code == 200 and r.json["edited"] and r.json["body"] == "first (edited)"
    u, c, h = editor(app, api, proj, "x@test.local")
    assert c.put(f"/api/posts/{post['id']}", json={"body": "hack"}, headers=h).status_code == 403
    mine = c.post("/api/posts", json={"body": "mine"}, headers=h).json
    assert c.delete(f"/api/posts/{mine['id']}", headers=h).status_code == 403
    api.post("/api/posts", {"body": "hey @Eddie Editor look", "projectId": proj["id"]})
    assert any(i["kind"] == "mention" for i in c.get("/api/notifications", headers=h).json["items"])
