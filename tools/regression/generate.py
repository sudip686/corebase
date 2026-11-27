"""Generate the regression dataset: 50 drill holes in a typical drill-hole export layout.

The data is synthetic but realistic (UTM 37S collars, contiguous lithology logs, 1 m samples
with standards / blanks / field duplicates, downhole surveys and a lab certificate).
It is deterministic: the same seed always produces byte-identical files, so the expected
values in expected.json are stable and can be reviewed in git.

    python3 tools/regression/generate.py            # writes tools/regression/data/
"""
from __future__ import annotations

import csv
import io
import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

SEED = 2026
HOLES = 50
OUT = Path(__file__).with_name("data")

PROSPECTS = ["Kisima North", "Mbuga Ridge", "Simba East", "Tembo Hill"]
ROCKS = ["BAS", "GRN", "CHT", "BIF", "SST"]
COLOURS = {"BAS": "dark grey", "GRN": "pink", "CHT": "white", "BIF": "red-brown", "SST": "buff"}
WEATHER = ["HW", "MW", "SW", "FR"]
STD_PASS = ["0.98", "1.02", "1.05", "0.96", "1.01"]   # within ±2 SD of 1.0 ± 0.05
STD_FAIL = "1.30"                                     # > 3 SD → failed
BLANK_PASS = "<0.005"
BLANK_FAIL = "0.30"                                   # > 10 × lower DL → failed


def d(x) -> Decimal:
    return Decimal(str(x))


def fmt(x: Decimal) -> str:
    s = format(x.normalize(), "f")
    return s if "." not in s else s.rstrip("0").rstrip(".") or "0"


def to_csv(rows: list[list]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue()


def generate(holes: int = HOLES, seed: int = SEED, prefix: str = "RG", sample_prefix: str = "SMP",
             start: date = date(2026, 2, 2)) -> dict:
    rnd = random.Random(seed)
    collars = [["HoleID", "Prospect_Name", "Hole type", "Planned depth", "Actual Depth", "Bore Hole Dip",
                "Bore Hole Azimuth", "Start Date", "Completion Date", "Litho Logged By"]]
    coords = [["HoleID", "Easting", "Northing", "Elevation", "Grid"]]
    litho = [["HoleID", "From", "To", "Lithology", "Colour", "Weathering", "Comments"]]
    samples = [["HoleID", "From", "To", "Sample Number", "Sample Type", "CRM Code", "Parent Sample", "Sample Weight", "Bag Number"]]
    survey = [["HoleID", "Depth", "Dip", "Azimuth", "Survey Method"]]
    cert = [["SAMPLE", "Au_ppm", "Cu_ppm"]]
    exp = {"holes": holes, "holeNumbers": [], "rows": {"litho": 0, "samples": 0, "survey": 0},
           "lithoMetres": {}, "lithoOver20": 0, "samplesByType": {"ORIG": 0, "STD": 0, "BLK": 0, "FDUP": 0},
           "auStatus": {"STD": {"passed": 0, "failed": 0}, "BLK": {"passed": 0, "failed": 0}},
           "prospects": {}, "sample": {}}
    sample_no = 0
    std_i = 0
    for i in range(1, holes + 1):
        hole = f"{prefix}-{i:03d}"
        exp["holeNumbers"].append(hole)
        prospect = PROSPECTS[(i - 1) % len(PROSPECTS)]
        exp["prospects"][prospect] = exp["prospects"].get(prospect, 0) + 1
        htype = "DD" if i % 3 else "RC"
        planned = d(rnd.randrange(80, 300, 10))
        actual = planned + d(rnd.choice([-6, -3, 0, 0, 2, 4.5]))
        dip = d(-rnd.randrange(55, 86))
        az = d(rnd.randrange(0, 360))
        s = start + timedelta(days=(i - 1) * 3)
        e = s + timedelta(days=rnd.randrange(2, 7))
        collars.append([hole, prospect, htype, fmt(planned), fmt(actual), fmt(dip), fmt(az), s.isoformat(), e.isoformat(),
                        "GEO1" if i % 2 else "GEO2"])
        x = d(410000) + d(rnd.randrange(0, 4000)) + d(rnd.randrange(0, 100)) / 10
        y = d(9640000) + d(rnd.randrange(0, 4000)) + d(rnd.randrange(0, 100)) / 10
        z = d(1350) + d(rnd.randrange(0, 900)) / 10
        coords.append([hole, fmt(x), fmt(y), fmt(z), "EPSG:32737"])
        if i == 7:
            exp["sample"] = {"hole": hole, "prospect": prospect, "holeType": htype, "actual": fmt(actual),
                             "dip": fmt(dip), "azimuth": fmt(az), "startDate": s.isoformat(),
                             "easting": fmt(x), "northing": fmt(y)}

        # lithology: contiguous 0 → actual depth
        cur, n = d(0), 0
        while cur < actual:
            n += 1
            step = d(rnd.choice([2, 3.5, 5, 8, 12, 18, 25, 32]))
            to = min(cur + step, actual)
            rock = rnd.choice(ROCKS)
            w = WEATHER[min(3, int(cur // 15))]
            comment = "sheared contact" if rnd.random() < 0.1 else ""
            litho.append([hole, fmt(cur), fmt(to), rock, COLOURS[rock], w, comment])
            exp["lithoMetres"][rock] = fmt(d(exp["lithoMetres"].get(rock, "0")) + (to - cur))
            exp["rows"]["litho"] += 1
            if to - cur > 20:
                exp["lithoOver20"] += 1
            cur = to

        # samples: a 1 m sampled window with QC inserts (gaps between samples are allowed)
        win = d(rnd.randrange(10, int(actual) - 20))
        cur = win
        for k in range(rnd.randrange(8, 15)):
            sample_no += 1
            sid = f"{sample_prefix}{sample_no:06d}"
            samples.append([hole, fmt(cur), fmt(cur + 1), sid, "ORIG", "", "", fmt(d(rnd.randrange(25, 45)) / 10), f"B{sample_no:06d}"])
            au = d(rnd.randrange(5, 4000)) / 1000
            cu = rnd.randrange(20, 900)
            cert.append([sid, fmt(au), str(cu)])
            exp["samplesByType"]["ORIG"] += 1
            parent, parent_au, parent_cu = sid, au, cu
            cur += 1
            if k == 3:   # standard
                sample_no += 1
                sid = f"{sample_prefix}{sample_no:06d}"
                fail = std_i % 4 == 3
                val = STD_FAIL if fail else STD_PASS[std_i % len(STD_PASS)]
                std_i += 1
                samples.append([hole, fmt(cur), fmt(cur + d("0.05")), sid, "STD", "OREAS-500", "", "0.1", f"B{sample_no:06d}"])
                cert.append([sid, val, "498"])
                exp["samplesByType"]["STD"] += 1
                exp["auStatus"]["STD"]["failed" if fail else "passed"] += 1
                cur += d("0.05")
            if k == 6:   # blank
                sample_no += 1
                sid = f"{sample_prefix}{sample_no:06d}"
                fail = i == 13
                samples.append([hole, fmt(cur), fmt(cur + d("0.05")), sid, "BLK", "BLANK-1", "", "0.1", f"B{sample_no:06d}"])
                cert.append([sid, BLANK_FAIL if fail else BLANK_PASS, "2"])
                exp["samplesByType"]["BLK"] += 1
                exp["auStatus"]["BLK"]["failed" if fail else "passed"] += 1
                cur += d("0.05")
            if k == 1:   # field duplicate of the previous original, within 10 %
                sample_no += 1
                sid = f"{sample_prefix}{sample_no:06d}"
                samples.append([hole, fmt(cur), fmt(cur + d("0.05")), sid, "FDUP", "", parent, "3", f"B{sample_no:06d}"])
                cert.append([sid, fmt((parent_au * d("1.05")).quantize(d("0.001"))), str(round(parent_cu * 0.96))])
                exp["samplesByType"]["FDUP"] += 1
                cur += d("0.05")
        exp["rows"]["samples"] = sum(exp["samplesByType"].values())

        # survey every 30 m with slight drift
        depth, sd, sa = d(0), dip, az
        while depth <= actual:
            survey.append([hole, fmt(depth), fmt(sd), fmt(sa), "PLAN" if depth == 0 else "GYRO"])
            exp["rows"]["survey"] += 1
            depth += 30
            sd = min(d(-45), sd + d(rnd.randrange(0, 15)) / 10)
            sa = (sa + d(rnd.randrange(-10, 20)) / 10) % 360

    # a deliberately broken file: bad code, overlap, To < From, unknown hole is fine (it creates one)
    bad = [["HoleID", "From", "To", "Lithology"], [f"{prefix}-BAD", "0", "5", "XYZ"], [f"{prefix}-BAD", "4", "9", "BAS"],
           [f"{prefix}-BAD", "12", "10", "GRN"]]
    exp["certificateRows"] = len(cert) - 1
    files = {"collars.csv": collars, "coordinates.csv": coords, "lithology.csv": litho,
             "samples.csv": samples, "survey.csv": survey, "certificate.csv": cert, "bad_lithology.csv": bad}
    return {"files": {k: to_csv(v) for k, v in files.items()}, "rows": files, "expected": exp}


SHEETS = {"collars.csv": "Collars", "coordinates.csv": "Coordinates", "lithology.csv": "Lithology",
          "samples.csv": "Samples", "survey.csv": "Survey"}


def _typed(v: str):
    """Text from the generator → the value a geologist's spreadsheet would hold (numbers, dates)."""
    if v == "":
        return None
    try:
        return date.fromisoformat(v) if len(v) == 10 and v[4] == "-" and v[7] == "-" else v
    except ValueError:
        pass
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in v else f
    except ValueError:
        return v


def write_xlsx(rows_by_sheet: dict[str, list[list[str]]], path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in rows_by_sheet.items():
        ws = wb.create_sheet(title)
        for r, row in enumerate(rows):
            ws.append(row if r == 0 else [_typed(v) for v in row])
        for c in ws[1]:
            c.font = Font(bold=True)
        for col in ws.iter_cols(min_row=2):
            for c in col:
                if isinstance(c.value, date):
                    c.number_format = "yyyy-mm-dd"
        ws.freeze_panes = "A2"
        for i, h in enumerate(rows[0], 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = max(10, len(h) + 2)
    wb.save(path)


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Generate drill-hole test data")
    ap.add_argument("--holes", type=int, default=HOLES)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--prefix", default="RG", help="hole number prefix, e.g. KX → KX-001")
    ap.add_argument("--sample-prefix", default="SMP")
    ap.add_argument("--xlsx", metavar="NAME", help="also write NAME drillholes.xlsx (5 sheets) and NAME lab certificate.xlsx")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    out = generate(a.holes, a.seed, a.prefix, a.sample_prefix)
    a.out.mkdir(parents=True, exist_ok=True)
    for name, body in out["files"].items():
        (a.out / name).write_text(body, encoding="utf-8", newline="")
    (a.out / "expected.json").write_text(json.dumps(out["expected"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    e = out["expected"]
    print(f"Wrote {a.out}: {e['holes']} holes, {e['rows']['litho']} lithology, {e['rows']['samples']} samples, "
          f"{e['rows']['survey']} survey rows, {e['certificateRows']} certificate rows")
    if a.xlsx:
        write_xlsx({SHEETS[k]: out["rows"][k] for k in SHEETS}, a.out / f"{a.xlsx} drillholes.xlsx")
        write_xlsx({"Results": out["rows"]["certificate.csv"]}, a.out / f"{a.xlsx} lab certificate.xlsx")
        print(f"Wrote {a.xlsx} drillholes.xlsx and {a.xlsx} lab certificate.xlsx")


if __name__ == "__main__":
    main()
