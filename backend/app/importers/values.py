"""Value parsing shared by all importers (arch 6.1 "Value parsing rules").

Covers edge cases IMP-09 (Indian amounts), IMP-10 (negatives), IMP-11 (dates),
IMP-12 (Excel error cells) and IMP-13 (invisible characters).
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CENT = Decimal("0.01")
EXCEL_EPOCH = date(1899, 12, 30)
EXCEL_ERROR_CODES = frozenset(
    {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA"}
)

_INVISIBLE = re.compile(r"[​‌‍⁠﻿­]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACES = re.compile(r"[\s   ]+")


class CellError(Exception):
    """A cell could not be read. ``code`` goes into the import report."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ErrorCell:
    """An Excel error value such as #N/A."""

    code: str


def is_error(value: Any) -> bool:
    if isinstance(value, ErrorCell):
        return True
    return isinstance(value, str) and value.strip().upper() in EXCEL_ERROR_CODES


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and clean_text(value) == "")


def clean_text(value: Any) -> str:
    """Remove invisible and control characters, a leading apostrophe and extra spaces."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = _CONTROL.sub("", _INVISIBLE.sub("", str(value)))
    text = _SPACES.sub(" ", text).strip()
    if text.startswith("'"):
        text = text[1:].strip()
    return text


# --- Amounts ---------------------------------------------------------------------------

_CURRENCY = re.compile(r"(?i)(INR|RS\.?|₹)")
_NUMBER = re.compile(r"^\d+(\.\d+)?$|^\.\d+$")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_amount(value: Any) -> Decimal | None:
    """Parse an amount; ``None`` for a blank cell. Raises CellError when unreadable.

    Accepts ``1,08,000.00``, ``Rs 54,000``, ``₹ 20,000``, ``(500)``, ``-500``, ``500-``,
    ``500 Cr`` (negative) and ``500 Dr`` (positive).
    """
    if is_error(value):
        raise CellError("EXCEL_ERROR_CELL")
    if value is None:
        return None
    if isinstance(value, bool):
        raise CellError("AMOUNT_INVALID")
    if isinstance(value, Decimal):
        return money(value)
    if isinstance(value, int | float):
        return money(Decimal(str(value)))
    text = clean_text(value)
    if text in ("", "-"):
        return None
    negative = False
    upper = text.upper()
    if upper.endswith("CR"):
        negative, upper = True, upper[:-2].strip()
    elif upper.endswith("DR"):
        upper = upper[:-2].strip()
    if upper.startswith("(") and upper.endswith(")"):
        negative, upper = not negative, upper[1:-1].strip()
    upper = _CURRENCY.sub("", upper).replace(",", "").replace(" ", "")
    if upper.startswith("-"):
        negative, upper = not negative, upper[1:]
    elif upper.endswith("-"):
        negative, upper = not negative, upper[:-1]
    elif upper.startswith("+"):
        upper = upper[1:]
    if not _NUMBER.match(upper):
        raise CellError("AMOUNT_INVALID")
    try:
        amount = Decimal(upper)
    except InvalidOperation as exc:  # pragma: no cover - guarded by the regex
        raise CellError("AMOUNT_INVALID") from exc
    return money(-amount if negative else amount)


def parse_rate(value: Any) -> Decimal | None:
    if value is None or is_blank(value):
        return None
    text = clean_text(value).rstrip("%").strip() if isinstance(value, str) else value
    amount = parse_amount(text)
    if amount is None or amount < 0 or amount > 100:
        raise CellError("RATE_INVALID")
    return amount


# --- Dates -----------------------------------------------------------------------------

_TIME_SUFFIX = re.compile(r"^(.*?)[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(\s*[AaPp][Mm])?$")
_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$")
_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_NAMED_MONTH_FORMATS = (
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d %b %Y",
    "%d %b %y",
    "%d/%b/%Y",
    "%d-%B-%Y",
    "%d %B %Y",
    "%d.%b.%Y",
)


@dataclass(frozen=True)
class ParsedDate:
    value: date
    ambiguous: bool = False


def _year(text: str) -> int:
    year = int(text)
    return 2000 + year if len(text) == 2 else year


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(value: Any, period: tuple[int, int] | None = None) -> ParsedDate | None:
    """Parse a date, day-first (Indian order). ``None`` for a blank cell.

    ``period`` is (year, month) of the run. A numeric date is flagged ``ambiguous`` when
    the day-first reading falls outside the period month but the month-first reading falls
    inside it, i.e. when the order probably matters (IMP-11).
    """
    if is_error(value):
        raise CellError("EXCEL_ERROR_CELL")
    if value is None:
        return None
    if isinstance(value, datetime):
        return ParsedDate(value.date())
    if isinstance(value, date):
        return ParsedDate(value)
    if isinstance(value, int | float) and not isinstance(value, bool):
        if 1 <= value <= 80000:
            return ParsedDate(EXCEL_EPOCH + timedelta(days=int(value)))
        raise CellError("DATE_INVALID")
    text = clean_text(value)
    if not text:
        return None
    time_match = _TIME_SUFFIX.match(text)
    if time_match:
        text = time_match.group(1).strip()
    if text.isdigit() and 20000 <= int(text) <= 80000:
        return ParsedDate(EXCEL_EPOCH + timedelta(days=int(text)))
    iso = _ISO.match(text)
    if iso:
        parsed = _safe_date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        if parsed:
            return ParsedDate(parsed)
        raise CellError("DATE_INVALID")
    dmy = _DMY.match(text)
    if dmy:
        day, month, year = int(dmy.group(1)), int(dmy.group(2)), _year(dmy.group(3))
        parsed = _safe_date(year, month, day)
        if parsed is None:
            raise CellError("DATE_INVALID")
        ambiguous = False
        if period and day <= 12 and day != month:
            swapped = _safe_date(year, day, month)
            in_period = (parsed.year, parsed.month) == period
            ambiguous = swapped is not None and not in_period and (year, day) == period
        return ParsedDate(parsed, ambiguous)
    for fmt in _NAMED_MONTH_FORMATS:
        try:
            return ParsedDate(datetime.strptime(text, fmt).date())
        except ValueError:
            continue
    raise CellError("DATE_INVALID")


def financial_year(value: date) -> str:
    """Indian financial year, April-March: 2026-11-04 -> '2026-27'."""
    start = value.year if value.month >= 4 else value.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def parse_flag(value: Any) -> bool | None:
    text = clean_text(value).upper()
    if text in ("Y", "YES", "TRUE", "1"):
        return True
    if text in ("N", "NO", "FALSE", "0", ""):
        return False if text else None
    return None
