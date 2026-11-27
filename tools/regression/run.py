"""Pre-deploy regression run: load 50 drill holes through the real HTTP API and check the major features.

Starts its own server on a fresh database (SQLite by default, or PostgreSQL with --pg), so it never
touches production data. Exit code 0 = all checks passed.

    python3 tools/regression/run.py                       # SQLite
    python3 tools/regression/run.py --pg postgresql://...  # PostgreSQL (empty database)
    python3 tools/regression/run.py --keep                # leave the server running at the end for a look

Only the Python standard library is needed to run the checks; the server needs server/requirements.txt.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import uuid
import zipfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "data"
PORT = int(os.environ.get("REGRESSION_PORT", "8095"))
BASE = f"http://127.0.0.1:{PORT}"
EMAIL, PASSWORD = "regression@corebase.local", "Regression-" + uuid.uuid4().hex[:12]
ACTIVITY = "Demo Drilling Program"


# ---------------------------------------------------------------- HTTP client
class Resp:
    def __init__(self, status: int, body: bytes, headers):
        self.status, self.body, self.headers = status, body, headers

    @property
    def json(self):
        return json.loads(self.body or b"null")

    @property
    def text(self) -> str:
        return self.body.decode("utf-8-sig")


class Client:
    token: str | None = None

    def call(self, method: str, path: str, body=None, files=None, form=None) -> Resp:
        headers, data = {}, None
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if files is not None:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in (form or {}).items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            for field, name, content in files:
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                             f"Content-Type: text/csv\r\n\r\n".encode() + content + b"\r\n")
            data = b"".join(parts) + f"--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return Resp(r.status, r.read(), r.headers)
        except urllib.error.HTTPError as e:
            return Resp(e.code, e.read(), e.headers)

    def get(self, p): return self.call("GET", p)
    def post(self, p, b=None, **kw): return self.call("POST", p, b, **kw)
    def put(self, p, b=None): return self.call("PUT", p, b)
    def patch(self, p, b=None): return self.call("PATCH", p, b)
    def delete(self, p): return self.call("DELETE", p)


api = Client()


def ok(r: Resp, status=(200, 201, 202)) -> Resp:
    st = status if isinstance(status, tuple) else (status,)
    if r.status not in st:
        raise AssertionError(f"HTTP {r.status} (wanted {st}): {r.body[:300]!r}")
    return r


def eq(actual, expected, what: str):
    if actual != expected:
        raise AssertionError(f"{what}: got {actual!r}, expected {expected!r}")


def wait_job(job_id: str, timeout=180) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = ok(api.get(f"/api/jobs/{job_id}")).json
        if j["status"] in ("succeeded", "failed"):
            return j
        time.sleep(0.3)
    raise AssertionError(f"job {job_id} still running after {timeout}s")


def read_data(name: str) -> bytes:
    return (DATA / name).read_bytes()


def csv_rows(body: bytes | str) -> list[list[str]]:
    text = body.decode("utf-8-sig") if isinstance(body, bytes) else body
    return list(csv.reader(io.StringIO(text)))


def dec(s) -> Decimal:
    return Decimal(str(s))


# ---------------------------------------------------------------- server
def start_server(db_url: str) -> subprocess.Popen:
    env = {**os.environ, "DATABASE_URL": db_url, "ADMIN_EMAIL": EMAIL, "ADMIN_PASSWORD": PASSWORD,
           "ADMIN_NAME": "Regression Runner", "SECRET_KEY": uuid.uuid4().hex * 2, "DEMO_DATA": "true", "RUN_JOBS": "true"}
    code = f"import logging; logging.disable(logging.INFO)\nfrom wsgi import app; app.run(port={PORT}, threaded=True)"
    log = open(Path(tempfile.gettempdir()) / "corebase-regression-server.log", "w")
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT / "server", env=env, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(100):
        if proc.poll() is not None:
            raise SystemExit(f"server exited early, see {log.name}")
        try:
            urllib.request.urlopen(BASE + "/healthz", timeout=1)
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    proc.kill()
    raise SystemExit("server did not start")


# ---------------------------------------------------------------- checks
class Ctx:
    exp: dict
    project: dict
    aid: str
    bundle: dict
    holes: dict          # hole number -> hole summary
    tables: dict         # 'litho' | 'samples' | 'survey' -> table def


ctx = Ctx()
CHECKS: list = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


@check("Health check and sign in")
def c_login():
    h = ok(api.get("/healthz")).json
    eq(h["status"], "ok", "health")
    eq(api.post("/api/auth/login", {"email": EMAIL, "password": "wrong-password"}).status, 401, "bad password")
    api.token = ok(api.post("/api/auth/login", {"email": EMAIL, "password": PASSWORD})).json["token"]
    eq(api.get("/api/me").json["email"], EMAIL, "me")


@check("Create a project and attach the drilling activity")
def c_project():
    ctx.exp = json.loads((DATA / "expected.json").read_text())
    name = f"Regression {time.strftime('%Y%m%d-%H%M%S')}"
    ctx.project = ok(api.post("/api/projects", {"name": name, "description": "Automated regression run"}), 201).json
    acts = ok(api.get("/api/config/activities")).json["items"]
    act = next((a for a in acts if a["name"] == ACTIVITY), None)
    assert act, f"activity {ACTIVITY!r} missing (DEMO_DATA must be on)"
    ctx.aid = act["id"]
    ok(api.post(f"/api/projects/{ctx.project['id']}/activities", {"activityId": ctx.aid}))
    p = ok(api.get(f"/api/projects/{ctx.project['id']}")).json
    eq([a["id"] for a in p["activities"]], [ctx.aid], "project activities")


IMPORT_FILES = ["collars.csv", "coordinates.csv", "lithology.csv", "samples.csv", "survey.csv"]


@check("Import preview auto-maps all five files")
def c_preview():
    pid = ctx.project["id"]
    r = ok(api.post(f"/api/projects/{pid}/imports/preview", files=[("files", n, read_data(n)) for n in IMPORT_FILES],
                    form={"activityId": ctx.aid})).json
    names = {t["id"]: t["name"] for t in r["targets"]}
    got = {f["name"]: names.get(f["mapping"]["target"], f["mapping"]["target"]) for f in r["files"]}
    eq(got, {"collars.csv": "Demo Drilling Header", "coordinates.csv": "Coordinates", "lithology.csv": "Lithostructural Log",
             "samples.csv": "Sample Details", "survey.csv": "Downhole Survey"}, "targets")
    for f in r["files"]:
        unmapped = [c for c, v in f["mapping"]["columns"].items() if not v]
        eq(unmapped, [], f"unmapped columns in {f['name']}")


@check("Import 50 drill holes (header, coordinates, 3 tables) as one job")
def c_import():
    pid = ctx.project["id"]
    t0 = time.time()
    r = ok(api.post(f"/api/projects/{pid}/imports", files=[("files", n, read_data(n)) for n in IMPORT_FILES],
                    form={"activityId": ctx.aid}), 202)
    j = wait_job(r.json["id"])
    assert j["status"] == "succeeded", f"import failed: {j.get('summary')}"
    holes = ok(api.get(f"/api/projects/{pid}/holes?size=100")).json
    eq(holes["total"], ctx.exp["holes"], "hole count")
    ctx.holes = {h["holeNumber"]: h for h in holes["items"]}
    eq(sorted(ctx.holes), ctx.exp["holeNumbers"], "hole numbers")
    any_hole = next(iter(ctx.holes.values()))
    ctx.bundle = ok(api.get(f"/api/holes/{any_hole['id']}")).json["bundle"]
    by = {t["name"]: t for t in ctx.bundle["tables"]}
    ctx.tables = {"litho": by["Lithostructural Log"], "samples": by["Sample Details"], "survey": by["Downhole Survey"]}
    print(f"      import took {time.time() - t0:.1f}s")


@check("Header values and coordinates match the source CSV")
def c_header():
    s = ctx.exp["sample"]
    h = ok(api.get(f"/api/holes/{ctx.holes[s['hole']]['id']}")).json
    f = {x["name"]: x["id"] for x in h["bundle"]["header"]["fields"]}
    hv = h["headerValues"]
    for field, key in (("Prospect_Name", "prospect"), ("Hole type", "holeType"), ("Actual Depth", "actual"),
                       ("Bore Hole Dip", "dip"), ("Bore Hole Azimuth", "azimuth"), ("Start Date", "startDate")):
        eq(str(hv.get(f[field])), s[key], field)
    c = h["coordinates"]
    eq((c["x"], c["y"], c["grid"]["code"]), (s["easting"], s["northing"], "EPSG:32737"), "coordinates")
    eq(h.get("coordinateIssues", []), [], "coordinate issues")


@check("Table row counts per hole match the source (lithology, samples, survey)")
def c_rows():
    src = {k: csv_rows(read_data(n))[1:] for k, n in (("litho", "lithology.csv"), ("samples", "samples.csv"), ("survey", "survey.csv"))}
    totals = {k: 0 for k in src}
    errors = []
    for num, h in ctx.holes.items():
        for k, t in ctx.tables.items():
            st = ok(api.get(f"/api/holes/{h['id']}/tables/{t['id']}")).json
            want = sum(1 for r in src[k] if r[0] == num)
            if len(st["rows"]) != want:
                errors.append(f"{num} {k}: {len(st['rows'])} rows, expected {want}")
            totals[k] += len(st["rows"])
            bad = [i for r in st["rows"] for i in r.get("issues", []) if i.get("severity") in ("error", "block")]
            if bad:
                errors.append(f"{num} {k}: unexpected issues {bad[:2]}")
    assert not errors, "; ".join(errors[:5])
    eq(totals, ctx.exp["rows"], "total rows")


@check("Register search, prospect filter and paging")
def c_register():
    pid = ctx.project["id"]
    r = ok(api.get(f"/api/projects/{pid}/holes?q=rg-00&size=100")).json
    eq(r["total"], 9, "search 'rg-00'")
    p1 = ok(api.get(f"/api/projects/{pid}/holes?size=20&page=3")).json
    eq((p1["total"], len(p1["items"])), (50, 10), "page 3 of 20")
    fid = next(x["id"] for x in ctx.bundle["header"]["fields"] if x["name"] == "Prospect_Name")
    flt = json.dumps([{"field": f"header:{fid}", "value": "Simba East"}, {"field": "hasCoordinates", "value": True}])
    r = ok(api.get(f"/api/projects/{pid}/holes?size=100&filters={urllib.request.quote(flt)}")).json
    eq(r["total"], ctx.exp["prospects"]["Simba East"], "prospect filter")


@check("Status: New → In Progress for all 50 holes (required header complete)")
def c_status():
    bad = []
    for num, h in ctx.holes.items():
        r = api.post(f"/api/holes/{h['id']}/status", {"status": "in_progress"})
        if r.status != 200:
            bad.append(f"{num}: {r.status} {r.body[:120]!r}")
    assert not bad, "; ".join(bad[:5])
    items = ok(api.get(f"/api/projects/{ctx.project['id']}/holes?size=100")).json["items"]
    eq({h["status"] for h in items}, {"in_progress"}, "statuses")


@check("3D trace uses collar + survey (minimum curvature)")
def c_trace():
    s = ctx.exp["sample"]
    t = ok(api.get(f"/api/holes/{ctx.holes[s['hole']]['id']}/trace")).json
    assert t["projected"] is True, "trace not projected"
    assert t["stations"] >= 3, t["stations"]
    first, last = t["points"][0], t["points"][-1]
    eq((round(dec(first["x"]), 1), round(dec(first["y"]), 1)), (round(dec(s["easting"]), 1), round(dec(s["northing"]), 1)), "collar")
    assert dec(last["z"]) < dec(first["z"]), "hole should go down"


@check("Invalid import fails and the log lists every problem")
def c_bad_import():
    r = ok(api.post(f"/api/projects/{ctx.project['id']}/imports", files=[("files", "bad_lithology.csv", read_data("bad_lithology.csv"))],
                    form={"activityId": ctx.aid}), 202)
    j = wait_job(r.json["id"])
    eq(j["status"], "failed", "bad import status")
    log = ok(api.get(f"/api/files/{j['logFileId']}")).text
    for needle in ("XYZ", "overlap", "RG-BAD"):
        assert needle.lower() in log.lower(), f"log missing {needle!r}: {log[:400]}"
    total = ok(api.get(f"/api/projects/{ctx.project['id']}/holes?size=100")).json["total"]
    eq(total, 50, "failed import must not create holes")


@check("Validation rule flags lithology intervals longer than 20 m")
def c_validation():
    lt = ctx.tables["litho"]
    r = ok(api.post("/api/config/validations", {"name": "Regression long interval", "scope": "table", "targetId": lt["id"],
                                                "severity": "warning", "formula": "{Thickness} <= 20",
                                                "message": "Interval longer than 20 m"}), 201).json
    try:
        flagged = 0
        for h in ctx.holes.values():
            st = ok(api.get(f"/api/holes/{h['id']}/tables/{lt['id']}")).json
            flagged += sum(1 for row in st["rows"] if any(i.get("message") == "Interval longer than 20 m" for i in row.get("issues", [])))
        eq(flagged, ctx.exp["lithoOver20"], "flagged intervals")
    finally:
        ok(api.delete(f"/api/config/validations/{r['id']}"))


@check("Custom report: metres per lithology (group + sum) and CSV run")
def c_report():
    lt = ctx.tables["litho"]
    rock = next(c["id"] for c in lt["columns"] if c["name"] == "Lithology")
    r = ok(api.post("/api/reports", {"name": f"Regression litho {uuid.uuid4().hex[:6]}", "projectId": ctx.project["id"],
                                     "activityId": ctx.aid, "source": lt["id"], "groupBy": rock,
                                     "aggregates": [{"key": "thickness", "fn": "sum"}]}), 201).json
    pv = ok(api.get(f"/api/reports/{r['id']}/preview")).json
    got = {row[0]: str(dec(row[2]).normalize()) for row in pv["rows"]}
    want = {k: str(dec(v).normalize()) for k, v in ctx.exp["lithoMetres"].items()}
    eq(got, want, "metres per rock")
    j = wait_job(ok(api.post(f"/api/reports/{r['id']}/run", {"format": "csv"}), 202).json["id"])
    eq(j["status"], "succeeded", "report job")
    rows = csv_rows(ok(api.get(f"/api/files/{j['outputFileId']}")).body)
    eq(len(rows) - 1, len(want), "report CSV rows")
    ok(api.delete(f"/api/reports/{r['id']}"))


@check("Export all 50 holes to ZIP, then re-import into a new project: identical data")
def c_roundtrip():
    pid = ctx.project["id"]
    ids = [h["id"] for h in ctx.holes.values()]
    j = wait_job(ok(api.post(f"/api/projects/{pid}/exports", {"holeIds": ids, "dateFormat": "iso", "quoting": "minimal", "includeSystemFields": True}), 202).json["id"])
    eq(j["status"], "succeeded", "export job")
    z1 = zipfile.ZipFile(io.BytesIO(ok(api.get(f"/api/files/{j['outputFileId']}")).body))
    names = sorted(z1.namelist())
    eq(len(names), 5, f"zip files {names}")
    # every exported file must equal the source data (same rows, same values, same order)
    def norm_rows(rows, n):
        return sorted(tuple(r[:n]) for r in rows)
    for part, src, n in (("Lithostructural", "lithology.csv", 7), ("Sample Details", "samples.csv", 9), ("Downhole Survey", "survey.csv", 5),
                         ("Coordinates", "coordinates.csv", 4)):
        name = next(x for x in names if part in x)
        got = csv_rows(z1.read(name))[1:]
        want = csv_rows(read_data(src))[1:]
        if part == "Coordinates":
            got = [[r[0], r[2], r[3], r[4]] for r in got]
        eq(len(got), len(want), f"exported rows in {name}")
        eq(norm_rows(got, n), norm_rows(want, n), f"exported values in {name}")
    hdr = csv_rows(z1.read(next(x for x in names if "Header" in x)))
    src = csv_rows(read_data("collars.csv"))
    col = {c: i for i, c in enumerate(hdr[0])}
    got = sorted(tuple(r[col[c]] if c != "HoleID" else r[0] for c in src[0]) for r in hdr[1:])
    eq(got, sorted(tuple(r) for r in src[1:]), "exported header values")
    # re-import the export into a fresh project and export again
    p2 = ok(api.post("/api/projects", {"name": ctx.project["name"] + " copy"}), 201).json
    ok(api.post(f"/api/projects/{p2['id']}/activities", {"activityId": ctx.aid}))
    j2 = wait_job(ok(api.post(f"/api/projects/{p2['id']}/imports", files=[("files", n, z1.read(n)) for n in names],
                              form={"activityId": ctx.aid}), 202).json["id"])
    assert j2["status"] == "succeeded", f"re-import failed: {j2.get('summary')}"
    h2 = ok(api.get(f"/api/projects/{p2['id']}/holes?size=100")).json["items"]
    eq(len(h2), 50, "re-imported holes")
    j3 = wait_job(ok(api.post(f"/api/projects/{p2['id']}/exports", {"holeIds": [h["id"] for h in h2], "dateFormat": "iso", "quoting": "minimal", "includeSystemFields": True}), 202).json["id"])
    z2 = zipfile.ZipFile(io.BytesIO(ok(api.get(f"/api/files/{j3['outputFileId']}")).body))
    for n in names:
        a, b = csv_rows(z1.read(n)), csv_rows(z2.read(n))
        if "Header" in n:   # status differs (re-imported holes start as New); compare everything else
            a = [r[:1] + r[3:] for r in a]
            b = [r[:1] + r[3:] for r in b]
        eq(b, a, f"round trip {n}")
    ctx.project2 = p2


@check("Excel workbook (.xlsx, one sheet per table) imports the same data as CSV")
def c_xlsx():
    sys.path.insert(0, str(HERE))
    import generate
    book = Path(tempfile.mkdtemp()) / "Regression workbook.xlsx"
    generate.write_xlsx({generate.SHEETS[k]: csv_rows(read_data(k)) for k in generate.SHEETS}, book)
    p = ok(api.post("/api/projects", {"name": ctx.project["name"] + " xlsx"}), 201).json
    ok(api.post(f"/api/projects/{p['id']}/activities", {"activityId": ctx.aid}))
    pv = ok(api.post(f"/api/projects/{p['id']}/imports/preview", files=[("files", book.name, book.read_bytes())], form={"activityId": ctx.aid})).json
    eq(len(pv["files"]), 5, "sheets seen as files")
    j = wait_job(ok(api.post(f"/api/projects/{p['id']}/imports", files=[("files", book.name, book.read_bytes())],
                             form={"activityId": ctx.aid}), 202).json["id"])
    assert j["status"] == "succeeded", f"xlsx import failed: {j.get('summary')}"
    holes = ok(api.get(f"/api/projects/{p['id']}/holes?size=100")).json["items"]
    eq(len(holes), 50, "holes from xlsx")
    j2 = wait_job(ok(api.post(f"/api/projects/{p['id']}/exports", {"holeIds": [h["id"] for h in holes], "dateFormat": "iso", "quoting": "minimal", "includeSystemFields": True}), 202).json["id"])
    z = zipfile.ZipFile(io.BytesIO(ok(api.get(f"/api/files/{j2['outputFileId']}")).body))
    lith = csv_rows(z.read(next(n for n in z.namelist() if "Lithostructural" in n)))[1:]
    eq(sorted(tuple(r[:7]) for r in lith), sorted(tuple(r) for r in csv_rows(read_data("lithology.csv"))[1:]), "xlsx lithology values")


@check("Sample dispatch: create, dispatch, lab certificate, QAQC, release")
def c_dispatch():
    pid = ctx.project["id"]
    cfg = ok(api.get("/api/sampling/config")).json
    wf = cfg["workflows"][0]
    au = next(a for a in cfg["analytes"] if a["code"] == "Au")
    total = sum(ctx.exp["samplesByType"].values())
    lst = ok(api.get(f"/api/projects/{pid}/dispatches")).json
    eq(lst["eligibleCount"], total, "eligible samples")
    d = ok(api.post(f"/api/projects/{pid}/dispatches", {"workflowId": wf["id"], "laboratory": "Demo Lab",
                                                        "holeIds": [h["id"] for h in ctx.holes.values()]}), 201).json
    eq(d["sampleCount"], total, "dispatch sample count")
    vals = {f["id"]: {"Client Contact": "Regression Lab", "Priority": "STD"}[f["name"]]
            for f in wf["header"]["fields"] if f["name"] in ("Client Contact", "Priority")}
    eq(ok(api.patch(f"/api/dispatches/{d['id']}/header", {"values": vals})).json["headerIssues"], [], "dispatch header")
    ok(api.post(f"/api/dispatches/{d['id']}/dispatch"))
    sub = csv_rows(ok(api.get(f"/api/dispatches/{d['id']}/submittal.csv")).body)
    assert sum(1 for r in sub if r and r[0].startswith("SMP")) == total, "submittal sample rows"
    r = ok(api.post(f"/api/dispatches/{d['id']}/certificates", files=[("file", "certificate.csv", read_data("certificate.csv"))]), 201).json
    eq(r["unknownSamples"], [], "unknown samples")
    eq(r["results"], total * 2, "result count (Au + Cu)")
    types = {row[3]: row[4] for row in csv_rows(read_data("samples.csv"))[1:]}
    got = {"STD": {"passed": 0, "failed": 0}, "BLK": {"passed": 0, "failed": 0}}
    for res in r["dispatch"]["results"]:
        ty = types.get(res["sampleId"])
        if res["analyteId"] == au["id"] and ty in got and res["status"] in ("passed", "failed"):
            got[ty][res["status"]] += 1
    eq(got, ctx.exp["auStatus"], "Au QAQC statuses")
    dup_fail = [x for x in r["dispatch"]["results"] if types.get(x["sampleId"]) == "FDUP" and x["analyteId"] == au["id"] and x["status"] == "failed"]
    eq(dup_fail, [], "duplicates within tolerance")
    rel = ok(api.post(f"/api/dispatches/{d['id']}/release")).json
    assert rel["released"] > 0 and rel["held"] >= ctx.exp["auStatus"]["STD"]["failed"], rel
    q = ok(api.get(f"/api/reporting/qaqc?kind=standard&analyteId={au['id']}&crm=OREAS-500")).json
    pts = q.get("points") or q.get("items") or []
    assert len(pts) >= ctx.exp["samplesByType"]["STD"], f"QAQC chart points: {len(pts)}"


@check("Lock / edit / delete rules; duplicate hole number rejected; clone")
def c_states():
    nums = ctx.exp["holeNumbers"]
    a, b = ctx.holes[nums[0]], ctx.holes[nums[1]]
    eq(api.post(f"/api/holes/{a['id']}/rename", {"holeNumber": nums[1]}).status, 409, "rename to existing")
    ok(api.post("/api/holes/state", {"holeIds": [a["id"]], "state": "locked"}))
    lt = ctx.tables["litho"]
    eq(api.post(f"/api/holes/{a['id']}/tables/{lt['id']}/rows/batch", {"upserts": [{"from": "500", "to": "501"}]}).status, 423, "edit locked")
    eq(api.delete(f"/api/holes/{a['id']}?confirm={nums[0]}").status in (409, 423), True, "delete locked")
    ok(api.post("/api/holes/state", {"holeIds": [a["id"]], "state": "active"}))
    c = ok(api.post(f"/api/holes/{b['id']}/clone", {"holeNumber": "RG-CLONE"}), (200, 201)).json
    cid = c.get("id") or c.get("hole", {}).get("id")
    st = ok(api.get(f"/api/holes/{cid}/tables/{lt['id']}")).json
    src = ok(api.get(f"/api/holes/{b['id']}/tables/{lt['id']}")).json
    eq(len(st["rows"]), len(src["rows"]), "cloned lithology rows")
    eq(api.delete(f"/api/holes/{cid}?confirm=WRONG").status, 422, "typed delete mismatch")
    ok(api.delete(f"/api/holes/{cid}?confirm=RG-CLONE"))


@check("Events and jobs record what happened")
def c_events():
    jobs = ok(api.get("/api/jobs")).json["items"]
    kinds = {(j["type"], j["status"]) for j in jobs}
    for k in (("import", "succeeded"), ("import", "failed"), ("export", "succeeded")):
        assert k in kinds, f"missing job {k}: {kinds}"
    ev = ok(api.get("/api/events")).json["items"]
    assert ev, "no events"


@check("Security basics: no token → 401, nosniff header, bad token rejected")
def c_security():
    tok, api.token = api.token, None
    try:
        eq(api.get(f"/api/projects/{ctx.project['id']}/holes").status, 401, "anonymous")
        api.token = tok[:-2] + ("AA" if not tok.endswith("AA") else "BB")
        eq(api.get("/api/projects").status, 401, "tampered token")
    finally:
        api.token = tok
    eq(api.get("/api/grids").headers.get("X-Content-Type-Options"), "nosniff", "nosniff")


# ---------------------------------------------------------------- main
def main() -> int:
    global PORT, BASE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pg", help="PostgreSQL URL of an EMPTY database to run against (default: temporary SQLite)")
    ap.add_argument("--keep", action="store_true", help="keep the server running after the checks")
    ap.add_argument("--only", help="comma-separated substrings: run only matching checks (setup checks always run)")
    args = ap.parse_args()
    if not (DATA / "expected.json").exists():
        subprocess.check_call([sys.executable, str(HERE / "generate.py")])
    tmp = tempfile.mkdtemp(prefix="corebase-regression-")
    server = start_server(args.pg or f"sqlite:///{tmp}/regression.db")
    print(f"CoreBase regression — {BASE} on {'PostgreSQL' if args.pg else 'SQLite'}\n")
    results = []
    t_all = time.time()
    try:
        setup = {"Health check and sign in", "Create a project and attach the drilling activity",
                 "Import 50 drill holes (header, coordinates, 3 tables) as one job"}
        wanted = [s.strip().lower() for s in (args.only or "").split(",") if s.strip()]
        for name, fn in CHECKS:
            if wanted and name not in setup and not any(w in name.lower() for w in wanted):
                continue
            t0 = time.time()
            try:
                fn()
                results.append((name, True, ""))
                print(f"PASS  {name}  ({time.time() - t0:.1f}s)")
            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                results.append((name, False, msg))
                print(f"FAIL  {name}  ({time.time() - t0:.1f}s)\n      {msg[:600]}")
                if os.environ.get("REGRESSION_TRACE"):
                    traceback.print_exc()
                if name in setup:
                    print("      setup failed — stopping")
                    break
        passed = sum(1 for r in results if r[1])
        print(f"\n{passed}/{len(results)} checks passed in {time.time() - t_all:.0f}s")
        if args.keep:
            print(f"Server still running at {BASE} (sign in as {EMAIL} / {PASSWORD}); Ctrl+C to stop.")
            server.wait()
        return 0 if results and passed == len(results) else 1
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(10)


if __name__ == "__main__":
    sys.exit(main())
