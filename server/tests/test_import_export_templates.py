import io
import zipfile

from corebase.jobs import run_pending
from test_api_flow import demo


def upload(api, pid, aid, files, url="imports", **form):
    data = {"activityId": aid, "files": [(io.BytesIO(b), n) for n, b in files], **form}
    return api.post(f"/api/projects/{pid}/{url}", data=data, content_type="multipart/form-data")


def run_job(app, api, r):
    assert r.status_code == 202, r.json
    run_pending(app)
    return api.get(f"/api/jobs/{r.json['id']}").json


def test_preview_suggests_mapping(api):
    proj, aid = demo(api)
    r = upload(api, proj["id"], aid, [("h.csv", b"HoleID,Prospect_Name,Bore Hole Azimuth,Junk\r\nA1,North,45,x\r\n"),
                                       ("l.csv", b"Hole,From_m,To_m,Lithology,Colour\r\nA1,0,5,BAS,grey\r\n")],
               url="imports/preview")
    assert r.status_code == 200, r.json
    tg = {t["name"]: t for t in r.json["targets"]}
    h, l = r.json["files"]
    assert h["mapping"]["target"] == "header" and h["mapping"]["holeColumn"] == "HoleID"
    assert h["mapping"]["columns"]["Junk"] == "" and h["mapping"]["columns"]["Bore Hole Azimuth"]
    assert l["mapping"]["target"] == tg["Lithostructural Log"]["id"]
    assert (l["mapping"]["fromColumn"], l["mapping"]["toColumn"]) == ("From_m", "To_m")
    assert l["sample"] == [["A1", "0", "5", "BAS", "grey"]] and l["rowCount"] == 1


def test_explicit_mapping_and_policies(app, api):
    proj, aid = demo(api)
    prev = upload(api, proj["id"], aid, [("x.csv", b"BH,Start,End,Rock\r\nB1,0,5,BAS\r\nB1,5,8,GRN\r\n")],
                  url="imports/preview").json
    lith = next(t for t in prev["targets"] if t["name"] == "Lithostructural Log")
    rock = next(f for f in lith["fields"] if f["name"] == "Lithology")
    mapping = {"x.csv": {"target": lith["id"], "holeColumn": "BH", "fromColumn": "Start", "toColumn": "End",
                         "columns": {"Rock": rock["id"]}}}
    import json
    j = run_job(app, api, upload(api, proj["id"], aid, [("x.csv", b"BH,Start,End,Rock\r\nB1,0,5,BAS\r\nB1,5,8,GRN\r\n")],
                                 mapping=json.dumps(mapping)))
    assert j["status"] == "succeeded", j
    hole = api.get(f"/api/projects/{proj['id']}/holes").json["items"][0]
    st = api.get(f"/api/holes/{hole['id']}/tables/{lith['id']}").json
    assert [(r["from"], r["to"], r["values"][rock["id"]]) for r in st["rows"]] == [("0", "5", "BAS"), ("5", "8", "GRN")]
    # create_only refuses an existing hole
    j = run_job(app, api, upload(api, proj["id"], aid, [("h.csv", b"HoleID,Prospect_Name\r\nB1,X\r\n")], existing="create_only"))
    assert j["status"] == "failed" and "already exists" in j["summary"]
    # duplicate hole ids in a header file
    j = run_job(app, api, upload(api, proj["id"], aid, [("h.csv", b"HoleID,Prospect_Name\r\nC1,X\r\nC1,Y\r\n")]))
    assert j["status"] == "failed"
    log = api.get(f"/api/files/{j['logFileId']}").data.decode("utf-8-sig")
    assert "Hole C1 appears more than once" in log


def test_export_template(app, api):
    proj, aid = demo(api)
    j = run_job(app, api, upload(api, proj["id"], aid, [("l.csv", b"HoleID,From,To\r\nE1,0,2\r\n")]))
    assert j["status"] == "succeeded"
    hole = api.get(f"/api/projects/{proj['id']}/holes").json["items"][0]
    b = api.get(f"/api/holes/{hole['id']}").json["bundle"]
    lith = b["tables"][0]
    az = next(f for f in b["header"]["fields"] if f["name"] == "Bore Hole Azimuth")
    r = api.post("/api/export-templates", {"projectId": proj["id"], "name": "Collars", "quoting": "all", "dateFormat": "dmy",
                                           "files": [{"name": "collar", "source": "header", "columns": [az["id"]]},
                                                     {"name": "litho", "source": lith["id"]}]})
    assert r.status_code == 201, r.json
    tid = r.json["id"]
    assert api.post("/api/export-templates", {"projectId": proj["id"], "name": "Bad", "files": [{"name": "x", "source": "nope"}]}).status_code == 422
    assert [t["name"] for t in api.get("/api/export-templates").json["items"]] == ["Collars"]
    j = run_job(app, api, api.post(f"/api/projects/{proj['id']}/exports", {"holeIds": [hole["id"]], "templateId": tid}))
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{j['outputFileId']}").data))
    assert sorted(z.namelist()) == ["collar.csv", "litho.csv"]
    assert z.read("collar.csv").decode("utf-8-sig").splitlines()[0] == '"Hole Number","Status","State","Bore Hole Azimuth"'
    assert api.put(f"/api/export-templates/{tid}", {"name": "Collars v2"}).json["name"] == "Collars v2"
    assert api.delete(f"/api/export-templates/{tid}").status_code == 200


def test_fields_library(api):
    items = api.get("/api/config/fields").json["items"]
    names = {(i["name"], i["usedIn"]["type"]) for i in items}
    assert ("Bore Hole Azimuth", "header") in names and ("Lithology", "table") in names


def test_project_schema(api):
    proj, aid = demo(api)
    acts = api.get(f"/api/projects/{proj['id']}/schema").json["activities"]
    assert acts[0]["activity"]["id"] == aid and len(acts[0]["tables"]) == 3


def test_unknown_list_value_suggestion(app, api):
    proj, aid = demo(api)
    j = run_job(app, api, upload(api, proj["id"], aid, [("l.csv", b"HoleID,From,To,Lithology\r\nZ1,0,1,bas\r\nZ1,1,2,GRNN\r\n")]))
    log = api.get(f"/api/files/{j['logFileId']}").data.decode("utf-8-sig")
    assert "(did you mean BAS?)" in log and "(did you mean GRN?)" in log
