import io


def test_clone_config_objects(api):
    first_table = None
    for kind in ("lists", "tables", "headers", "activities"):
        items = api.get(f"/api/config/{kind}").json["items"]
        r = api.post(f"/api/config/{kind}/{items[0]['id']}/clone")
        assert r.status_code == 201, (kind, r.json)
        assert r.json["name"] == f"Copy of {items[0]['name']}"
        again = api.post(f"/api/config/{kind}/{items[0]['id']}/clone").json
        assert again["name"] == f"Copy of {items[0]['name']} (2)"
    t = next(x for x in api.get("/api/config/tables").json["items"] if not x["name"].startswith("Copy of"))
    copy = next(x for x in api.get("/api/config/tables").json["items"] if x["name"] == f"Copy of {t['name']}")
    assert {c["id"] for c in copy["columns"]}.isdisjoint({c["id"] for c in t["columns"]})


def test_clone_project(api):
    p = api.get("/api/projects").json["items"][0]
    r = api.post(f"/api/projects/{p['id']}/clone")
    assert r.status_code == 201 and r.json["name"] == f"Copy of {p['name']}"
    assert [a["id"] for a in r.json["activities"]] == [a["id"] for a in api.get(f"/api/projects/{p['id']}").json["activities"]]
    assert api.get(f"/api/projects/{r.json['id']}/holes").json["total"] == 0


def test_list_csv_round_trip(api):
    lid = api.post("/api/config/lists", {"name": "Alteration"}).json["id"]
    csv = b"Value,Description,Colour\r\nSIL,Silicified,#cccccc\r\nCHL,Chlorite,\r\n"
    r = api.post(f"/api/config/lists/{lid}/import", data={"file": (io.BytesIO(csv), "alt.csv")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["added"] == 2
    csv2 = b"Value,Description,Active\r\nSIL,Silica flooding,TRUE\r\nEPI,Epidote,FALSE\r\n"
    r = api.post(f"/api/config/lists/{lid}/import", data={"file": (io.BytesIO(csv2), "alt.csv")}, content_type="multipart/form-data")
    assert (r.json["added"], r.json["updated"]) == (1, 1)
    vals = {v["value"]: v for v in r.json["list"]["values"]}
    assert vals["SIL"]["description"] == "Silica flooding" and vals["EPI"]["active"] is False
    out = api.get(f"/api/config/lists/{lid}/export").data.decode("utf-8-sig")
    assert out.splitlines()[0] == "Value,Description,Colour,Active" and "EPI,Epidote,,FALSE" in out


def test_categories(api):
    names = {c["name"]: c["used"] for c in api.get("/api/config/categories").json["items"]}
    assert names["Geology"] >= 1
    api.post("/api/config/categories", {"name": "Geotech"})
    assert api.delete("/api/config/categories/Geology").status_code == 409
    api.post("/api/config/categories/rename", {"from": "Geology", "to": "Geoscience"})
    names = {c["name"]: c["used"] for c in api.get("/api/config/categories").json["items"]}
    assert "Geology" not in names and names["Geoscience"] >= 1 and names["Geotech"] == 0
    assert api.delete("/api/config/categories/Geotech").status_code == 200
