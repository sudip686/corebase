import math

from corebase.domain.desurvey import Station, desurvey
from test_m2_features import ready_hole


def test_desurvey_vertical_and_inclined():
    pts = desurvey((0, 0, 100), [], 50)
    assert pts[-1] == (50, 0, 0, 50)
    pts = desurvey((1000, 2000, 300), [Station(0, -60, 90), Station(100, -60, 90)], 100, negative_dip_down=True)
    d, x, y, z = pts[-1]
    assert d == 100 and math.isclose(x, 1050, abs_tol=1e-6) and math.isclose(y, 2000, abs_tol=1e-6)
    assert math.isclose(z, 300 - 100 * math.sin(math.radians(60)), abs_tol=1e-6)
    # curving hole: minimum curvature stays between the two tangents
    d, x, y, z = desurvey((0, 0, 0), [Station(0, -90, 0), Station(100, -45, 0)], 100)[-1]
    assert 0 < y < 100 * math.sin(math.radians(45)) and -100 < z < 0


def test_survey_table_and_trace(api):
    _, hole, tables = ready_hole(api)
    survey = next(t for t in tables if t["special_type"] == "survey")
    dip = next(c for c in survey["columns"] if c["name"] == "Dip")["id"]
    az = next(c for c in survey["columns"] if c["name"] == "Azimuth")["id"]
    url = f"/api/holes/{hole['id']}/tables/{survey['id']}/rows/batch"
    st = api.post(url, {"upserts": [{"from": "0", "values": {dip: "-60", az: "90"}}, {"from": "0", "values": {dip: "95", az: "90"}}]}).json
    msgs = [i["message"] for r in st["rows"] for i in r["issues"]]
    assert "Dip must be less than 90.0" in msgs and any("Duplicate" in m or "duplicate" in m for m in msgs)
    utm = next(g for g in api.get("/api/grids").json["items"] if g["name"] == "WGS 84 / UTM zone 37S")
    api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": utm["id"], "x": "500000", "y": "9600000", "z": "1000"})
    api.post(url, {"deletes": [st["rows"][1]["id"]]})
    api.post(f"/api/holes/{hole['id']}/tables/{tables[0]['id']}/rows/batch", {"upserts": [{"from": "0", "to": "100"}]})
    tr = api.get(f"/api/holes/{hole['id']}/trace").json
    assert tr["projected"] and tr["stations"] == 1
    end = tr["points"][-1]
    assert end["depth"] == 100 and round(end["x"]) == 500050 and round(end["z"]) == 913


def test_striplog_layout(api):
    _, hole, tables = ready_hole(api)
    lith = tables[0]
    col = lith["columns"][0]["id"]
    api.post(f"/api/holes/{hole['id']}/tables/{lith['id']}/rows/batch", {"upserts": [{"from": "0", "to": "4", "values": {col: "BAS"}}]})
    s = api.get(f"/api/holes/{hole['id']}/striplog").json
    assert s["layout"] == {"columns": []} and s["rows"][lith["id"]][0]["values"][col] == "BAS"
    assert api.put(f"/api/holes/{hole['id']}/striplog", {"columns": [{"tableId": lith["id"], "columnId": "nope"}]}).status_code == 422
    r = api.put(f"/api/holes/{hole['id']}/striplog", {"columns": [{"tableId": lith["id"], "columnId": col, "mode": "colours"}]})
    assert r.status_code == 200
    assert api.get(f"/api/holes/{hole['id']}/striplog").json["layout"]["columns"][0]["mode"] == "colours"
