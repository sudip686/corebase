from test_assign_filters_social import editor
from test_m2_features import ready_hole


def test_activity_groups_control_tables(app, api):
    proj, hole, tables = ready_hole(api)
    lith, samples = tables[0], tables[1]
    u, c, h = editor(app, api, proj)
    geo = api.post("/api/config/groups", {"name": "Geologists"}).json
    lab = api.post("/api/config/groups", {"name": "Samplers"}).json
    assert api.put(f"/api/config/tables/{lith['id']}/groups", {"groups": [{"groupId": geo["id"], "access": "rw"}, {"groupId": lab["id"], "access": "rw"}]}).status_code == 422
    api.put(f"/api/config/tables/{lith['id']}/groups", {"groups": [{"groupId": geo["id"], "access": "rw"}, {"groupId": lab["id"], "access": "ro"}]})
    api.put(f"/api/config/tables/{samples['id']}/groups", {"groups": [{"groupId": geo["id"], "access": "rw"}]})
    # editor in no group: both grouped tables hidden, survey (no groups) still visible
    vis = [t["name"] for t in c.get(f"/api/holes/{hole['id']}", headers=h).json["bundle"]["tables"]]
    assert vis == ["Downhole Survey"]
    assert c.get(f"/api/holes/{hole['id']}/tables/{lith['id']}", headers=h).status_code == 404
    # in Samplers: lithology read-only
    api.put(f"/api/config/groups/{lab['id']}/members", {"userIds": [u["id"]]})
    b = c.get(f"/api/holes/{hole['id']}", headers=h).json["bundle"]["tables"]
    assert {t["name"]: t["access"] for t in b} == {"Lithostructural Log": "ro", "Downhole Survey": "rw"}
    r = c.post(f"/api/holes/{hole['id']}/tables/{lith['id']}/rows/batch", json={"upserts": [{"from": "0", "to": "1"}]}, headers=h)
    assert r.status_code == 403 and r.json["code"] == "READ_ONLY"
    assert api.delete(f"/api/config/groups/{lab['id']}").status_code == 409
    g = api.get("/api/config/groups").json["items"]
    assert {x["name"]: len(x["tables"]) for x in g} == {"Geologists": 2, "Samplers": 1}


def test_personal_api_tokens(app, api):
    r = api.post("/api/me/tokens", {"name": "GIS sync"})
    tok = r.json["token"]
    assert tok.startswith("cbt_")
    c = app.test_client()
    assert c.get("/api/projects", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    items = api.get("/api/me/tokens").json["items"]
    assert items[0]["name"] == "GIS sync" and items[0]["lastUsedOn"]
    api.delete(f"/api/me/tokens/{items[0]['id']}")
    assert c.get("/api/projects", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
