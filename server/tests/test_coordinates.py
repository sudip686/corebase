import io
import zipfile

from corebase.jobs import run_pending
from test_api_flow import demo
from test_import_export_templates import run_job, upload


def new_hole(api):
    proj, aid = demo(api)
    return proj, aid, api.post(f"/api/projects/{proj['id']}/holes", {"activityId": aid}).json


def grid(api, name):
    return next(g for g in api.get("/api/grids").json["items"] if g["name"] == name)


def test_coordinates_sheet(api):
    proj, _, hole = new_hole(api)
    wgs = grid(api, "WGS 84")
    r = api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": wgs["id"], "x": "200", "y": "-3.5"})
    assert r.status_code == 200
    assert [i["message"] for i in r.json["issues"]] == ["Longitude must be between -180 and 180"]
    r = api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": wgs["id"], "x": "36.80", "y": "-3.5", "z": "1450"})
    assert r.json["issues"] == [] and r.json["coordinates"]["x"] == "36.8"
    h = api.get(f"/api/holes/{hole['id']}").json
    assert h["coordinates"]["grid"]["name"] == "WGS 84" and h["coordinateIssues"] == []
    utm = grid(api, "WGS 84 / UTM zone 37S")
    r = api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": utm["id"], "x": "abc", "y": ""})
    msgs = [i["message"] for i in r.json["issues"]]
    assert "Easting must be a number" in msgs and "Northing is required" in msgs
    api.post("/api/holes/state", {"holeIds": [hole["id"]], "state": "locked"})
    assert api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": utm["id"], "x": "1", "y": "2"}).status_code == 423
    assert api.delete(f"/api/config/grids/{utm['id']}").status_code == 409


def test_coordinates_import_export_clone(app, api):
    proj, aid, _ = new_hole(api)
    csv = b"HoleID,Easting,Northing,RL,Grid\r\nK1,500100.5,9600200,1500,WGS 84 / UTM zone 37S\r\nK2,1,2,3,Nope\r\n"
    j = run_job(app, api, upload(api, proj["id"], aid, [("collars.csv", csv)]))
    assert j["status"] == "failed"
    assert "Nope is not a grid" in api.get(f"/api/files/{j['logFileId']}").data.decode("utf-8-sig")
    j = run_job(app, api, upload(api, proj["id"], aid, [("collars.csv", csv.split(b"K2")[0])]))
    assert j["status"] == "succeeded", j
    k1 = next(h for h in api.get(f"/api/projects/{proj['id']}/holes").json["items"] if h["holeNumber"] == "K1")
    assert api.get(f"/api/holes/{k1['id']}/coordinates").json["x"] == "500100.5"
    j = run_job(app, api, api.post(f"/api/projects/{proj['id']}/exports", {"holeIds": [k1["id"]], "quoting": "minimal"}))
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{j['outputFileId']}").data))
    coords = next(n for n in z.namelist() if n.endswith("Coordinates.csv"))
    assert "K1,WGS 84 / UTM zone 37S,500100.5,9600200,1500" in z.read(coords).decode("utf-8-sig")
    c = api.post(f"/api/holes/{k1['id']}/clone", {}).json
    assert api.get(f"/api/holes/{c['id']}/coordinates").json["y"] == "9600200"


def test_custom_grid(api):
    r = api.post("/api/config/grids", {"name": "Local Mine Grid", "code": "", "geographic": False})
    assert r.status_code == 201
    assert api.post("/api/config/grids", {"name": "local mine grid"}).status_code == 409
    assert api.delete(f"/api/config/grids/{r.json['id']}").status_code == 200
