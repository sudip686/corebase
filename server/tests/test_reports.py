import io

from openpyxl import load_workbook

from corebase.jobs import run_pending
from test_m2_features import ready_hole


def test_custom_report_table_group_and_formats(app, api):
    proj, hole, tables = ready_hole(api)
    lith = tables[0]
    c = {x["name"]: x["id"] for x in lith["columns"]}
    api.post(f"/api/holes/{hole['id']}/tables/{lith['id']}/rows/batch", {"upserts": [
        {"from": "0", "to": "2", "values": {c["Lithology"]: "BAS", c["Colour"]: "grey"}},
        {"from": "2", "to": "8", "values": {c["Lithology"]: "BAS"}},
        {"from": "8", "to": "9", "values": {c["Lithology"]: "GRN"}}]})
    aid = proj["activities"][0]["id"]
    cols = api.get(f"/api/reports/columns?projectId={proj['id']}&activityId={aid}&source={lith['id']}").json["columns"]
    assert [x["name"] for x in cols][:4] == ["Hole Number", "From", "To", "Thickness"]
    bad = api.post("/api/reports", {"name": "x", "projectId": proj["id"], "activityId": aid, "source": lith["id"], "filter": "{Nope} = 1"})
    assert bad.status_code == 422
    r = api.post("/api/reports", {"name": "Litho summary", "projectId": proj["id"], "activityId": aid, "source": lith["id"],
                                  "filter": "{Thickness} >= 1", "groupBy": c["Lithology"],
                                  "aggregates": [{"key": "thickness", "fn": "sum"}, {"key": "from", "fn": "min"}]})
    assert r.status_code == 201, r.json
    pv = api.get(f"/api/reports/{r.json['id']}/preview").json
    assert pv["columns"] == ["Lithology", "Count", "sum(Thickness)", "min(From)"]
    assert pv["rows"] == [["BAS", 2, "8", "0"], ["GRN", 1, "1", "8"]]
    api.put(f"/api/reports/{r.json['id']}", {"groupBy": "", "columns": ["hole", "from", "to", c["Lithology"]], "filter": "{Lithology} = 'BAS'"})
    pv = api.get(f"/api/reports/{r.json['id']}/preview").json
    assert pv["columns"] == ["Hole Number", "From", "To", "Lithology"] and len(pv["rows"]) == 2
    for fmt in ("csv", "xlsx"):
        j = api.post(f"/api/reports/{r.json['id']}/run", {"format": fmt})
        assert j.status_code == 202
        run_pending(app)
        job = api.get(f"/api/jobs/{j.json['id']}").json
        assert job["status"] == "succeeded", job
        data = api.get(f"/api/files/{job['outputFileId']}").data
        if fmt == "csv":
            assert data.decode("utf-8-sig").splitlines()[1] == f"{hole['holeNumber']},0,2,BAS"
        else:
            ws = load_workbook(io.BytesIO(data)).active
            assert [c.value for c in ws[2]] == [hole["holeNumber"], 0, 2, "BAS"]


def test_header_report(api):
    proj, hole, _ = ready_hole(api)
    aid = proj["activities"][0]["id"]
    r = api.post("/api/reports", {"name": "Collars", "projectId": proj["id"], "activityId": aid, "source": "header", "columns": ["hole", "status"]}).json
    pv = api.get(f"/api/reports/{r['id']}/preview").json
    assert pv["rows"] == [[hole["holeNumber"], "in_progress"]]
    assert [x["name"] for x in api.get("/api/reports").json["items"]] == ["Collars"]
