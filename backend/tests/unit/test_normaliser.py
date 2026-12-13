import pytest

from app.matching.normaliser import lookalike_key, normalise_invoice_no, raw_key


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # NRM-01: one invoice, many formats
        ("INV/001/24-25", "1"),
        ("INV-0001", "1"),
        ("0001", "1"),
        ("1", "1"),
        ("inv 0001", "1"),
        ("INV/045/26-27", "45"),
        ("INVOICE-12", "12"),
        ("TAX/7", "7"),
        ("BILL_99", "99"),
        # NRM-02 / FY stripping only with a separator at start or end
        ("BP/7/25-26", "BP7"),
        ("BP/7/2025-26", "BP7"),
        ("FY24-25/0012", "12"),
        ("24-25/12", "12"),
        # NRM-07: a standalone year is part of the number
        ("GST/2024/45", "202445"),
        ("2024", "2024"),
        ("INV-12-34", "1234"),  # 12-34 is not a financial year
        # NRM-04: unknown letter prefixes are kept, series stay distinct
        ("A-12", "A12"),
        ("B-12", "B12"),
        ("INVA-5", "INVA5"),  # "INV" followed by a letter is not the INV prefix
        # NRM-08: leading zeros only from the start; zeros inside kept
        ("A0012B", "A0012B"),
        ("00A12", "A12"),
        ("0045", "45"),
        # NRM-06: all zeros
        ("0000", "0"),
        ("INV-000", "0"),
        # NRM-11: suffixes kept
        ("45/A", "45A"),
        ("45-R1", "45R1"),
        # NRM-09: look-alikes are never changed
        ("INV-1O1", "1O1"),
        # IMP-13 leftovers: invisible characters
        ("OS-3​004", "OS3004"),
    ],
)
def test_normalise(raw: str, expected: str) -> None:
    assert normalise_invoice_no(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "INV", "INV-", "---", None])
def test_empty_after_normalisation_has_no_key(raw: str | None) -> None:  # NRM-05
    assert normalise_invoice_no(raw) is None


def test_supplier_prefixes_only_when_confirmed() -> None:  # NRM-10
    assert normalise_invoice_no("ASW/0012") == "ASW0012"  # zeros inside are kept
    assert normalise_invoice_no("ASW/0012", ["asw"]) == "12"


def test_raw_key_and_lookalikes() -> None:
    assert raw_key(" inv-1 ") == "INV-1"
    assert lookalike_key("1O1") == lookalike_key("101")
    assert lookalike_key(None) is None
