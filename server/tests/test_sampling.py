import io

from corebase.domain import qaqc
from decimal import Decimal
from test_m2_features import ready_hole


def test_qaqc_rules():
    assert qaqc.parse_result("<0.01") == (Decimal("0.005"), "below detection")
    assert qaqc.parse_result("IS") == (None, "no value")
    assert qaqc.check_standard(Decimal("1.08"), Decimal("1"), Decimal("0.05"))[0] == "passed"
    assert qaqc.check_standard(Decimal("1.14"), Decimal("1"), Decimal("0.05"))[0] == "warning"
    assert qaqc.check_standard(Decimal("0.80"), Decimal("1"), Decimal("0.05"))[0] == "failed"
    assert qaqc.check_blank(Decimal("0.02"), Decimal("0.005")) == "passed"
    assert qaqc.check_blank(Decimal("0.2"), Decimal("0.005")) == "failed"


def setup_samples(api):
    proj, hole, tables = ready_hole(api)
    st = next(t for t in tables if t["special_type"] == "samples")
    c = {x["name"]: x["id"] for x in st["columns"]}
    rows = [("0", "1", "S001", "ORIG", "", ""), ("1", "2", "S002", "ORIG", "", ""), ("2", "2.1", "S003", "STD", "OREAS-500", ""),
            ("2.1", "2.2", "S004", "BLK", "BLANK-1", ""), ("2.2", "3", "S005", "FDUP", "", "S001")]
    r = api.post(f"/api/holes/{hole['id']}/tables/{st['id']}/rows/batch", {"upserts": [
        {"from": f, "to": t, "values": {c["Sample Number"]: sid, c["Sample Type"]: ty, c["CRM Code"]: crm, c["Parent Sample"]: par}}
        for f, t, sid, ty, crm, par in rows]})
    assert r.status_code == 200, r.json
    return proj, hole, st, c


def test_sample_numbers_unique_in_project(api):
    proj, hole, st, c = setup_samples(api)
    r = api.post(f"/api/holes/{hole['id']}/tables/{st['id']}/rows/batch", {"upserts": [{"from": "3", "to": "4", "values": {c["Sample Number"]: "S002"}}]})
    assert r.status_code == 422 and "already used" in r.json["detail"]


def test_dispatch_certificate_release(api):
    proj, hole, st, c = setup_samples(api)
    cfg = api.get("/api/sampling/config").json
    wf = cfg["workflows"][0]
    au = next(a for a in cfg["analytes"] if a["code"] == "Au")
    lst = api.get(f"/api/projects/{proj['id']}/dispatches").json
    assert lst["canCreate"] and lst["eligibleCount"] == 5
    d = api.post(f"/api/projects/{proj['id']}/dispatches", {"workflowId": wf["id"], "laboratory": "Demo Lab", "holeIds": [hole["id"]]}).json
    assert d["number"] == "DSP-0001" and d["sampleCount"] == 5
    assert api.post(f"/api/projects/{proj['id']}/dispatches", {"workflowId": wf["id"], "holeIds": [hole["id"]]}).status_code == 422
    cert = b"SAMPLE,Au_ppm,Cu_ppm\r\nS001,0.50,120\r\nS002,<0.005,80\r\nS003,1.30,505\r\nS004,0.30,2\r\nS005,0.55,125\r\nX999,1,1\r\n"
    up = lambda: api.post(f"/api/dispatches/{d['id']}/certificates", data={"file": (io.BytesIO(cert), "cert.csv")}, content_type="multipart/form-data")  # noqa: E731
    assert up().status_code == 409  # still draft
    r = api.post(f"/api/dispatches/{d['id']}/dispatch")
    assert r.status_code == 422 and r.json["code"] == "HEADER_INCOMPLETE"
    hdr = wf["header"]["fields"]
    vals = {f["id"]: {"Client Contact": "Jo Lab", "Priority": "RUSH"}.get(f["name"]) for f in hdr if f["name"] in ("Client Contact", "Priority")}
    assert api.patch(f"/api/dispatches/{d['id']}/header", {"values": vals}).json["headerIssues"] == []
    assert api.post(f"/api/dispatches/{d['id']}/dispatch").status_code == 200
    assert api.patch(f"/api/dispatches/{d['id']}/header", {"values": vals}).status_code == 409
    sub = api.get(f"/api/dispatches/{d['id']}/submittal.csv").data.decode("utf-8-sig")
    assert "S003,STD,OREAS-500" in sub and "Client Contact,Jo Lab" in sub
    r = up()
    assert r.status_code == 201, r.json
    assert r.json["unknownSamples"] == ["X999"] and r.json["results"] == 10
    res = {(x["sampleId"], x["analyteId"]): x for x in r.json["dispatch"]["results"]}
    assert res[("S003", au["id"])]["status"] == "failed"        # 1.30 vs 1.0 ± 0.05
    assert res[("S004", au["id"])]["status"] == "failed"        # blank 0.30 > 10 × 0.005
    assert res[("S005", au["id"])]["status"] == "passed"        # dup within 20 %
    assert res[("S002", au["id"])]["value"] == "0.0025"
    # accept a failure with reason, then release; remaining failed are held
    rid = res[("S003", au["id"])]["id"]
    assert api.post(f"/api/dispatches/{d['id']}/results/status", {"resultIds": [rid], "status": "accepted_with_failure"}).status_code == 422
    api.post(f"/api/dispatches/{d['id']}/results/status", {"resultIds": [rid], "status": "accepted_with_failure", "reason": "Lab re-check OK"})
    rel = api.post(f"/api/dispatches/{d['id']}/release").json
    assert rel["held"] >= 1 and rel["released"] >= 8
    hr = api.get(f"/api/holes/{hole['id']}/results").json
    s1 = next(s for s in hr["samples"] if s["sampleId"] == "S001")
    assert s1["values"][au["id"]]["value"] == "0.50"
    # re-import makes a new version
    r2 = up()
    assert r2.json["version"] == 2
    # QAQC chart data
    q = api.get(f"/api/reporting/qaqc?kind=standard&analyteId={au['id']}&crm=OREAS-500").json
    assert q["points"][0]["sampleId"] == "S003" and round(q["points"][0]["z"], 1) == 6.0
    q = api.get(f"/api/reporting/qaqc?kind=duplicate&analyteId={au['id']}").json
    assert q["points"][0]["original"] == 0.5 and q["points"][0]["duplicate"] == 0.55
    q = api.get(f"/api/reporting/qaqc?kind=blank&analyteId={au['id']}").json
    assert q["limit"] == 0.025 and q["points"][0]["value"] == 0.3


def test_sampling_config_crud(api):
    a = api.post("/api/config/analytes", {"code": "Ag", "unit": "ppm", "lowerDl": "0.2"})
    assert a.status_code == 201
    assert api.post("/api/config/analytes", {"code": "ag", "unit": "ppm"}).status_code == 409
    s = api.post("/api/config/lab-services", {"code": "Ag-AA62", "serviceType": "analysis", "analyteIds": [a.json["id"]]})
    assert s.status_code == 201 and s.json["analyteIds"] == [a.json["id"]]
    crm = api.post("/api/config/crms", {"code": "STD-AG", "kind": "standard", "certified": {a.json["id"]: {"expected": "10", "sd": "0.5"}}})
    assert crm.json["certified"][a.json["id"]]["sd"] == "0.5"
    w = api.post("/api/config/workflows", {"name": "Silver", "serviceIds": [s.json["id"]]})
    assert w.status_code == 201
    assert api.delete(f"/api/config/workflows/{w.json['id']}").status_code == 200
