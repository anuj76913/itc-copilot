from datetime import date, datetime
from decimal import Decimal

import pytest

from app.importers.values import (
    CellError,
    ErrorCell,
    clean_text,
    financial_year,
    parse_amount,
    parse_date,
    parse_flag,
    parse_rate,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,08,000.00", "108000.00"),  # IMP-09 Indian grouping
        ("Rs 54,000", "54000.00"),
        ("Rs. 54,000", "54000.00"),
        ("₹ 20,000.00", "20000.00"),
        ("INR 1,500", "1500.00"),
        ("12,34,56,789.5", "123456789.50"),
        ("(5,000.00)", "-5000.00"),  # IMP-10 negatives
        ("-500", "-500.00"),
        ("500-", "-500.00"),
        ("450.00 Cr", "-450.00"),
        ("450.00 Dr", "450.00"),
        ("2000.00-", "-2000.00"),
        ("+75", "75.00"),
        (".5", "0.50"),
        (1800, "1800.00"),
        (12.345, "12.35"),
        (Decimal("7.005"), "7.01"),
        (" 1,000​", "1000.00"),  # IMP-13 invisible characters
    ],
)
def test_parse_amount(raw: object, expected: str) -> None:
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, "", "  ", "-"])
def test_blank_amount_is_none(raw: object) -> None:
    assert parse_amount(raw) is None


@pytest.mark.parametrize("raw", ["abc", "12.3.4", "1,2a", True])
def test_bad_amount(raw: object) -> None:
    with pytest.raises(CellError) as exc:
        parse_amount(raw)
    assert exc.value.code == "AMOUNT_INVALID"


@pytest.mark.parametrize("raw", ["#N/A", "#REF!", ErrorCell("#DIV/0!")])
def test_excel_error_cells(raw: object) -> None:  # IMP-12
    with pytest.raises(CellError) as exc:
        parse_amount(raw)
    assert exc.value.code == "EXCEL_ERROR_CELL"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("04-11-2026", date(2026, 11, 4)),
        ("05/11/26", date(2026, 11, 5)),
        ("12.11.2026", date(2026, 11, 12)),
        ("6-Nov-2026", date(2026, 11, 6)),
        ("6 Nov 2026", date(2026, 11, 6)),
        ("6-November-2026", date(2026, 11, 6)),
        ("2026-11-04", date(2026, 11, 4)),
        ("11-11-2026 14:35", date(2026, 11, 11)),
        ("11/11/2026 2:35 PM", date(2026, 11, 11)),
        (46333, date(2026, 11, 7)),  # Excel serial
        ("46333", date(2026, 11, 7)),
        (datetime(2026, 11, 4, 10, 0), date(2026, 11, 4)),
        (date(2026, 11, 4), date(2026, 11, 4)),
    ],
)
def test_parse_date(raw: object, expected: date) -> None:
    parsed = parse_date(raw)
    assert parsed is not None
    assert parsed.value == expected


@pytest.mark.parametrize("raw", ["31-02-2026", "2026-13-01", "tomorrow", "99/99/99", -5])
def test_bad_date(raw: object) -> None:
    with pytest.raises(CellError):
        parse_date(raw)


def test_ambiguous_date_only_when_order_matters() -> None:
    # Run period November 2026. "03/11/2026" read day-first is 3 Nov: inside the period.
    parsed = parse_date("03/11/2026", (2026, 11))
    assert parsed is not None
    assert parsed.ambiguous is False
    # "11/03/2026" day-first is 11 March (outside); month-first is 3 Nov (inside): flag it.
    parsed = parse_date("11/03/2026", (2026, 11))
    assert parsed is not None
    assert parsed.value == date(2026, 3, 11)
    assert parsed.ambiguous is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("'0045", "0045"),
        ("OS-3​004", "OS-3004"),
        ("  Alpha  Steel ", "Alpha Steel"),
        (45.0, "45"),
        ("A\x07B", "AB"),
        (None, ""),
    ],
)
def test_clean_text(raw: object, expected: str) -> None:
    assert clean_text(raw) == expected


def test_financial_year() -> None:
    assert financial_year(date(2026, 3, 31)) == "2025-26"
    assert financial_year(date(2026, 4, 1)) == "2026-27"
    assert financial_year(date(2099, 12, 1)) == "2099-00"


def test_flags_and_rates() -> None:
    assert parse_flag("Yes") is True
    assert parse_flag("n") is False
    assert parse_flag("") is None
    assert parse_rate("18%") == Decimal("18.00")
    with pytest.raises(CellError):
        parse_rate("150")
