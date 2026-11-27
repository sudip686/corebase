"""AI assistant: tools on the 50-hole regression data, config / register security, and the
tool-calling loop against a fake OpenAI-compatible model."""
import json
import os
import sys
from pathlib import Path

import pytest

from corebase.jobs import run_pending
from test_import_export_templates import upload

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "ai"))
import fake_llm  # noqa: E402

DATA = ROOT / "tools" / "regression" / "data"
EXP = json.loads((DATA / "expected.json").read_text())


@pytest.fixture()
def loaded(app, api):
    p = api.post("/api/projects", {"name": "Regression"}).json
    aid = next(a for a in api.get("/api/config/activities").json["items"] if a["name"] == "Demo Drilling Program")["id"]
    api.post(f"/api/projects/{p['id']}/activities", {"activityId": aid})
    files = [(n, (DATA / n).read_bytes()) for n in ("collars.csv", "coordinates.csv", "lithology.csv", "samples.csv", "survey.csv")]
    r = upload(api, p["id"], aid, files)
    assert r.status_code == 202
    run_pending(app)
    assert api.get(f"/api/jobs/{r.json['id']}").json["status"] == "succeeded"
    return p


@pytest.fixture()
def llm():
    srv = fake_llm.serve(0)
    fake_llm.REQUESTS.clear()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def tool(api, name, **args):
    r = api.post("/api/ai/tool", {"name": name, "args": args})
    assert r.status_code == 200, r.json
    return r.json


def test_tools_on_regression_data(loaded, api):
    lp = tool(api, "list_projects")
    reg = next(p for p in lp["projects"] if p["project"] == "Regression")
    assert reg["drill_holes"] == 50
    lith = next(t for t in reg["activities"][0]["tables"] if t["name"] == "Lithostructural Log")
    assert "Lithology" in lith["columns"] and "Thickness" in lith["columns"]
    # metres per rock = expected totals
    q = tool(api, "query_data", project="regression", table="lithostructural", group_by="Lithology", aggregate="sum")
    got = {r[0]: r[2] for r in q["rows"]}
    assert {k: str(float(v)) for k, v in got.items()} == {k: str(float(v)) for k, v in EXP["lithoMetres"].items()}
    # filter + automatic thickness total
    q = tool(api, "query_data", project="Regression", table="Lithostructural Log", filter="{Lithology} = 'BAS'", limit=3)
    assert float(q["sum_thickness_m"]) == float(EXP["lithoMetres"]["BAS"]) and len(q["rows"]) == 3
    # top-N sort on header data
    q = tool(api, "query_data", project="Regression", columns=["Hole Number", "Actual Depth"], sort_by="Actual Depth", limit=1)
    assert q["total_rows"] == 50 and q["rows"][0][1] == max((r[1] for r in tool(api, "query_data", project="Regression",
                                                             columns=["Hole Number", "Actual Depth"], limit=50)["rows"]), key=float)
    # helpful errors the model can recover from
    assert "Columns:" in tool(api, "query_data", project="Regression", table="header", columns=["Nope"])["error"]
    assert "Tables:" in tool(api, "query_data", project="Regression", table="assays")["error"]
    assert "Bad filter" in tool(api, "query_data", project="Regression", filter="{Thickness} >")["error"]
    h = tool(api, "get_hole", hole="rg-007")
    assert h["hole"] == "RG-007" and h["header"]["Prospect_Name"] == EXP["sample"]["prospect"] and h["coordinates"]["easting"] == EXP["sample"]["easting"]
    assert tool(api, "nope")["error"].startswith("Unknown tool")
    assert "No drill hole" in tool(api, "get_hole", hole="ZZ-1")["error"]


def test_config_is_admin_only_and_key_write_only(api, app):
    assert api.get("/api/ai/status").json["enabled"] is False
    r = api.put("/api/ai/config", {"enabled": True, "url": "ftp://x", "key": "k"})
    assert r.status_code == 422
    r = api.put("/api/ai/config", {"enabled": True, "url": "https://example.trycloudflare.com/v1", "key": "secret-key", "model": "personal-qwen"})
    assert r.status_code == 200 and r.json["hasKey"] is True and "key" not in r.json
    # a non-admin can't read or change it
    api.post("/api/users", {"email": "u@x.io", "name": "U", "password": "Password123!"})
    from conftest import Api
    c = app.test_client()
    u = Api(c, c.post("/api/auth/login", json={"email": "u@x.io", "password": "Password123!"}).json["token"])
    assert u.get("/api/ai/config").status_code == 403 and u.put("/api/ai/config", {"url": "https://evil"}).status_code == 403
    assert u.post("/api/ai/tool", {"name": "list_projects"}).status_code == 403


def test_register_needs_secret(api, monkeypatch):
    assert api.c.post("/api/ai/register", json={"url": "https://a.b"}).status_code == 404   # disabled without env secret
    monkeypatch.setenv("AI_REGISTER_SECRET", "s" * 24)
    assert api.c.post("/api/ai/register", json={"url": "https://a.b"}, headers={"X-CoreBase-AI-Secret": "wrong"}).status_code == 403
    r = api.c.post("/api/ai/register", json={"url": "https://a.trycloudflare.com", "key": "k1", "model": "personal-qwen"},
                   headers={"X-CoreBase-AI-Secret": "s" * 24})
    assert r.status_code == 200
    cfg = api.get("/api/ai/config").json
    assert cfg["enabled"] and cfg["url"] == "https://a.trycloudflare.com" and cfg["hasKey"] and cfg["registeredAt"]


def test_ask_disabled_and_offline(api):
    assert api.post("/api/ai/ask", {"question": "hi"}).json["code"] == "AI_DISABLED"
    api.put("/api/ai/config", {"enabled": True, "url": "http://127.0.0.1:9"})
    r = api.post("/api/ai/ask", {"question": "hi"})
    assert r.status_code == 503 and r.json["code"] == "AI_OFFLINE"
    assert api.get("/api/ai/status?fresh=1").json["online"] is False
    assert api.post("/api/ai/ask", {"question": ""}).status_code == 422


@pytest.mark.parametrize("style", ["native", "json_text", "xml_text"])
def test_ask_loop_with_fake_model(loaded, api, llm, monkeypatch, style):
    if style == "json_text":
        monkeypatch.setenv("FAKE_LLM_TEXT_CALLS", "1")
    if style == "xml_text":
        monkeypatch.setenv("FAKE_LLM_XML_CALLS", "1")
    monkeypatch.setattr(fake_llm, "KEY", "tok-123")
    api.put("/api/ai/config", {"enabled": True, "url": llm + "/v1", "key": "tok-123", "model": "fake-qwen"})
    st = api.get("/api/ai/status?fresh=1").json
    assert st["online"] is True and st["model"] == "fake-qwen"
    t = api.post("/api/ai/test").json
    assert t["ok"] and t["reply"] == "ready"
    r = api.post("/api/ai/ask", {"question": "How many metres of BAS did we log?"})
    assert r.status_code == 200, r.json
    assert f"Total {EXP['lithoMetres']['BAS']} m" in r.json["answer"]
    assert r.json["steps"][0]["tool"] == "query_data"
    first = r.json["answer"].split("e.g. ")[1].rstrip(".")
    assert first in r.json["holes"] and r.json["holes"][first]["projectId"] == loaded["id"]
    # the model got the tool list and the key
    assert {t["function"]["name"] for t in next(x for x in fake_llm.REQUESTS if x.get("tools"))["tools"]} == {"list_projects", "query_data", "get_hole", "assay_results", "qaqc_summary"}
    r = api.post("/api/ai/ask", {"question": "Tell me about hole RG-012", "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]})
    assert "RG-012 is new / active" in r.json["answer"]
    assert api.get("/api/ai/status").json["online"] is True


def test_parsers_and_final_round():
    from corebase import ai
    m = {"content": "<tool_call>\n<function=assay_results>\n<parameter=analyte>\nAu\n</parameter>\n<parameter=limit>\n5\n</parameter>\n</function>\n</tool_call>"}
    c = ai.tool_calls_of(m)
    assert c == [{"id": "xml_0", "name": "assay_results", "args": {"analyte": "Au", "limit": 5}}]
    assert ai.clean_answer("Done.<tool_call>\n<function=x>\n</function>\n</tool_call> <tool_call>{\"name\":1") == "Done."


def test_qaqc_summary_lists_affected_holes(loaded, api, app):
    cfg = api.get("/api/sampling/config").json
    wf = cfg["workflows"][0]
    holes = api.get(f"/api/projects/{loaded['id']}/holes?size=100").json["items"]
    for h in holes:
        api.post(f"/api/holes/{h['id']}/status", {"status": "in_progress"})
    d = api.post(f"/api/projects/{loaded['id']}/dispatches", {"workflowId": wf["id"], "laboratory": "Lab", "holeIds": [h["id"] for h in holes]}).json
    vals = {f["id"]: {"Client Contact": "x", "Priority": "STD"}[f["name"]] for f in wf["header"]["fields"] if f["name"] in ("Client Contact", "Priority")}
    api.patch(f"/api/dispatches/{d['id']}/header", {"values": vals})
    api.post(f"/api/dispatches/{d['id']}/dispatch")
    import io
    api.post(f"/api/dispatches/{d['id']}/certificates", data={"file": (io.BytesIO((DATA / "certificate.csv").read_bytes()), "c.csv")}, content_type="multipart/form-data")
    q = tool(api, "qaqc_summary", project="Regression")["dispatches"][0]
    assert sum(q["holes_with_failed_qc"].values()) == EXP["auStatus"]["STD"]["failed"] + EXP["auStatus"]["BLK"]["failed"]
    assert len(json.dumps(q)) < 6000
    std = next(x for x in q["failed_or_warning"] if x[2] == "STD Au" and x[5] == "failed")
    assert std[6].startswith("HIGH: expected 1.0")
