from decimal import Decimal

import pytest

from corebase.domain import formula as F
from test_m2_features import ready_hole


def ev(src, **vals):
    return F.evaluate(F.compile_formula(src), F.Context(vals))


def test_grammar_and_functions():
    assert ev("1 + 2 * 3") == Decimal(7)
    assert ev("(1 + 2) * 3") == Decimal(9)
    assert ev("[1 + 2] * 3") == Decimal(9)
    assert ev("{A} >= 0 and {A} <= 100", A="50") is True
    assert ev("isEmpty({C}) or {C} >= {S}", C="2026-02-01", S="2026-01-01") is True
    assert ev("isEmpty({C}) or {C} >= {S}", C="2025-12-01", S="2026-01-01") is False
    assert ev("ifThen({L} = 'OTH', isNotEmpty({M}), true)", L="OTH", M="") is False
    assert ev("inList({L}, 'BAS', 'GRN')", L="GRN") is True
    assert ev("round({A} / 3, 2)", A="10") == Decimal("3.33")
    assert ev("not ({A} > 1)", A="0") is True
    assert ev("'Hole ' + {H}", H="MX-1") == "Hole MX-1"
    assert ev("{A} / 0", A="1") is None
    assert ev("-{A} + 1", A="3") == Decimal(-2)
    assert ev("dateDiff({S}, {E}, 'days')", S="2026-01-01", E="2026-01-31") == Decimal(30)


def test_errors_and_safety():
    for bad in ("1 +", "foo(1)", "{A", "__import__('os')", "1 ; 2", "nope"):
        with pytest.raises(F.FormulaError):
            F.compile_formula(bad)
    assert F.check("{Missing} > 1", {"Present"}) == ["Unknown input {Missing}"]
    assert F.check("isEmpty({Present})", {"Present"}) == []


def test_calculated_column_and_rules(api):
    proj, hole, tables = ready_hole(api)
    lith = api.get(f"/api/config/tables/{tables[0]['id']}").json
    cols = lith["columns"] + [{"name": "Thick x2", "type": "numeric", "formula": "{Thickness} * 2"}]
    r = api.put(f"/api/config/tables/{lith['id']}", {"columns": cols})
    assert r.status_code == 200, r.json
    assert api.put(f"/api/config/tables/{lith['id']}", {"columns": lith["columns"] + [{"name": "Bad", "type": "numeric", "formula": "1 +"}]}).status_code == 422
    calc = next(c for c in r.json["columns"] if c["name"] == "Thick x2")
    litho = next(c for c in r.json["columns"] if c["name"] == "Lithology")
    comments = next(c for c in r.json["columns"] if c["name"] == "Comments")
    # rules: warning needs comment for GRN, block for very thick intervals
    assert api.post("/api/config/validations", {"name": "x", "scope": "table", "targetId": lith["id"], "formula": "{Nope} > 1"}).status_code == 422
    w = api.post("/api/config/validations", {"name": "Comment for granite", "scope": "table", "targetId": lith["id"], "severity": "warning",
                                             "formula": "ifThen({Lithology} = 'GRN', isNotEmpty({Comments}), true)", "message": "Add a comment for GRN", "field": comments["id"]})
    assert w.status_code == 201, w.json
    api.post("/api/config/validations", {"name": "Max run", "scope": "table", "targetId": lith["id"], "severity": "block",
                                         "formula": "{Thickness} <= 50", "message": "Intervals longer than 50 m are not allowed"})
    url = f"/api/holes/{hole['id']}/tables/{lith['id']}/rows/batch"
    st = api.post(url, {"upserts": [{"from": "0", "to": "2.5", "values": {litho["id"]: "GRN", calc["id"]: "999"}}]}).json
    row = st["rows"][0]
    assert row["values"][calc["id"]] == "5"
    assert {"message": "Add a comment for GRN", "severity": "warning"}.items() <= next(i for i in row["issues"] if i["code"] == "RULE").items()
    r = api.post(url, {"upserts": [{"from": "2.5", "to": "80"}]})
    assert r.status_code == 422 and r.json["detail"] == "Intervals longer than 50 m are not allowed"
    chk = api.post("/api/config/validations/check", {"scope": "table", "targetId": lith["id"], "formula": "{Thickness} > "}).json
    assert chk["problems"] and "Thickness" in chk["inputs"] and "ifThen" in chk["functions"]


def test_calculated_header_field_and_rule(api):
    proj, hole, _ = ready_hole(api)
    h = api.get(f"/api/holes/{hole['id']}").json
    hdr = api.get(f"/api/config/headers/{h['bundle']['header']['id']}").json
    planned = next(f for f in hdr["fields"] if f["name"] == "Planned depth")
    fields = hdr["fields"] + [{"name": "Depth gap", "type": "numeric", "formula": "{Planned depth} - {Actual Depth}"}]
    assert api.put(f"/api/config/headers/{hdr['id']}", {"fields": fields}).status_code == 200
    api.post("/api/config/validations", {"name": "Actual within plan", "scope": "header", "targetId": hdr["id"], "severity": "error",
                                         "formula": "isEmpty({Actual Depth}) or {Actual Depth} <= {Planned depth} * 1.2",
                                         "message": "Actual depth is more than 20 % over plan", "field": planned["id"]})
    actual = next(f for f in hdr["fields"] if f["name"] == "Actual Depth")
    r = api.patch(f"/api/holes/{hole['id']}/header", {"values": {planned["id"]: "100", actual["id"]: "130"}}).json
    gap = next(f for f in api.get(f"/api/config/headers/{hdr['id']}").json["fields"] if f["name"] == "Depth gap")
    assert r["hole"]["headerValues"][gap["id"]] == "-30"
    assert "Actual depth is more than 20 % over plan" in [i["message"] for i in r["headerIssues"]]
    # the rule error now blocks In Progress → status gate
    api.post(f"/api/holes/{hole['id']}/status", {"status": "new"})
    assert api.post(f"/api/holes/{hole['id']}/status", {"status": "in_progress"}).status_code == 422
