"""In-process background jobs (ADR-017): CSV import and drill-hole export.

A daemon thread polls the `jobs` table. A job is claimed with a conditional UPDATE so only
one runner executes it; an import commits in one transaction, so a restart mid-job simply
re-runs it without duplicates (E09-S08/S09).
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import logging
import re
import threading
import time
import traceback
import zipfile
from datetime import datetime, timedelta, timezone

from .db import Session, blob, dumps, loads, new_id, now
from .domain import validation as V
from .services import activity_bundle, emit, list_values_map, rows_for

log = logging.getLogger("corebase.jobs")
MAX_ATTEMPTS = 3


# ---------------------------------------------------------------- naming helpers
def stamp(dt: datetime | None = None) -> str:
    """yyyyMMdd h-mm-ss AM/PM (reference job name format)."""
    dt = dt or datetime.now()
    hour = dt.hour % 12 or 12
    return f"{dt:%Y%m%d} {hour}-{dt:%M-%S} {'AM' if dt.hour < 12 else 'PM'}"


IMPORT_FAILED = "Import failed due to validation errors. Please download the import log to see the errors."  # OBS-071


def job_name(project_name: str, kind: str, activity_name: str | None = None) -> str:
    # OBS-006: imports are named "{Project} - {Activity} Drill hole import"
    return f"{project_name} - {activity_name or stamp()} Drill hole {kind}"


def store_file(db: Session, filename: str, data: bytes, mime: str, user_id: str | None) -> str:
    fid = new_id()
    db.insert("files", {"id": fid, "hole_id": None, "field_id": None, "filename": filename, "mime": mime,
                        "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "data": data,
                        "expired": 0, "created_by": user_id, "created_at": now()})
    return fid


# ---------------------------------------------------------------- runner
def start_runner(app) -> None:
    def loop():
        db = app.extensions["db"]
        s = Session(db)
        try:
            s.execute("UPDATE jobs SET status = 'queued' WHERE status = 'running' AND attempts < ?", [MAX_ATTEMPTS])
            s.execute("UPDATE jobs SET status = 'failed', error_summary = 'Stopped after repeated restarts.' "
                      "WHERE status = 'running' AND attempts >= ?", [MAX_ATTEMPTS])
            s.commit()
        finally:
            s.close()
        while True:
            try:
                if not run_pending(app):
                    time.sleep(1.0)
            except Exception:  # pragma: no cover - keep the thread alive
                log.exception("job runner loop failed")
                time.sleep(5)

    t = threading.Thread(target=loop, name="corebase-jobs", daemon=True)
    t.start()


def run_pending(app) -> bool:
    """Run one queued job if there is one. Returns True if a job ran."""
    db = app.extensions["db"]
    s = Session(db)
    try:
        expire_files(s)
        s.commit()
        job = s.one("SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1")
        if not job:
            return False
        claimed = s.execute("UPDATE jobs SET status = 'running', started_at = ?, attempts = attempts + 1 "
                            "WHERE id = ? AND status = 'queued'", [now(), job["id"]])
        s.commit()
        if claimed != 1:
            return True
        job = s.one("SELECT * FROM jobs WHERE id = ?", [job["id"]])
    finally:
        s.close()

    work = Session(db)
    try:
        handler = HANDLERS[job["type"]]
        with app.app_context():
            handler(work, job, app.config)
        work.commit()
    except Exception as e:  # job failed: roll back its work, record failure separately
        work.rollback()
        log.warning("job %s failed: %s", job["id"], e)
        fail = Session(db)
        try:
            summary = getattr(e, "summary", None) or f"Unexpected error: {e}"
            upd = {"status": "failed", "error_summary": summary, "finished_at": now(), "progress": 100}
            log_csv = getattr(e, "log_csv", None)
            if log_csv is None and not isinstance(e, JobError):
                log_csv = "message\r\n" + traceback.format_exc().splitlines()[-1] + "\r\n"
            if log_csv:
                upd["log_file_id"] = store_file(fail, f"{job['name']} log.csv", log_csv.encode("utf-8"),
                                                "text/csv", job["created_by"])
            fail.update("jobs", job["id"], upd)
            user = fail.one("SELECT * FROM users WHERE id = ?", [job["created_by"]])
            emit(fail, user, "job_failed", f"{job['name']} failed", project_id=job["project_id"], job_id=job["id"])
            fail.commit()
        finally:
            fail.close()
    finally:
        work.close()
    return True


def expire_files(s: Session) -> None:
    for j in s.all("SELECT id, output_file_id FROM jobs WHERE expires_at IS NOT NULL AND expires_at < ? "
                   "AND status = 'succeeded'", [now()]):
        if j["output_file_id"]:
            s.execute("UPDATE files SET expired = 1, data = NULL WHERE id = ? AND expired = 0", [j["output_file_id"]])
        s.execute("UPDATE jobs SET status = 'expired' WHERE id = ?", [j["id"]])


class JobError(Exception):
    def __init__(self, summary: str, log_csv: str | None = None):
        super().__init__(summary)
        self.summary = summary
        self.log_csv = log_csv


# ---------------------------------------------------------------- CSV helpers
def norm(name: str) -> str:
    n = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    return re.sub(r"(m|ft)$", "", n) if re.search(r"[_ ](m|ft)$", (name or "").lower()) else n


COORD_DEFS = [{"id": "x", "name": "Easting", "type": "numeric", "aliases": {"easting", "east", "x", "longitude", "lon", "long"}},
              {"id": "y", "name": "Northing", "type": "numeric", "aliases": {"northing", "north", "y", "latitude", "lat"}},
              {"id": "z", "name": "Elevation", "type": "numeric", "aliases": {"elevation", "elev", "z", "rl", "collarrl"}},
              {"id": "grid", "name": "Grid", "type": "text", "aliases": {"grid", "crs", "epsg", "datum"}}]
HOLE_KEYS = {"holeid", "hole", "holenumber", "holeno", "bhid"}
FROM_KEYS = {"from", "depthfrom", "fromdepth", "depth"}
TO_KEYS = {"to", "depthto", "todepth"}


XLSX_MAX_SHEETS = 20
XLSX_MAX_ROWS = 200_000
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell_text(v) -> str:
    import datetime as _dt
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, _dt.datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0) else v.isoformat(sep=" ")
    if isinstance(v, (_dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return ""
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    return str(v).strip()


def xlsx_sheets(data: bytes) -> list[tuple[str, list[list[str]]]]:
    """Every non-empty worksheet of an .xlsx as rows of text (cached formula values, ISO dates)."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001 - corrupt / not a real xlsx
        raise ValueError(f"not a readable Excel file ({type(e).__name__})") from None
    out = []
    try:
        for ws in wb.worksheets[:XLSX_MAX_SHEETS]:
            rows = []
            for i, r in enumerate(ws.iter_rows(values_only=True)):
                if i >= XLSX_MAX_ROWS:
                    raise ValueError(f"sheet {ws.title} has more than {XLSX_MAX_ROWS} rows")
                rows.append([_cell_text(v) for v in r])
            while rows and not any(rows[-1]):
                rows.pop()
            if not rows:
                continue
            width = max(i + 1 for r in rows for i, v in enumerate(r) if v) if any(any(r) for r in rows) else 0
            out.append((ws.title, [(r + [""] * width)[:width] for r in rows]))
    finally:
        wb.close()
    return out


def expand_upload(filename: str, data: bytes) -> list[tuple[str, bytes]]:
    """A .csv stays as is; an .xlsx becomes one CSV per non-empty sheet named '<workbook> - <sheet>.csv'."""
    name = filename or "upload.csv"
    if not name.lower().endswith(".xlsx"):
        return [(name, data)]
    stem = name[:-5]
    sheets = xlsx_sheets(data)
    if not sheets:
        raise ValueError("the workbook has no data")
    return [(f"{stem} - {title}.csv" if len(sheets) > 1 else f"{stem}.csv", write_csv(rows)) for title, rows in sheets]


def read_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim)]


def safe_cell(v):
    """Neutralise spreadsheet formulas in text (CSV/XLSX injection): '=cmd' → \'=cmd. Numbers untouched."""
    if isinstance(v, str) and v and (v[0] in "=@\t\r" or (v[0] in "+-" and not re.fullmatch(r"[+-]?\d+(\.\d+)?([eE][+-]?\d+)?", v))):
        return "'" + v
    return v


ENCODINGS = {"utf-8": "utf-8", "utf-8-bom": "utf-8-sig", "utf-16": "utf-16", "windows-1252": "cp1252"}
QUOTINGS = ("all", "nonnumeric", "minimal")   # C11: no "none" — unquoted text with commas isn't valid CSV


def _is_num(v) -> bool:
    return bool(re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", str(v)))


def write_csv(rows: list[list], quoting: str = "minimal", encoding: str = "utf-8-bom", lossy: list | None = None) -> bytes:
    """CRLF CSV. quoting: all | nonnumeric (text quoted, numbers bare) | minimal (special characters
    only). encoding: utf-8 (no BOM, export default) | utf-8-bom | utf-16 | windows-1252.
    C10: characters the encoding can't hold become "?" and are reported through `lossy`."""
    buf = io.StringIO()
    cells = [[safe_cell(v) for v in r] for r in rows]
    if quoting == "nonnumeric":
        def q(v):
            v = "" if v is None else str(v)
            return v if v == "" or _is_num(v) else '"' + v.replace('"', '""') + '"'
        buf.write("".join(",".join(q(v) for v in r) + "\r\n" for r in cells))
    else:
        w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_ALL if quoting == "all" else csv.QUOTE_MINIMAL)
        w.writerows(cells)
    text, enc = buf.getvalue(), ENCODINGS.get(encoding, "utf-8-sig")
    try:
        return text.encode(enc)
    except UnicodeEncodeError:
        if lossy is not None:
            lossy.append(1)
        return text.encode(enc, errors="replace")


def _xlsx_row(ws, r: list) -> None:
    """C9: numbers are stored as numbers (not text); text that looks like a formula is stored as literal text."""
    vals = []
    for v in r:
        if isinstance(v, str) and _is_num(v) and not re.match(r"[+-]?0\d", v) and len(v) < 16:
            v = float(v) if re.search(r"[.eE]", v) else int(v)
        vals.append(v)
    ws.append(vals)
    for c in ws[ws.max_row] if vals else []:
        if isinstance(c.value, str) and c.value[:1] == "=":
            c.data_type = "s"


# ---------------------------------------------------------------- import
def plan_file(head: list[str], fmap: dict, header_fields: list, tables: list) -> dict:
    """Decide where one CSV goes and how its columns map. `fmap` (from the mapping UI) may set
    target ('header' | table id | 'skip'), holeColumn/fromColumn/toColumn and columns {csv: def id or ''}."""
    keys = [norm(h) for h in head]
    idx = lambda name: head.index(name) if name in head else None  # noqa: E731
    out = {"target": None, "table": None, "hole_idx": None, "from_idx": None, "to_idx": None,
           "colmap": {}, "unmapped": [], "error": None}
    out["hole_idx"] = idx(fmap.get("holeColumn")) if fmap.get("holeColumn") else \
        next((i for i, k in enumerate(keys) if k in HOLE_KEYS), None)
    out["from_idx"] = idx(fmap.get("fromColumn")) if fmap.get("fromColumn") else \
        next((i for i, k in enumerate(keys) if k in FROM_KEYS), None)
    out["to_idx"] = idx(fmap.get("toColumn")) if fmap.get("toColumn") else \
        next((i for i, k in enumerate(keys) if k in TO_KEYS), None)
    coord_hits = sum(1 for k in keys for d in COORD_DEFS[:2] if k in d["aliases"])
    target = fmap.get("target") or ("table" if out["from_idx"] is not None else "coordinates" if coord_hits == 2 else "header")
    out["target"] = target
    if target == "skip":
        return out
    if out["hole_idx"] is None:
        out["error"] = ("NO_HOLE_COLUMN", "No HoleID column found")
        return out
    if target == "header":
        defs = header_fields
    elif target == "coordinates":
        defs = COORD_DEFS
    else:
        table = next((t for t in tables if t["id"] == target), None) if target != "table" else None
        if table is None:
            def score(t):
                names = {norm(c["name"]) for c in t["columns"]}
                return sum(1 for k in keys if k in names), t["rule_type"] == "interval"
            cands = [t for t in tables if t["rule_type"] != "data"]
            table = max(cands, key=score) if cands else None
        if table is None:
            out["error"] = ("NO_TABLE", "No matching table in this activity")
            return out
        out["table"], out["target"], defs = table, table["id"], table["columns"]
    by_name = {norm(d["name"]): d for d in defs}
    for d in defs:
        for a in d.get("aliases", ()):
            by_name.setdefault(a, d)
    skip = {out["hole_idx"]} | ({out["from_idx"], out["to_idx"]} if target not in ("header", "coordinates") else set())
    explicit = fmap.get("columns") or {}
    for i, h in enumerate(head):
        if i in skip:
            continue
        if h in explicit:
            d = next((x for x in defs if x["id"] == explicit[h]), None)
        else:
            d = by_name.get(norm(h))
        if d and d["type"] != "file":
            out["colmap"][i] = d
        else:
            out["unmapped"].append(h)
    return out


def run_import(db: Session, job: dict, cfg: dict) -> None:
    p = loads(job["params"], {})
    user = db.one("SELECT * FROM users WHERE id = ?", [job["created_by"]])
    project = db.one("SELECT * FROM projects WHERE id = ?", [job["project_id"]])
    from .services import visible_bundle
    bundle = visible_bundle(db, p["activityId"], user)
    bundle["tables"] = [t for t in bundle["tables"] if t.get("access") == "rw"]  # read-only tables can't be imported into
    activity = db.one("SELECT * FROM activities WHERE id = ?", [p["activityId"]])
    header_fields = bundle["header"]["fields"]
    tables = bundle["tables"]
    lv = list_values_map(db, active_only=True)
    mapping = p.get("mapping") or {}
    problems: list[list] = []
    warnings: list[list] = []
    header_rows: dict[str, dict] = {}          # hole -> {field_id: value}
    coord_rows: dict[str, dict] = {}           # hole -> {x, y, z, grid}
    grids = {**{r["name"].lower(): r for r in db.all("SELECT * FROM grids")},
             **{(r["code"] or "").lower(): r for r in db.all("SELECT * FROM grids") if r["code"]}}
    table_rows: dict[tuple[str, str], list] = {}  # (hole, table_id) -> [(line, from, to, vals, file)]

    list_names = {r["id"]: r["name"] for r in db.all("SELECT id, name FROM lists")}

    def problem(file, line, hole, col, value, rule, msg):
        # import log wording (AT-POC-05 fixture): rule ids + messages as the log spec defines them
        if rule == "TYPE_NUMERIC":
            msg = "Value must be a number"
        elif rule == "TO_LE_FROM":
            rule, msg = "BR-INT-01", "To must be greater than From"
        problems.append([file, line, hole, col, value, rule, "block", msg])

    for fid in p["fileIds"]:
        f = db.one("SELECT filename, data FROM files WHERE id = ?", [fid])
        name = f["filename"]
        rows = read_csv(blob(f["data"]))
        if not rows:
            problem(name, 1, "", "", "", "EMPTY", "File is empty")
            continue
        head = [h.strip() for h in rows[0]]
        dups = sorted({h for h in head if h and [x.lower() for x in head].count(h.lower()) > 1})
        if dups:
            problem(name, 1, "", ", ".join(dups), "", "DUPLICATE_COLUMN", f"Column {dups[0]} appears more than once")
            continue
        plan = plan_file(head, mapping.get(name, {}), header_fields, tables)
        if plan["error"]:
            problem(name, 1, "", "", "", plan["error"][0], plan["error"][1])
            continue
        if plan["target"] == "skip":
            continue
        target, table = plan["target"], plan["table"]
        hole_idx, from_idx, to_idx, colmap = plan["hole_idx"], plan["from_idx"], plan["to_idx"], plan["colmap"]
        for h in plan["unmapped"]:
            warnings.append([name, 1, "", h, "", "UNMAPPED", "warning", f"Column {h} was not imported"])
        seen_header: set[str] = set()
        for ln, r in enumerate(rows[1:], start=2):
            if not any(c.strip() for c in r):
                continue
            r = r + [""] * (len(head) - len(r))
            hole = r[hole_idx].strip()
            if not hole:
                problem(name, ln, "", head[hole_idx], "", "REQUIRED", "HoleID is required")
                continue
            vals = {}
            if target == "coordinates":
                c = {d["id"]: r[i].strip() for i, d in colmap.items()}
                gname = (c.get("grid") or p.get("gridName") or "WGS 84").lower()
                gr = grids.get(gname)
                if not gr:
                    problem(name, ln, hole, "Grid", c.get("grid", ""), "UNKNOWN_GRID", f"{c.get('grid')} is not a grid in Site Settings")
                    continue
                from .api.coordinates import check_coords
                for iss in check_coords(gr, c.get("x"), c.get("y"), c.get("z")):
                    col = next((head[i] for i, d in colmap.items() if d["id"] == iss["field"]), iss["field"])
                    problem(name, ln, hole, col, c.get(iss["field"], ""), iss["code"], iss["message"])
                if hole in coord_rows:
                    problem(name, ln, hole, head[hole_idx], hole, "DUPLICATE_HOLE", f"Hole {hole} appears more than once")
                coord_rows[hole] = {**c, "grid_id": gr["id"]}
                continue
            for i, d in colmap.items():
                raw = r[i].strip()
                for iss in V.validate_value({**d, "required": False}, raw, lv):
                    msg = iss.message
                    if iss.code == "LIST_VALUE_UNKNOWN":
                        msg = f"{raw} is not a value in list {list_names.get(d.get('list_id'), d['name'])}"
                        close = difflib.get_close_matches(raw, sorted(lv.get(d.get("list_id"), set())), n=1, cutoff=0.5) or \
                            [v for v in lv.get(d.get("list_id"), set()) if v.lower() == raw.lower()]
                        if close:
                            msg += f" (did you mean {close[0]}?)"
                    problem(name, ln, hole, head[i], raw, iss.code, msg)
                cv = V.coerce_value(d, raw)
                if cv is not None:
                    vals[d["id"]] = cv
            if target == "header":
                if hole in seen_header:
                    problem(name, ln, hole, head[hole_idx], hole, "DUPLICATE_HOLE", f"Hole {hole} appears more than once")
                seen_header.add(hole)
                header_rows.setdefault(hole, {}).update(vals)
            else:
                frm = r[from_idx].strip() if from_idx is not None else ""
                to = r[to_idx].strip() if to_idx is not None else ""
                table_rows.setdefault((hole, table["id"]), []).append((ln, frm, to, vals, name, head))

    # interval rules per hole/table, reported against file line numbers
    tdefs = {t["id"]: t for t in tables}
    for (hole, tid), items in table_rows.items():
        t = tdefs[tid]
        rin = [V.RowIn(str(ln), frm, to, {}) for ln, frm, to, *_ in items]
        res = V.validate_rows({**t, "columns": []}, rin, lv)
        for ln, frm, to, vals, fname, head in items:
            for iss in res.get(str(ln), []):
                col = next((h for h in head if norm(h) in (FROM_KEYS if iss.field == "from" else TO_KEYS)), iss.field)
                val = frm if iss.field == "from" else to
                if iss.code in ("GAP", "OVERLAP", "DUPLICATE") and iss.severity != V.BLOCK:
                    # gaps/overlaps under the 'error' policy are warnings in the log; data still imports
                    warnings.append([fname, ln, hole, col, val, iss.rule_id or iss.code, "warning", iss.message])
                    continue
                problem(fname, ln, hole, col, val, iss.code, iss.message)

    log_head = ["file", "line", "hole", "column", "value", "rule_id", "severity", "message"]
    if problems:
        problems.sort(key=lambda x: (str(x[0]), int(x[1] or 0)))  # log in file/line order
        raise JobError(IMPORT_FAILED,
                       write_csv([log_head] + problems + warnings).decode("utf-8-sig"))

    # commit (single transaction)
    created = 0
    holes_touched = set(header_rows) | set(coord_rows) | {h for h, _ in table_rows}
    t = now()
    hole_ids = {}
    for number in sorted(holes_touched):
        h = db.one("SELECT * FROM holes WHERE project_id = ? AND activity_id = ? AND LOWER(hole_number) = ?",
                   [project["id"], activity["id"], number.strip().lower()])  # BR-HOLE-01: case-insensitive
        if h is None:
            h = {"id": new_id(), "project_id": project["id"], "activity_id": activity["id"], "hole_number": number,
                 "status": "new", "state": "active", "header_values": dumps(header_rows.get(number, {})),
                 "version": 1, "created_by": user["id"], "created_at": t, "updated_by": user["id"], "updated_at": t}
            db.insert("holes", h)
            created += 1
        else:
            if p.get("existing") == "create_only":
                raise JobError(f"Hole {number} already exists. Nothing was imported.",
                               write_csv([log_head, ["", "", number, "", "", "EXISTS", "block",
                                                     f"Hole {number} already exists"]]).decode("utf-8-sig"))
            if h.get("assigned_to") and h["assigned_to"] != user["id"] and not user["is_admin"]:
                raise JobError(f"Hole {number} is assigned to someone else. Nothing was imported.",
                               write_csv([log_head, ["", "", number, "", "", "ASSIGNED", "block",
                                                     f"Hole {number} is assigned to another user"]]).decode("utf-8-sig"))
            if h["state"] != "active":
                raise JobError(f"Hole {number} is {h['state']} and cannot be changed by import.",
                               write_csv([log_head, ["", "", number, "", "", "LOCKED", "block",
                                                     f"Hole {number} is {h['state']}"]]).decode("utf-8-sig"))
            vals = loads(h["header_values"], {})
            vals.update(header_rows.get(number, {}))
            db.update("holes", h["id"], {"header_values": dumps(vals), "version": h["version"] + 1,
                                         "updated_by": user["id"], "updated_at": t})
        hole_ids[number] = h["id"]
    from .api.coordinates import save_coords
    for number, c in coord_rows.items():
        save_coords(db, user, hole_ids[number], c["grid_id"], c.get("x"), c.get("y"), c.get("z"))
    row_lines: dict[str, tuple] = {}   # new row id -> (file, line, hole)
    for (number, tid), items in table_rows.items():
        hid = hole_ids[number]
        db.execute("DELETE FROM table_rows WHERE hole_id = ? AND table_id = ?", [hid, tid])  # replace (POC)
        for ln, frm, to, vals, fname, _head in items:
            rid = new_id()
            row_lines[rid] = (fname, ln, number)
            db.insert("table_rows", {"id": rid, "hole_id": hid, "table_id": tid,
                                     "depth_from": V.fmt(V.to_decimal(frm)) if frm else None,
                                     "depth_to": V.fmt(V.to_decimal(to)) if to else None, "vals": dumps(vals),
                                     "version": 1, "created_by": user["id"], "created_at": t,
                                     "updated_by": user["id"], "updated_at": t})
    # BR-IMP-04: imports use the same validation as entry in the grid — Block rules, the 'reject'
    # overlap policy and project-unique sample numbers stop the import (nothing is committed).
    from .services import evaluate_table
    late: list[list] = []
    for (number, tid) in table_rows:
        _, issues = evaluate_table(db, hole_ids[number], tdefs[tid])
        for rid, lst in issues.items():
            for iss in lst:
                if iss.severity == V.BLOCK and rid in row_lines:
                    f, ln, hn = row_lines[rid]
                    late.append([f, ln, hn, iss.field or "", "", iss.code, "block", iss.message])
    late += _duplicate_samples(db, project["id"], tables, row_lines)
    if late:
        raise JobError(IMPORT_FAILED,
                       write_csv([log_head] + late).decode("utf-8-sig"))
    upd = {"status": "succeeded", "progress": 100, "finished_at": now(),
           "error_summary": f"Imported {len(holes_touched)} holes ({created} new)."}
    if warnings:
        upd["log_file_id"] = store_file(db, f"{job['name']} log.csv", write_csv([log_head] + warnings, encoding="utf-8"),
                                        "text/csv", user["id"])
    db.update("jobs", job["id"], upd)
    emit(db, user, "imported", f"Imported drill holes into activity {activity['name']}",
         project_id=project["id"], job_id=job["id"])
    emit(db, user, "job_finished", f"Data import finished ({job['name']})", project_id=project["id"], job_id=job["id"])


def _duplicate_samples(db: Session, project_id: str, tables: list[dict], row_lines: dict) -> list[list]:
    """Sample numbers must be unique within a project (same rule as the grid)."""
    out = []
    for t in tables:
        if t.get("special_type") != "samples":
            continue
        from .api.sampling import _sample_columns
        col = _sample_columns(t)["id"]
        if not col:
            continue
        seen: dict[str, list] = {}
        for r in db.all("SELECT r.id, r.vals, h.hole_number FROM table_rows r JOIN holes h ON h.id = r.hole_id "
                        "WHERE h.project_id = ? AND r.table_id = ?", [project_id, t["id"]]):
            sid = str(loads(r["vals"], {}).get(col) or "").strip()
            if sid:
                seen.setdefault(sid, []).append(r)
        for sid, rows in seen.items():
            if len(rows) < 2:
                continue
            for r in rows:
                if r["id"] in row_lines:
                    f, ln, hn = row_lines[r["id"]]
                    other = next(x for x in rows if x["id"] != r["id"])
                    out.append([f, ln, hn, "Sample Number", sid, "DUPLICATE_SAMPLE", "block",
                                f"Sample number {sid} is already used in {other['hole_number']}."])
    return out


# ---------------------------------------------------------------- export
def _fmt_value(d: dict, v, date_format: str) -> str:
    if v is None:
        return ""
    if d.get("type") == "checkbox":
        return "TRUE" if v else "FALSE"
    if d.get("type") == "date" and date_format in ("mdy", "dmy") and isinstance(v, str) and len(v) == 10:
        y, m, dd = v.split("-")
        return f"{m}/{dd}/{y}" if date_format == "mdy" else f"{dd}/{m}/{y}"
    return str(v)


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", s).strip() or "export"


def run_export(db: Session, job: dict, cfg: dict) -> None:
    """Export Options (OBS-069) / template export (OBS-024): one ZIP with a CSV and/or an Excel
    workbook per activity, optional files/ folder for hole and child-table files."""
    p = loads(job["params"], {})
    user = db.one("SELECT * FROM users WHERE id = ?", [job["created_by"]])
    o = {"quoting": p.get("quoting", "minimal"), "dateFormat": p.get("dateFormat", "mdy"),
         "encoding": p.get("encoding", "utf-8"), "destinations": p.get("destinations") or ["csv"],
         "grid": p.get("grid") or "default", "includeSystemFields": bool(p.get("includeSystemFields", False)),
         "includeId": bool(p.get("includeId")), "includeFiles": bool(p.get("includeFiles")),
         "includeChildFiles": bool(p.get("includeChildFiles")), "includeMetadata": bool(p.get("includeMetadata"))}
    tpl = p.get("template")
    if tpl:
        o.update({k: v for k, v in tpl.items() if k != "files" and v is not None})
    holes = [h for h in (db.one("SELECT * FROM holes WHERE id = ?", [i]) for i in p["holeIds"]) if h]
    if not holes:
        raise JobError("None of the selected holes exist any more.")
    by_activity: dict[str, list] = {}
    for h in holes:
        by_activity.setdefault(h["activity_id"], []).append(h)
    names: dict[str, str] = {}
    def uname(uid):
        if uid not in names:
            from .services import user_name
            names[uid] = user_name(db, uid) if uid else ""
        return names[uid]
    o["uname"] = uname
    zbuf = io.BytesIO()
    skipped_grid, lossy = 0, []
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
        from .services import visible_bundle
        for aid, hs in by_activity.items():
            b = visible_bundle(db, aid, user)
            hs = sorted(hs, key=lambda x: x["hole_number"])
            aname = safe_name(b["activity"]["name"])
            specs = (tpl or {}).get("files") or [{"name": f"{aname} - {b['header']['name'] or 'Header'}", "source": "header"}] + \
                [{"name": f"{aname} - Coordinates", "source": "coordinates"}] + \
                [{"name": f"{aname} - {t['name']}", "source": t["id"]} for t in b["tables"]]
            sheets = []
            for spec in specs:
                body = _export_file(db, b, hs, spec, o)
                if body is None:
                    continue
                skipped_grid += body.pop() if spec["source"] == "coordinates" else 0
                if "csv" in o["destinations"]:
                    z.writestr(f"{safe_name(spec['name'])}.csv", write_csv(body, o["quoting"], o["encoding"], lossy))
                sheets.append((spec["name"], body))
            if "xlsx" in o["destinations"] and sheets:
                from openpyxl import Workbook
                wb = Workbook()
                wb.remove(wb.active)
                used: set[str] = set()
                for nm, body in sheets:
                    title = re.sub(r"[\\/*?:\[\]]", "_", nm)[:31] or "Sheet"
                    while title in used:
                        title = title[:28] + f"_{len(used)}"
                    used.add(title)
                    ws = wb.create_sheet(title)
                    for r in body:
                        _xlsx_row(ws, r)
                xb = io.BytesIO()
                wb.save(xb)
                z.writestr(f"{aname}.xlsx", xb.getvalue())
            field_kind = {f["id"]: "header" for f in b["header"]["fields"]}
            for t in b["tables"]:
                field_kind.update({c["id"]: "table" for c in t["columns"]})
            if o["includeFiles"] or o["includeChildFiles"]:
                for h in hs:
                    for f in db.all("SELECT filename, field_id, data FROM files WHERE hole_id = ? AND expired = 0", [h["id"]]):
                        kind = field_kind.get(f["field_id"] or "", "header")
                        if f["data"] is None or (kind == "table" and not o["includeChildFiles"]) or \
                                (kind == "header" and not o["includeFiles"]):
                            continue
                        z.writestr(f"files/{safe_name(h['hole_number'])}/{safe_name(f['filename'])}", blob(f["data"]))
    data = zbuf.getvalue()
    fid = store_file(db, f"{safe_name(job['name'])}.zip", data, "application/zip", user["id"])
    expires = (datetime.now(timezone.utc) + timedelta(days=cfg.get("EXPORT_TTL_DAYS", 3))).isoformat(timespec="milliseconds")
    note = f" {skipped_grid} hole(s) have coordinates in another grid; their coordinates were left blank." if skipped_grid else ""
    if lossy:
        note += f" Some characters can't be written in {o['encoding']} and were replaced with “?”; use UTF-8 to keep them."
    db.update("jobs", job["id"], {"status": "succeeded", "progress": 100, "finished_at": now(),
                                  "output_file_id": fid, "expires_at": expires,
                                  "error_summary": f"Exported {len(holes)} holes.{note}"})
    emit(db, user, "exported", f"Data export finished ({job['name']})", project_id=job["project_id"], job_id=job["id"])


RESULTS_TOKEN = "<sample_result_columns>"


def _export_file(db: Session, b: dict, holes: list, spec: dict, o: dict) -> list[list] | None:
    """One output file: header fields, coordinates or one table. A template file may restrict/order
    columns (spec['columns']; allColumns=False keeps an empty selection empty) and rename them
    (spec['labels']: {'hole'|'from'|'to'|'depth'|<column id>: label})."""
    date_format = o["dateFormat"]
    labels = spec.get("labels") or {}
    lab = lambda key, default: labels.get(key) or default  # noqa: E731
    def pick(defs):
        want = spec.get("columns") or []
        if spec.get("allColumns", not want):
            return defs
        by = {d["id"]: d for d in defs}
        return [by[c] for c in want if c in by]
    def meta_head():
        return ["Created By", "Created On", "Modified By", "Modified On"] if o["includeMetadata"] else []
    def meta(r):
        u = o["uname"]
        return [u(r.get("created_by")), r.get("created_at") or "", u(r.get("updated_by")), r.get("updated_at") or ""] \
            if o["includeMetadata"] else []
    if spec["source"] == "header":
        fields = pick([f for f in b["header"]["fields"]])
        # C13: one default (off) for API, modal and templates; "Include metadata" adds Status/State (file-formats spec)
        sysf = o["includeSystemFields"] or o["includeMetadata"]
        rows = [(["ID"] if o["includeId"] else []) + [lab("hole", "Hole Number")] + (["Status", "State"] if sysf else []) +
                [lab(f["id"], f["name"]) for f in fields] + meta_head()]
        from .services import computed_header
        for h in holes:
            hv = computed_header(db, h, b["header"])[0]
            rows.append((["" + h["id"]] if o["includeId"] else []) + [h["hole_number"]] +
                        ([h["status"], h["state"]] if sysf else []) +
                        [_fmt_value(f, hv.get(f["id"]), date_format) for f in fields] + meta(h))
        return rows
    if spec["source"] == "coordinates":
        from .api.coordinates import coords_of
        rows = [[lab("hole", "Hole Number"), lab("grid", "Grid"), lab("x", "Easting"), lab("y", "Northing"), lab("z", "Elevation")]]
        other = 0
        for h in holes:
            c = coords_of(db, h["id"])
            g_ = (c or {}).get("grid") or {}
            if c and o["grid"] not in ("default", "", None) and g_.get("id") != o["grid"]:
                other += 1  # [PROP] no grid transformation in the POC: coordinates in another grid stay blank
                gr = db.one("SELECT name FROM grids WHERE id = ?", [o["grid"]])
                rows.append([h["hole_number"], gr["name"] if gr else "", "", "", ""])
                continue
            rows.append([h["hole_number"], g_.get("name", ""), *((c[k] or "") if c else "" for k in ("x", "y", "z"))])
        rows.append(other)  # popped by the caller
        return rows
    t = next((x for x in b["tables"] if x["id"] == spec["source"]), None)
    if t is None:
        return None
    # OBS-024: merged "{Table}.{Column}" columns (another interval table's value at this row's mid-depth)
    # and the <sample_result_columns> placeholder (one column per analyte, released/current results by sample ID)
    tbl_by = {x["id"]: x for x in b["tables"]}
    extras = []
    for tok in spec.get("columns") or []:
        if tok == RESULTS_TOKEN and t["special_type"] == "samples":
            extras.append(("results", None, None))
        elif "." in tok:
            tid, cid = tok.split(".", 1)
            src = tbl_by.get(tid)
            col = next((c for c in (src or {}).get("columns", []) if c["id"] == cid), None)
            if src and col and src["id"] != t["id"] and src["rule_type"] == "interval":
                extras.append(("merge", src, col))
    cols = pick(t["columns"])
    analytes = db.all("SELECT id, code, unit FROM analytes ORDER BY code") if any(e[0] == "results" for e in extras) else []
    sid_col = None
    if analytes:
        from .api.sampling import _sample_columns
        sid_col = _sample_columns(t)["id"]
    xhead = []
    for kind, src, col in extras:
        xhead += [f"{a['code']}_{a['unit']}" for a in analytes] if kind == "results" else [lab(f"{src['id']}.{col['id']}", f"{src['name']}.{col['name']}")]
    head = (["ID"] if o["includeId"] else []) + [lab("hole", "Hole Number")] + \
        ([lab("from", "From"), lab("to", "To")] if t["rule_type"] == "interval" else
         [lab("depth", "Depth")] if t["rule_type"] == "depth" else []) + [lab(c["id"], c["name"]) for c in cols] + xhead + meta_head()
    out = [head]
    for h in holes:
        from .services import evaluate_table
        calc = {x.id: x.vals for x in evaluate_table(db, h["id"], t)[0]}
        others = {src["id"]: rows_for(db, h["id"], src["id"]) for kind, src, _ in extras if kind == "merge"}
        res: dict = {}
        if analytes:
            for x in db.all("SELECT r.sample_id, r.analyte_id, r.value FROM results r JOIN dispatch_samples s "
                            "ON s.dispatch_id = r.dispatch_id AND s.sample_id = r.sample_id WHERE s.hole_id = ? AND r.is_current = 1",
                            [h["id"]]):
                res[(x["sample_id"], x["analyte_id"])] = x["value"]
        for r in rows_for(db, h["id"], t["id"]):
            rv = calc.get(r["id"], loads(r["vals"], {}))
            depth = ([r["depth_from"] or "", r["depth_to"] or ""] if t["rule_type"] == "interval" else
                     [r["depth_from"] or ""] if t["rule_type"] == "depth" else [])
            xv = []
            for kind, src, col in extras:
                if kind == "results":
                    sid = rv.get(sid_col) if sid_col else None
                    xv += [res.get((sid, a["id"]), "") if sid else "" for a in analytes]
                    continue
                try:
                    mid = (V.to_decimal(r["depth_from"]) + V.to_decimal(r["depth_to"] if t["rule_type"] == "interval" else r["depth_from"])) / 2
                except (TypeError, ValueError):
                    mid = None
                hit = None
                for o_ in others[src["id"]] if mid is not None else []:
                    try:
                        if V.to_decimal(o_["depth_from"]) <= mid < V.to_decimal(o_["depth_to"]):
                            hit = o_
                            break
                    except (TypeError, ValueError):
                        continue
                xv.append(_fmt_value(col, loads(hit["vals"], {}).get(col["id"]), date_format) if hit else "")
            out.append((([r["id"]]) if o["includeId"] else []) + [h["hole_number"]] + depth +
                       [_fmt_value(c, rv.get(c["id"]), date_format) for c in cols] + xv + meta(r))
    return out


def run_report_job(db: Session, job: dict, cfg: dict) -> None:
    from flask import g
    from .api.reports import run_report
    p = loads(job["params"], {})
    g.db, g.user = db, db.one("SELECT * FROM users WHERE id = ?", [job["created_by"]])
    r = db.one("SELECT * FROM reports WHERE id = ?", [p["reportId"]])
    if not r:
        raise JobError("The report no longer exists.")
    res = run_report(r)
    rows = [res["columns"]] + [["" if v is None else (("TRUE" if v else "FALSE") if isinstance(v, bool) else v) for v in line] for line in res["rows"]]
    if p.get("format") == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Report"[:31]
        for line in rows:
            out = []
            for v in line:
                try:
                    out.append(float(v) if isinstance(v, str) and v.strip() and v.replace(".", "", 1).lstrip("-").isdigit() else safe_cell(v))
                except ValueError:
                    out.append(v)
            ws.append(out)
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"
        buf = io.BytesIO()
        wb.save(buf)
        data, ext, mime = buf.getvalue(), "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        data, ext, mime = write_csv(rows), "csv", "text/csv"
    fid = store_file(db, f"{safe_name(job['name'])}.{ext}", data, mime, job["created_by"])
    expires = (datetime.now(timezone.utc) + timedelta(days=cfg.get("EXPORT_TTL_DAYS", 3))).isoformat(timespec="milliseconds")
    db.update("jobs", job["id"], {"status": "succeeded", "progress": 100, "finished_at": now(), "output_file_id": fid,
                                  "expires_at": expires, "error_summary": f"{res['total']} rows."})
    emit(db, g.user, "report", f"Report finished ({job['name']})", project_id=job["project_id"], job_id=job["id"])


HANDLERS = {"import": run_import, "export": run_export, "report": run_report_job}
