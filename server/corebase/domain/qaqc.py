"""Pure lab-result rules: symbol parsing and QAQC checks for standards, blanks and duplicates."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

STATUSES = ("imported", "passed", "warning", "failed", "accepted_with_failure", "undefined")
NO_VALUE = {"", "-", "IS", "NSS", "NR", "NA", "N/A", "LNR"}


def parse_result(raw: str) -> tuple[Decimal | None, str]:
    """Lab value → (numeric value or None, note). '<x' becomes x/2 (below detection), '>x' becomes x."""
    s = (raw or "").strip()
    if s.upper() in NO_VALUE:
        return None, "no value" if s else ""
    try:
        if s.startswith("<"):
            return Decimal(s[1:].strip()) / 2, "below detection"
        if s.startswith(">"):
            return Decimal(s[1:].strip()), "above detection"
        return Decimal(s), ""
    except InvalidOperation:
        return None, "not a number"


def check_standard(value: Decimal | None, expected: Decimal, sd: Decimal) -> tuple[str, Decimal | None]:
    """±2 SD pass, ±3 SD warning, beyond failed. Returns (status, z-score)."""
    if value is None or sd <= 0:
        return "undefined", None
    z = (value - expected) / sd
    return ("passed" if abs(z) <= 2 else "warning" if abs(z) <= 3 else "failed"), z


def check_blank(value: Decimal | None, lower_dl: Decimal | None) -> str:
    """Blank passes at ≤ 5 × lower detection limit, warning ≤ 10×, else failed."""
    if value is None or not lower_dl:
        return "undefined"
    return "passed" if value <= 5 * lower_dl else "warning" if value <= 10 * lower_dl else "failed"


def relative_difference(a: Decimal, b: Decimal) -> Decimal | None:
    """Half absolute relative difference |a-b| / ((a+b)/2) used for duplicate pairs."""
    m = (a + b) / 2
    return None if m == 0 else abs(a - b) / m
