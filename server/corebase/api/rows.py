"""Interval/depth/data table rows: read, per-row save (batch), delete, Create Rows."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..db import dumps, loads, new_id, now
from ..domain import validation as V
from ..errors import ApiError
from ..security import login_required, require_hole
from ..services import history, list_values_map, rows_for, table_def, table_state

bp = Blueprint("rows", __name__)


def _table_for(hole: dict, table_id: str, level: str = "read") -> dict:
    from ..services import table_access
    a = g.db.one("SELECT table_ids FROM activities WHERE id = ?", [hole["activity_id"]])
    acc = table_access(g.db, g.user, table_id)
    if not a or table_id not in loads(a["table_ids"], []) or not acc:
        raise ApiError(404, "NOT_FOUND", "Table not found for this hole.")
    if level == "edit" and acc != "rw":
        raise ApiError(403, "READ_ONLY", "Your group has read-only access to this table.")
    return table_def(g.db, table_id)


def _gate(hole: dict) -> None:
    from .holes import check_assignment
    check_assignment(hole)
    if hole["state"] != "active":
        raise ApiError(423, "LOCKED", "Tables can only be edited when the hole is Active.")
    if hole["status"] != "in_progress":
        raise ApiError(409, "NOT_IN_PROGRESS", "Set the hole status to In Progress to edit tables.")


def _clean_vals(table: dict, raw: dict) -> dict:
    defs = {c["id"]: c for c in table["columns"] if not c.get("formula") and not c.get("read_only")}
    out = {}
    for cid, v in (raw or {}).items():
        if cid in defs:
            cv = V.coerce_value(defs[cid], v)
            if cv is not None:
                out[cid] = cv
    return out


def _merge_vals(table: dict, current: dict, raw) -> dict:
    """Merge sent values into the stored ones: a sent empty value clears the cell, unsent keys stay."""
    defs = {c["id"]: c for c in table["columns"] if not c.get("formula") and not c.get("read_only")}
    out = {k: v for k, v in current.items() if k in defs}
    for cid, v in (raw or {}).items():
        if cid in defs:
            cv = V.coerce_value(defs[cid], v)
            if cv is None:
                out.pop(cid, None)
            else:
                out[cid] = cv
    return out


def reject_hidden(defs: list[dict], old: dict, new: dict, db=None) -> None:
    """C17 / BR-LST-02: hidden list values stay valid where already stored, but can't be newly entered —
    the same rule import applies (active values only)."""
    db = db or g.db
    for d in defs:
        if d.get("type") != "list" or not d.get("list_id"):
            continue
        v = new.get(d["id"])
        if v in (None, "") or v == old.get(d["id"]):
            continue
        r = db.one("SELECT active FROM list_values WHERE list_id = ? AND value = ?", [d["list_id"], v])
        if r and not r["active"]:
            raise ApiError(422, "HIDDEN_VALUE", f"{v} is a hidden value of this list and can't be entered for new data.")


def enforce(hole: dict, table: dict, touched: list[str], db=None) -> None:
    """One gate for every write path (grid save, Create Rows, Copy, Merge, Split, Insert, Clone, Import):
    sample numbers unique in the project, and BLOCK issues (Block rules, overlap policy 'reject') reject
    the change with 422 — the request's transaction is rolled back."""
    if not touched:
        return
    db = db or g.db
    if table.get("special_type") == "samples":
        _check_sample_ids(hole, table, touched, db)
    from ..services import evaluate_table
    _, issues = evaluate_table(db, hole["id"], table)
    tset = set(touched)
    blocks = [i.as_dict() | {"rowId": rid} for rid in issues for i in issues[rid] if rid in tset and i.severity == V.BLOCK]
    if blocks:
        raise ApiError(422, "ROW_REJECTED", blocks[0]["message"], errors=blocks)


def _depth(v) -> str | None:
    if V.is_empty(v):
        return None
    try:
        return V.fmt(V.to_decimal(v))
    except ValueError:
        return str(v)


@bp.get("/holes/<hid>/tables/<tid>")
@login_required
def get_table(hid: str, tid: str):
    hole, _ = require_hole(hid)
    return jsonify(table_state(g.db, hid, _table_for(hole, tid)))


@bp.post("/holes/<hid>/tables/<tid>/rows/batch")
@login_required
def batch(hid: str, tid: str):
    """Body: {upserts:[{id?, from, to, values, version?}], deletes:[rowId]}.

    Rows with errors are saved and flagged (reference behaviour). Only BLOCK issues
    (overlap_policy == 'reject') reject the whole batch with 422.
    """
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid, "edit")
    d = request.get_json(silent=True) or {}
    existing = {r["id"]: r for r in rows_for(g.db, hid, tid)}
    touched: list[str] = []
    id_map: dict[str, str] = {}
    t = now()
    for rid in d.get("deletes") or []:
        if rid in existing:
            history(g.db, g.user, "row", rid, existing[rid], None)
            g.db.execute("DELETE FROM table_rows WHERE id = ?", [rid])
    for u in d.get("upserts") or []:
        rid = u.get("id")
        if rid is not None and not isinstance(rid, str):
            raise ApiError(422, "INVALID", "Row id must be text.")
        if rid in existing:
            cur = existing[rid]
            try:
                want = int(u["version"]) if u.get("version") is not None else cur["version"]
            except (TypeError, ValueError):
                raise ApiError(422, "INVALID", "version must be a number.") from None
            # patch semantics: keys that are not sent keep their stored value (API integrations)
            frm = _depth(u["from"]) if "from" in u else cur["depth_from"]
            to = _depth(u["to"]) if "to" in u else cur["depth_to"]
            vals = _merge_vals(table, loads(cur["vals"], {}), u.get("values")) if "values" in u else loads(cur["vals"], {})
            reject_hidden(table["columns"], loads(cur["vals"], {}), vals)
            if table["rule_type"] != "interval":
                to = None
            if table["rule_type"] == "data":
                frm = None
            upd = {"depth_from": frm, "depth_to": to, "vals": dumps(vals), "version": want + 1,
                   "updated_by": g.user["id"], "updated_at": t}
            sets = ", ".join(f"{c} = ?" for c in upd)
            n = g.db.execute(f"UPDATE table_rows SET {sets} WHERE id = ? AND version = ?", [*upd.values(), rid, want])
            if n != 1:  # someone saved in between (atomic optimistic concurrency)
                raise ApiError(409, "VERSION_CONFLICT", "This row was changed by someone else. Reload the table.")
            history(g.db, g.user, "row", rid, cur, upd)
        else:
            vals = _clean_vals(table, u.get("values"))
            reject_hidden(table["columns"], {}, vals)
            frm, to = _depth(u.get("from")), _depth(u.get("to"))
            if table["rule_type"] != "interval":
                to = None
            if table["rule_type"] == "data":
                frm = None
            new = new_id()
            if rid:
                id_map[rid] = new
            rid = new
            g.db.insert("table_rows", {"id": rid, "hole_id": hid, "table_id": tid, "depth_from": frm,
                                       "depth_to": to, "vals": dumps(vals), "version": 1,
                                       "created_by": g.user["id"], "created_at": t,
                                       "updated_by": g.user["id"], "updated_at": t})
        touched.append(rid)
    enforce(hole, table, touched)
    g.db.update("holes", hid, {"updated_by": g.user["id"], "updated_at": t})
    out = table_state(g.db, hid, table)
    out["idMap"] = id_map
    return jsonify(out)


@bp.post("/holes/<hid>/tables/<tid>/rows/generate")
@login_required
def generate(hid: str, tid: str):
    """Create Rows modal: Start Depth, End Depth, Interval → appended interval rows."""
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid, "edit")
    if table["rule_type"] != "interval":
        raise ApiError(422, "INVALID", "Create Rows is only available for interval tables.")
    d = request.get_json(silent=True) or {}
    end = d.get("end")
    if d.get("useTargetDepth"):
        act = g.db.one("SELECT target_depth FROM activities WHERE id = ?", [hole["activity_id"]])
        if not act or V.is_empty(act["target_depth"]):
            raise ApiError(422, "INVALID", "This activity has no target depth.")
        end = act["target_depth"]
    try:
        pairs = V.generate_rows(d.get("start"), end, d.get("interval"))
    except ValueError as e:
        raise ApiError(422, "INVALID", str(e)) from None
    # BR-INT-12 / Q-025: rows that would overlap existing intervals are skipped and reported
    existing = []
    for r in rows_for(g.db, hid, tid):
        try:
            existing.append((V.to_decimal(r["depth_from"]), V.to_decimal(r["depth_to"])))
        except (ValueError, TypeError):
            continue
    keep, skipped = [], 0
    for f, to in pairs:
        fd, td = V.to_decimal(f), V.to_decimal(to)
        if any(fd < b and td > a for a, b in existing):
            skipped += 1
        else:
            keep.append((f, to))
    have = len(existing)
    if have + len(keep) > MAX_ROWS_PER_TABLE:
        raise ApiError(422, "TOO_MANY_ROWS", f"A table can hold at most {MAX_ROWS_PER_TABLE} rows per drill hole. Use a larger interval.")
    t = now()
    touched = [_new_row(hid, tid, f, to, {}, t) for f, to in keep]
    enforce(hole, table, touched)
    out = table_state(g.db, hid, table)
    out["created"], out["skipped"] = len(keep), skipped
    return jsonify(out)


MAX_ROWS_PER_TABLE = 10000


def _new_row(hid: str, tid: str, frm, to, vals: dict, t: str) -> str:
    rid = new_id()
    g.db.insert("table_rows", {"id": rid, "hole_id": hid, "table_id": tid, "depth_from": frm, "depth_to": to,
                               "vals": dumps(vals), "version": 1, "created_by": g.user["id"], "created_at": t,
                               "updated_by": g.user["id"], "updated_at": t})
    return rid


def _interval_op(hid: str, tid: str):
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid, "edit")
    if table["rule_type"] != "interval":
        raise ApiError(422, "INVALID", "This action is only available for interval tables.")
    return hole, table, request.get_json(silent=True) or {}


@bp.post("/holes/<hid>/tables/<tid>/rows/merge")
@login_required
def merge(hid: str, tid: str):
    """Merge Intervals: rows become one interval min(From)–max(To) keeping the chosen row's data."""
    hole, table, d = _interval_op(hid, tid)
    ids = d.get("rowIds") or []
    rows = [r for r in rows_for(g.db, hid, tid) if r["id"] in ids]
    if len(rows) < 2 or len(rows) != len(set(ids)):
        raise ApiError(422, "INVALID", "Select at least two rows to merge.")
    keep = next((r for r in rows if r["id"] == d.get("keepRowId")), None)
    if not keep:
        raise ApiError(422, "INVALID", "Select the interval to keep.")
    try:
        lo = min(V.to_decimal(r["depth_from"]) for r in rows)
        hi = max(V.to_decimal(r["depth_to"]) for r in rows)
    except (ValueError, TypeError):
        raise ApiError(422, "INVALID", "All selected rows need valid From and To depths.") from None
    for r in rows:
        history(g.db, g.user, "row", r["id"], r, None if r["id"] != keep["id"] else {"merged": ids})
        if r["id"] != keep["id"]:
            g.db.execute("DELETE FROM table_rows WHERE id = ?", [r["id"]])
    g.db.update("table_rows", keep["id"], {"depth_from": V.fmt(lo), "depth_to": V.fmt(hi), "version": keep["version"] + 1,
                                           "updated_by": g.user["id"], "updated_at": now()})
    enforce(hole, table, [keep["id"]])
    return jsonify(table_state(g.db, hid, table))


@bp.post("/holes/<hid>/tables/<tid>/rows/split")
@login_required
def split(hid: str, tid: str):
    """Split Interval at a depth strictly inside the row; both parts keep the row's data."""
    hole, table, d = _interval_op(hid, tid)
    row = next((r for r in rows_for(g.db, hid, tid) if r["id"] == d.get("rowId")), None)
    if not row:
        raise ApiError(404, "NOT_FOUND", "Row not found.")
    try:
        at, f, to = V.to_decimal(d.get("depth")), V.to_decimal(row["depth_from"]), V.to_decimal(row["depth_to"])
    except (ValueError, TypeError):
        raise ApiError(422, "INVALID", "Enter a split depth between From and To.") from None
    if not f < at < to:
        raise ApiError(422, "INVALID", f"Split depth must be between {V.fmt(f)} and {V.fmt(to)}.")
    t = now()
    g.db.update("table_rows", row["id"], {"depth_to": V.fmt(at), "version": row["version"] + 1,
                                          "updated_by": g.user["id"], "updated_at": t})
    new = _new_row(hid, tid, V.fmt(at), V.fmt(to), loads(row["vals"], {}), t)
    enforce(hole, table, [row["id"], new])
    return jsonify(table_state(g.db, hid, table))


@bp.post("/holes/<hid>/tables/<tid>/rows/insert")
@login_required
def insert(hid: str, tid: str):
    """Insert Row Above/Below: an empty row whose From/To fill the boundary (user completes it)."""
    hole, _ = require_hole(hid, "edit")
    _gate(hole)
    table = _table_for(hole, tid, "edit")
    d = request.get_json(silent=True) or {}
    rows = rows_for(g.db, hid, tid)
    idx = next((i for i, r in enumerate(rows) if r["id"] == d.get("rowId")), None)
    if idx is None:
        raise ApiError(404, "NOT_FOUND", "Row not found.")
    r = rows[idx]
    frm = to = None
    if table["rule_type"] == "interval":
        if d.get("position") == "above":
            to = r["depth_from"]
            frm = rows[idx - 1]["depth_to"] if idx > 0 else None
        else:
            frm = r["depth_to"]
            to = rows[idx + 1]["depth_from"] if idx + 1 < len(rows) else None
    elif table["rule_type"] == "depth":
        frm = r["depth_from"]
    enforce(hole, table, [_new_row(hid, tid, frm, to, {}, now())])
    return jsonify(table_state(g.db, hid, table))


@bp.post("/holes/<hid>/tables/<tid>/rows/copy")
@login_required
def copy_rows(hid: str, tid: str):
    """Copy Rows: copy interval boundaries from another interval table of this hole into this table."""
    hole, table, d = _interval_op(hid, tid)
    src = d.get("sourceTableId")
    if src == tid:
        raise ApiError(422, "INVALID", "Choose a different table.")
    _table_for(hole, src)
    t = now()
    have = {(r["depth_from"], r["depth_to"]) for r in rows_for(g.db, hid, tid)}
    n = 0
    new_ids = []
    for r in rows_for(g.db, hid, src):
        if r["depth_from"] is None or r["depth_to"] is None or (r["depth_from"], r["depth_to"]) in have:
            continue
        new_ids.append(_new_row(hid, tid, r["depth_from"], r["depth_to"], {}, t))
        n += 1
    enforce(hole, table, new_ids)
    out = table_state(g.db, hid, table)
    out["copied"] = n
    return jsonify(out)


def _check_sample_ids(hole: dict, table: dict, touched: list[str], db=None) -> None:
    """Sample numbers are unique within a project (E12-S02): block duplicates."""
    from .sampling import _sample_columns, project_samples
    db = db or g.db
    col = _sample_columns(table)["id"]
    if not col:
        return
    mine = {r["id"]: str(loads(r["vals"], {}).get(col) or "").strip() for r in rows_for(db, hole["id"], table["id"])}
    counts: dict[str, list] = {}
    for s in project_samples(hole["project_id"]):
        counts.setdefault(s["sampleId"], []).append(s)
    for rid in touched:
        sid = mine.get(rid)
        if sid and len(counts.get(sid, [])) > 1:
            other = next(s for s in counts[sid] if s["rowId"] != rid)
            raise ApiError(422, "DUPLICATE_SAMPLE", f"Sample number {sid} is already used in {other['holeNumber']}.",
                           errors=[{"rowId": rid, "field": col, "code": "DUPLICATE_SAMPLE",
                                    "message": f"Sample number {sid} is already used in {other['holeNumber']}."}])
