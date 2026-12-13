from app.importers.mapping import (
    auto_map,
    detect_header,
    header_signature,
    headers_of,
    missing_required,
    resolve_tax_mode,
)
from app.importers.table import Table

CLEAN = [
    "Supplier GSTIN",
    "Supplier Name",
    "Invoice No",
    "Invoice Date",
    "Doc Type",
    "Taxable Value",
    "IGST",
    "CGST",
    "SGST",
    "Cess",
    "Invoice Value",
]
TALLY = [
    "Date",
    "Particulars",
    "Party GSTIN",
    "Voucher Type",
    "Voucher No.",
    "Supplier Invoice No.",
    "Taxable Value",
    "IGST",
    "CGST",
    "SGST",
    "Gross Total",
]


def test_clean_headers_map_completely() -> None:
    mapping = auto_map(CLEAN)
    assert mapping["supplier_gstin"] == "Supplier GSTIN"
    assert mapping["invoice_no"] == "Invoice No"
    assert mapping["invoice_value"] == "Invoice Value"
    assert missing_required(mapping, resolve_tax_mode(mapping)) == []


def test_tally_prefers_supplier_invoice_number_over_voucher_number() -> None:
    mapping = auto_map(TALLY)
    assert mapping["invoice_no"] == "Supplier Invoice No."
    assert mapping["supplier_name"] == "Particulars"
    assert mapping["doc_type"] == "Voucher Type"
    assert "Voucher No." not in mapping.values()


def test_header_found_below_title_rows() -> None:  # IMP-03
    rows: list[list[object]] = [["Demo Buyer"], ["Purchase Register"], [], TALLY, ["x"] * 11]
    table = Table(rows, list(range(1, 6)), "S!")
    assert detect_header(table) == 3


def test_no_header_detected() -> None:
    table = Table([["a", "b"], ["1", "2"]], [1, 2], "line:")
    assert detect_header(table) is None


def test_blank_and_duplicate_headers_get_names() -> None:
    table = Table([["GSTIN", "", "GSTIN"], ["1", "2", "3"]], [1, 2], "line:")
    assert headers_of(table, 0) == ["GSTIN", "Column 2", "GSTIN (2)"]


def test_tax_modes() -> None:  # IMP-21, IMP-22, IMP-23
    assert resolve_tax_mode({"igst": "IGST"}) == "HEADS"
    assert resolve_tax_mode({"cgst_sgst_combined": "CGST+SGST"}) == "COMBINED"
    assert resolve_tax_mode({"total_tax": "Tax"}) == "TOTAL"
    assert resolve_tax_mode({"tax_rate": "Rate"}) == "RATE"
    assert resolve_tax_mode({}) is None
    assert "tax" in missing_required({"invoice_no": "x"}, None)


def test_signature_ignores_case_and_punctuation() -> None:
    assert header_signature(["Invoice No."]) == header_signature(["invoice no"])
    assert header_signature(CLEAN) != header_signature(TALLY)
