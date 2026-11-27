"""Regression tests for fixes found in the independent review."""
from test_api_flow import fill_header
from test_coordinates import grid, new_hole


def test_rename_to_existing_list_name_is_409(api):
    a = api.post("/api/config/lists", {"name": "Review A"}).json
    api.post("/api/config/lists", {"name": "Review B"})
    r = api.put(f"/api/config/lists/{a['id']}", {"name": "Review B"})
    assert r.status_code == 409, r.json
    # the session is usable after the conflict
    assert api.get("/api/config/lists").status_code == 200


def test_trace_without_grid_or_bad_coordinates(api):
    _, _, hole = new_hole(api)
    r = api.get(f"/api/holes/{hole['id']}/trace")
    assert r.status_code == 200 and r.json["projected"] is False
    utm = grid(api, "WGS 84 / UTM zone 37S")
    api.put(f"/api/holes/{hole['id']}/coordinates", {"gridId": utm["id"], "x": "abc", "y": "2"})
    r = api.get(f"/api/holes/{hole['id']}/trace")
    assert r.status_code == 200 and r.json["projected"] is False


def test_create_rows_total_cap(api):
    _, _, hole = new_hole(api)
    h = fill_header(api, hole)
    api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"})
    t = h["bundle"]["tables"][0]
    url = f"/api/holes/{hole['id']}/tables/{t['id']}/rows/generate"
    assert api.post(url, {"start": "0", "end": "9000", "interval": "1"}).status_code == 200
    r = api.post(url, {"start": "9000", "end": "11000", "interval": "1"})
    assert r.status_code == 422 and r.json["code"] == "TOO_MANY_ROWS"


def test_nosniff_header(api):
    assert api.get("/api/grids").headers["X-Content-Type-Options"] == "nosniff"


def test_password_change_returns_working_token(api):
    from conftest import ADMIN
    r = api.post("/api/me/password", {"current": ADMIN[1], "new": "NewPassw0rd!"})
    assert r.status_code == 200 and r.json["token"]
    old = api.token
    api.token = r.json["token"]
    assert api.get("/api/grids").status_code == 200
    api.token = old
    assert api.get("/api/grids").status_code == 401
