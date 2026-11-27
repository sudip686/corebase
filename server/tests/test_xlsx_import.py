"""Excel (.xlsx) uploads: one workbook with a sheet per table imports exactly like the CSV files."""
import io
import sys
import zipfile
from pathlib import Path

from corebase.jobs import run_pending
from test_import_export_templates import upload

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "regression"))
import generate  # noqa: E402


def _project(api, name):
    p = api.post("/api/projects", {"name": name}).json
    aid = next(a for a in api.get("/api/config/activities").json["items"] if a["name"] == "Demo Drilling Program")["id"]
    api.post(f"/api/projects/{p['id']}/activities", {"activityId": aid})
    return p, aid


def _export(api, app, pid):
    ids = [h["id"] for h in api.get(f"/api/projects/{pid}/holes?size=100").json["items"]]
    j = api.post(f"/api/projects/{pid}/exports", {"holeIds": ids}).json
    run_pending(app)
    j = api.get(f"/api/jobs/{j['id']}").json
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/files/{j['outputFileId']}").data))
    return {n.split(" - ")[-1]: z.read(n) for n in z.namelist()}


def test_xlsx_import_matches_csv_import(api, app, tmp_path):
    out = generate.generate(holes=12, seed=5, prefix="XL", sample_prefix="XLS")
    csvs = [(n, out["files"][n].encode()) for n in generate.SHEETS]
    book = tmp_path / "Field data.xlsx"
    generate.write_xlsx({generate.SHEETS[k]: out["rows"][k] for k in generate.SHEETS}, book)

    p1, aid = _project(api, "From CSV")
    r = upload(api, p1["id"], aid, csvs)
    run_pending(app)
    assert api.get(f"/api/jobs/{r.json['id']}").json["status"] == "succeeded"

    p2, _ = _project(api, "From Excel")
    pv = api.c.post(f"/api/projects/{p2['id']}/imports/preview", headers={"Authorization": f"Bearer {api.token}"},
                    data={"activityId": aid, "files": [(io.BytesIO(book.read_bytes()), book.name)]},
                    content_type="multipart/form-data").json
    assert [f["name"] for f in pv["files"]] == [f"Field data - {s}.csv" for s in generate.SHEETS.values()]
    assert all(f["mapping"]["target"] != "skip" and not f["error"] for f in pv["files"])
    r = upload(api, p2["id"], aid, [(book.name, book.read_bytes())])
    run_pending(app)
    j = api.get(f"/api/jobs/{r.json['id']}").json
    assert j["status"] == "succeeded", j

    a, b = _export(api, app, p1["id"]), _export(api, app, p2["id"])
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == b[k], k   # byte-identical exports: numbers, dates and text survived Excel


def test_xlsx_rejects_junk_and_bad_types(api, app):
    p, aid = _project(api, "Junk")
    r = upload(api, p["id"], aid, [("broken.xlsx", b"not a zip")])
    assert r.status_code == 422 and "not a readable Excel file" in str(r.json)
    r = upload(api, p["id"], aid, [("notes.txt", b"a,b")])
    assert r.status_code == 422 and ".xlsx" in str(r.json)
