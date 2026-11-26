"""Apply calculated columns/fields and custom validation rules (pure; uses formula.py)."""
from __future__ import annotations

from typing import Any

from . import formula as F
from .validation import BLOCK, ERROR, WARNING, Issue, RowIn, to_decimal

SEVERITY = {"block": BLOCK, "error": ERROR, "warning": WARNING}


def _compiled(src: str):
    try:
        return F.compile_formula(src), None
    except F.FormulaError as e:
        return None, str(e)


def row_inputs(table: dict, r: RowIn, vals: dict) -> dict[str, Any]:
    named = {c["name"]: vals.get(c["id"]) for c in table["columns"]}
    if table.get("rule_type") in ("interval", "depth"):
        named["From"] = r.depth_from
        named["Depth"] = r.depth_from
    if table.get("rule_type") == "interval":
        named["To"] = r.depth_to
        try:
            f, t = to_decimal(r.depth_from), to_decimal(r.depth_to)
            named["Thickness"] = named["Length"] = (t - f) if f is not None and t is not None else None
        except ValueError:
            named["Thickness"] = named["Length"] = None
    return named


def input_names_for_table(table: dict) -> set[str]:
    names = {c["name"] for c in table["columns"]}
    if table.get("rule_type") in ("interval", "depth"):
        names |= {"From", "Depth"}
    if table.get("rule_type") == "interval":
        names |= {"To", "Thickness", "Length"}
    return names


def apply_table(table: dict, rows: list[RowIn], header_named: dict, rules: list[dict]) -> tuple[list[RowIn], dict[str, list[Issue]]]:
    """Return rows with calculated column values filled in, plus rule issues keyed by row id."""
    calc_cols = [(c, *_compiled(c["formula"])) for c in table["columns"] if c.get("formula")]
    out_rows = [RowIn(r.id, r.depth_from, r.depth_to, dict(r.vals or {})) for r in rows]
    issues: dict[str, list[Issue]] = {r.id: [] for r in rows}
    # pass 1: calculated columns (in column order; later columns may use earlier ones)
    named_rows = []
    for r in out_rows:
        for c, node, err in calc_cols:
            if node is None:
                continue
            try:
                v = F.evaluate(node, F.Context(row_inputs(table, r, r.vals), header_named))
                r.vals[c["id"]] = F.format_value(v)
            except F.FormulaError:
                r.vals[c["id"]] = None
        named_rows.append(row_inputs(table, r, r.vals))
    # pass 2: validation rules
    for rule in rules:
        node, err = _compiled(rule["formula"])
        sev = SEVERITY.get(rule.get("severity"), ERROR)
        field = rule.get("field") or ("from" if table.get("rule_type") != "data" else None)
        for i, r in enumerate(out_rows):
            if node is None:
                continue
            ctx = F.Context(named_rows[i], header_named, named_rows[i - 1] if i > 0 else None,
                            named_rows[i + 1] if i + 1 < len(named_rows) else None)
            try:
                ok = bool(F.evaluate(node, ctx))
            except F.FormulaError:
                continue
            if not ok:
                issues[r.id].append(Issue(field or "row", "RULE", rule.get("message") or f"{rule['name']} failed", sev, rule.get("id", "RULE")))
    return out_rows, issues


def apply_header(fields: list[dict], values: dict, rules: list[dict]) -> tuple[dict, list[Issue]]:
    vals = dict(values or {})
    for f in fields:
        if f.get("formula"):
            node, err = _compiled(f["formula"])
            if node is None:
                continue
            try:
                vals[f["id"]] = F.format_value(F.evaluate(node, F.Context({x["name"]: vals.get(x["id"]) for x in fields})))
            except F.FormulaError:
                vals[f["id"]] = None
    named = {x["name"]: vals.get(x["id"]) for x in fields}
    issues = []
    for rule in rules:
        node, err = _compiled(rule["formula"])
        if node is None:
            continue
        try:
            ok = bool(F.evaluate(node, F.Context(named, named)))
        except F.FormulaError:
            continue
        if not ok:
            issues.append(Issue(rule.get("field") or (fields[0]["id"] if fields else "header"), "RULE",
                                rule.get("message") or f"{rule['name']} failed", SEVERITY.get(rule.get("severity"), ERROR), rule.get("id", "RULE")))
    return vals, issues
