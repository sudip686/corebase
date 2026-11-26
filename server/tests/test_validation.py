from corebase.domain import validation as V

TABLE = {"rule_type": "interval", "allow_gaps": False, "allow_overlaps": False, "allow_duplicates": False,
         "overlap_policy": "error", "columns": [{"id": "lith", "name": "Lithology", "type": "list",
                                                  "list_id": "L", "required": True}]}
LV = {"L": {"BAS", "GRN"}}


def msgs(res):
    return sorted(i.message for lst in res.values() for i in lst)


def test_clean_intervals_have_no_issues():
    rows = [V.RowIn("a", "0", "5", {"lith": "BAS"}), V.RowIn("b", "5", "10", {"lith": "GRN"})]
    assert msgs(V.validate_rows(TABLE, rows, LV)) == []


def test_to_required_and_greater_than_from():
    rows = [V.RowIn("a", "0", "", {"lith": "BAS"}), V.RowIn("b", "10", "5", {"lith": "BAS"})]
    m = msgs(V.validate_rows(TABLE, rows, LV))
    assert "To is required." in m
    assert "To must be greater than From." in m


def test_overlap_and_gap_messages():
    over = [V.RowIn("a", "0", "10", {"lith": "BAS"}), V.RowIn("b", "5", "15", {"lith": "BAS"})]
    assert "Overlap 5 - 10 is not allowed." in msgs(V.validate_rows(TABLE, over, LV))
    gap = [V.RowIn("a", "0", "5", {"lith": "BAS"}), V.RowIn("b", "7", "9", {"lith": "BAS"})]
    assert "Gap 5 - 7 is not allowed." in msgs(V.validate_rows(TABLE, gap, LV))


def test_reject_policy_marks_block():
    t = dict(TABLE, overlap_policy="reject")
    res = V.validate_rows(t, [V.RowIn("a", "0", "10", {"lith": "BAS"}), V.RowIn("b", "5", "15", {"lith": "BAS"})], LV)
    assert any(i.severity == V.BLOCK for lst in res.values() for i in lst)


def test_required_column_and_unknown_list_value():
    res = V.validate_rows(TABLE, [V.RowIn("a", "0", "5", {}), V.RowIn("b", "5", "6", {"lith": "XYZ"})], LV)
    m = msgs(res)
    assert "Lithology is required" in m
    assert "XYZ is not a value in list Lithology" in m


def test_header_max_message():
    f = {"id": "dip", "name": "Bore Hole Dip", "type": "numeric", "max": 90, "min": -90, "required": True}
    assert [i.message for i in V.validate_value(f, "95", {})] == ["Bore Hole Dip must be less than 90.0"]
    assert [i.message for i in V.validate_value(f, "", {})] == ["Bore Hole Dip is required"]


def test_generate_rows_truncates_last():
    assert V.generate_rows("0", "5", "2") == [("0", "2"), ("2", "4"), ("4", "5")]


def test_decimal_canonical():
    assert V.fmt(V.to_decimal("5.50")) == "5.5"
    assert V.fmt(V.to_decimal("10.0")) == "10"
