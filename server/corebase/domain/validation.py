"""Pure validation rules (no DB, no HTTP). Error messages are part of the product spec — tests assert them."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

ERROR = "error"
WARNING = "warning"
BLOCK = "block"


@dataclass
class Issue:
    field: str
    code: str
    message: str
    severity: str = ERROR
    rule_id: str = ""

    def as_dict(self) -> dict:
        return {"field": self.field, "code": self.code, "message": self.message,
                "severity": self.severity, "ruleId": self.rule_id}


def is_empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "") or v == []


def to_decimal(v: Any) -> Decimal | None:
    """Parse a user value into Decimal. Raises ValueError for non-numbers."""
    if is_empty(v):
        return None
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"not a number: {v!r}") from None
    if not d.is_finite():
        raise ValueError("not finite")
    if d != 0 and not (-30 <= d.adjusted() <= 15):
        raise ValueError("out of range")  # keeps stored text small and arithmetic exact
    return d


def fmt(d: Decimal | None) -> str:
    """Canonical text for a decimal: 10, 10.5, 0 (no exponent, no trailing zeros)."""
    if d is None:
        return ""
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _limit(v: Any) -> str:
    """Limits are shown with one decimal like the reference ('less than 90.0')."""
    d = Decimal(str(v))
    return f"{d:.1f}" if d == d.to_integral_value() else fmt(d)


def parse_date(v: Any) -> str | None:
    """Accept YYYY-MM-DD or MM/DD/YYYY; return ISO date string."""
    if is_empty(v):
        return None
    s = str(v).strip()
    for f in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, f).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"invalid date: {s}")


# ---------------------------------------------------------------- fields / columns
def validate_value(defn: dict, value: Any, list_values: dict[str, set[str]],
                   *, period: bool = False) -> list[Issue]:
    """Validate one header field or table column value.

    defn keys: id, name, type (text|numeric|checkbox|list|date|file), required, min, max,
               max_length, list_id.
    `period` appends '.' to the required message (grid From/To style).
    """
    fid, name, typ = defn["id"], defn["name"], defn.get("type", "text")
    issues: list[Issue] = []
    if is_empty(value):
        if defn.get("required") and typ != "checkbox":
            msg = f"{name} is required" + ("." if period else "")
            issues.append(Issue(fid, "REQUIRED", msg, ERROR, "BR-INT-13"))
        return issues
    if typ == "numeric":
        try:
            d = to_decimal(value)
        except ValueError:
            return [Issue(fid, "TYPE_NUMERIC", f"{name} must be a number", ERROR, "TYPE")]
        if defn.get("max") not in (None, "") and d is not None and d > Decimal(str(defn["max"])):
            issues.append(Issue(fid, "MAX", f"{name} must be less than {_limit(defn['max'])}", ERROR, "BR-FLD-MAX"))
        if defn.get("min") not in (None, "") and d is not None and d < Decimal(str(defn["min"])):
            issues.append(Issue(fid, "MIN", f"{name} must be greater than {_limit(defn['min'])}", ERROR, "BR-FLD-MIN"))
    elif typ == "list":
        allowed = list_values.get(defn.get("list_id") or "", set())
        if str(value) not in allowed:
            issues.append(Issue(fid, "LIST_VALUE_UNKNOWN", f"{value} is not a value in list {name}", ERROR, "BR-LST"))
    elif typ == "date":
        try:
            parse_date(value)
        except ValueError:
            issues.append(Issue(fid, "TYPE_DATE", f"{name} must be a valid date", ERROR, "TYPE"))
    elif typ == "text":
        ml = defn.get("max_length")
        if ml and len(str(value)) > int(ml):
            issues.append(Issue(fid, "MAX_LENGTH", f"{name} must be at most {ml} characters", ERROR, "BR-FLD-LEN"))
    return issues


def validate_header(fields: list[dict], values: dict, list_values: dict[str, set[str]]) -> list[Issue]:
    out: list[Issue] = []
    for f in fields:
        out += validate_value(f, values.get(f["id"]), list_values)
    return out


def coerce_value(defn: dict, value: Any) -> Any:
    """Normalise a valid value for storage (numbers canonical, dates ISO, booleans)."""
    if is_empty(value):
        return None
    typ = defn.get("type", "text")
    try:
        if typ == "numeric":
            d = to_decimal(value)
            prec = defn.get("precision")
            if prec not in (None, ""):  # OBS-047: 12.5 in an integer field is stored and shown as 13
                from decimal import ROUND_HALF_UP
                d = d.quantize(Decimal(1).scaleb(-int(prec)), rounding=ROUND_HALF_UP)
            return fmt(d)
        if typ == "date":
            return parse_date(value)
    except ValueError:
        return value  # keep raw invalid input so the user sees it flagged
    if typ == "checkbox":
        return value in (True, 1, "1", "true", "True", "yes", "on")
    return value


# ---------------------------------------------------------------- interval tables
@dataclass
class RowIn:
    id: str
    depth_from: Any
    depth_to: Any
    vals: dict = field(default_factory=dict)


def validate_rows(table: dict, rows: list[RowIn], list_values: dict[str, set[str]]) -> dict[str, list[Issue]]:
    """Validate every row of one table for one hole.

    table keys: rule_type (interval|depth|data), allow_gaps, allow_overlaps, allow_duplicates,
                overlap_policy (error|reject), columns [field defs].
    Returns {row_id: [Issue,...]}; field is 'from', 'to' or a column id.
    """
    res: dict[str, list[Issue]] = {r.id: [] for r in rows}
    interval = table.get("rule_type") == "interval"
    parsed: list[tuple[Decimal, Decimal, RowIn]] = []

    for r in rows:
        iss = res[r.id]
        f = t = None
        if interval or table.get("rule_type") == "depth":
            try:
                f = to_decimal(r.depth_from)
            except ValueError:
                iss.append(Issue("from", "TYPE_NUMERIC", "From must be a number", ERROR, "TYPE"))
            if f is None and not any(i.field == "from" for i in iss):
                iss.append(Issue("from", "REQUIRED", "From is required.", ERROR, "BR-INT-13"))
            if f is not None and f < 0:
                iss.append(Issue("from", "NEGATIVE", "From must not be negative.", ERROR, "BR-INT-01"))
        if interval:
            try:
                t = to_decimal(r.depth_to)
            except ValueError:
                iss.append(Issue("to", "TYPE_NUMERIC", "To must be a number", ERROR, "TYPE"))
            if t is None and not any(i.field == "to" for i in iss):
                iss.append(Issue("to", "REQUIRED", "To is required.", ERROR, "BR-INT-13"))
            if f is not None and t is not None:
                if t <= f:
                    iss.append(Issue("to", "TO_LE_FROM", "To must be greater than From.", ERROR, "BR-INT-01"))
                else:
                    parsed.append((f, t, r))
        for col in table.get("columns", []):
            iss += validate_value(col, (r.vals or {}).get(col["id"]), list_values)

    if table.get("rule_type") == "depth" and not table.get("allow_duplicates"):
        seen_d: dict = {}
        for r in rows:
            try:
                f = to_decimal(r.depth_from)
            except ValueError:
                continue
            if f is None:
                continue
            if f in seen_d:
                msg = f"Duplicate depth {fmt(f)} is not allowed."
                for x in (r, seen_d[f]):
                    if not any(i.code == "DUPLICATE" for i in res[x.id]):
                        res[x.id].append(Issue("from", "DUPLICATE", msg, ERROR, "BR-INT-05"))
            else:
                seen_d[f] = r
    if not interval or not parsed:
        return res

    parsed.sort(key=lambda x: (x[0], x[1]))
    overlap_sev = BLOCK if table.get("overlap_policy") == "reject" else ERROR

    # duplicates
    if not table.get("allow_duplicates"):
        seen: dict[tuple, RowIn] = {}
        for f, t, r in parsed:
            key = (f, t)
            if key in seen:
                msg = f"Duplicate {fmt(f)} - {fmt(t)} is not allowed."
                res[r.id].append(Issue("from", "DUPLICATE", msg, overlap_sev, "BR-INT-05"))
                res[seen[key].id].append(Issue("from", "DUPLICATE", msg, overlap_sev, "BR-INT-05"))
            else:
                seen[key] = r

    # overlaps (sweep) and gaps (consecutive)
    max_to: Decimal | None = None
    max_row: RowIn | None = None
    for i, (f, t, r) in enumerate(parsed):
        if max_to is not None and f < max_to and max_row is not None:
            pf, pt = _bounds(parsed, max_row)
            if not (pf == f and pt == t):  # exact duplicates handled above
                end = min(max_to, t)
                msg = f"Overlap {fmt(f)} - {fmt(end)} is not allowed."
                if not table.get("allow_overlaps"):
                    res[r.id].append(Issue("from", "OVERLAP", msg, overlap_sev, "BR-INT-03"))
                    res[max_row.id].append(Issue("to", "OVERLAP", msg, overlap_sev, "BR-INT-03"))
        elif max_to is not None and f > max_to and max_row is not None and not table.get("allow_gaps"):
            msg = f"Gap {fmt(max_to)} - {fmt(f)} is not allowed."
            res[max_row.id].append(Issue("to", "GAP", msg, ERROR, "BR-INT-04"))
            res[r.id].append(Issue("from", "GAP", msg, ERROR, "BR-INT-04"))
        if max_to is None or t > max_to:
            max_to, max_row = t, r
    return res


def _bounds(parsed: list[tuple[Decimal, Decimal, RowIn]], row: RowIn) -> tuple[Decimal, Decimal]:
    for f, t, r in parsed:
        if r is row:
            return f, t
    raise KeyError(row.id)


def summary(table: dict, rows: list[RowIn], issues: dict[str, list[Issue]]) -> dict:
    total = None
    for r in rows:
        try:
            t = to_decimal(r.depth_to if table.get("rule_type") == "interval" else r.depth_from)
        except ValueError:
            continue
        if t is not None and (total is None or t > total):
            total = t
    errs = sum(1 for lst in issues.values() for i in lst if i.severity in (ERROR, BLOCK))
    warns = sum(1 for lst in issues.values() for i in lst if i.severity == WARNING)
    return {"rowCount": len(rows), "totalDepth": fmt(total) if total is not None else "",
            "errors": errs, "warnings": warns}


def generate_rows(start: Any, end: Any, interval: Any) -> list[tuple[str, str]]:
    """Create Rows: [start, start+interval) … up to end; last row truncated at end."""
    s, e, step = to_decimal(start), to_decimal(end), to_decimal(interval)
    if s is None or e is None or step is None or step <= 0 or e <= s:
        raise ValueError("Start Depth, End Depth and Interval must be numbers with End > Start and Interval > 0")
    out: list[tuple[str, str]] = []
    cur = s
    while cur < e and len(out) < 10000:
        nxt = min(cur + step, e)
        out.append((fmt(cur), fmt(nxt)))
        cur = nxt
    return out


def today_iso() -> str:
    return date.today().isoformat()
