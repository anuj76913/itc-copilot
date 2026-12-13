"""Tally XML export -> Purchase Register table (Phase 8; arch 15 "auto-import from Tally").

Reads the XML Tally produces for vouchers (Day Book / voucher export, or the response of
Tally's XML server) and turns each purchase-side voucher into one row with the standard
column names. The normal Purchase Register pipeline (header detection, mapping, value
parsing, validation, import report) then applies unchanged.

Per voucher:
- Supplier invoice number = REFERENCE (Tally's "Supplier Invoice No."); its date =
  REFERENCEDATE, else the voucher DATE. The voucher number is kept as its own column.
- Supplier = PARTYLEDGERNAME (or PARTYNAME); GSTIN = PARTYGSTIN.
- Amounts from the voucher's own ledger entries, by ledger name: the party ledger is the
  invoice value; IGST / CGST / SGST or UTGST / cess ledgers are the tax heads; round-off
  ledgers are ignored; every other ledger, plus inventory lines, is taxable value.
- Voucher types (draft, D11): Purchase -> Invoice; Debit Note (a purchase return, matched by
  the supplier's credit note) -> Credit Note; Credit Note (a supplier's debit note) ->
  Debit Note. Other types, cancelled and optional vouchers are skipped and counted.

Safety: parsed with defusedxml (no DTDs, entities or external references); control
characters that Tally sometimes writes as character references are removed first.
"""

import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree.ElementTree import Element  # noqa: S405 - type only; parsing uses defusedxml

from defusedxml import ElementTree as SafeET  # type: ignore[import-untyped]

from app.importers.files import FileRejected
from app.importers.table import Source, Table, _too_many_rows

HEADERS = [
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
    "Voucher No",
    "Voucher Type",
]
SHEET = "Tally vouchers"
VOUCHER_TYPES = (  # first match wins, on the upper-cased voucher type name
    ("DEBIT NOTE", "Credit Note"),
    ("CREDIT NOTE", "Debit Note"),
    ("PURCHASE", "Invoice"),
)
# Character references to control characters (XML 1.0 forbids them; Tally writes e.g. &#4;).
_CONTROL_REFS = re.compile(
    r"&#(?:x0*(?:[0-8bcef]|1[0-9a-f])|0*(?:[0-8]|1[1-2]|1[4-9]|2[0-9]|3[01]));", re.IGNORECASE
)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_DECLARED_ENCODING = re.compile(r"(<\?xml[^>]*?encoding=)([\"'])[^\"']*\2", re.IGNORECASE)
_HEADS = (
    ("IGST", re.compile(r"\bIGST\b|INTEGRATED")),
    ("CGST", re.compile(r"\bCGST\b|CENTRAL (GST|TAX)")),
    ("SGST", re.compile(r"\b(SGST|UTGST)\b|STATE (GST|TAX)|UT (GST|TAX)")),
    ("Cess", re.compile(r"\bCESS\b")),
)
_ROUND_OFF = re.compile(r"ROUND(ING)?\s*-?\s*OFF|ROUNDING")
_LEDGER_TAGS = ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST")
_INVENTORY_TAGS = ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST")


def _decode(data: bytes) -> str:
    """Tally writes UTF-8 or UTF-16 (usually with a byte-order mark)."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if b"\x00" in data[:200]:  # UTF-16 without a byte-order mark
        return data.decode("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be", errors="replace")
    return data.decode("utf-8", errors="replace")


def looks_like_tally(data: bytes) -> bool:
    head = _decode(data[:8192]).upper()
    return "<ENVELOPE" in head or "<TALLYMESSAGE" in head or "<VOUCHER" in head


def _text(element: Element, tag: str) -> str:
    child = element.find(tag)
    return (child.text or "").strip() if child is not None and child.text else ""


def _amount(text: str) -> Decimal:
    cleaned = text.replace(",", "").strip()
    # Tally writes foreign-currency amounts as "1000.00 @ ..."; keep the first number.
    cleaned = cleaned.split("@", 1)[0].split()[0] if cleaned else "0"
    try:
        return abs(Decimal(cleaned))
    except InvalidOperation:
        return Decimal(0)


def _date(text: str) -> str:
    digits = re.sub(r"\D", "", text)
    if len(digits) == 8:
        return f"{digits[6:8]}-{digits[4:6]}-{digits[0:4]}"
    return text


def _doc_type(voucher_type: str) -> str | None:
    upper = voucher_type.upper()
    return next((doc for key, doc in VOUCHER_TYPES if key in upper), None)


def _yes(element: Element, tag: str) -> bool:
    return _text(element, tag).upper() == "YES"


def _parse(data: bytes) -> Element:
    try:
        text = _decode(data)
    except UnicodeDecodeError as exc:
        raise FileRejected(
            "FILE_DAMAGED", "The Tally XML file could not be read. Export it again."
        ) from exc
    text = _CONTROL_CHARS.sub("", _CONTROL_REFS.sub("", text))
    cleaned = _DECLARED_ENCODING.sub(r"\1\2utf-8\2", text).encode("utf-8")
    try:
        root: Element = SafeET.fromstring(cleaned, forbid_dtd=True)
    except Exception as exc:
        if type(exc).__module__.startswith("defusedxml"):
            raise FileRejected(
                "UNSAFE_FILE", "The XML file has unsafe content and was refused."
            ) from exc
        raise FileRejected(
            "FILE_DAMAGED", "The Tally XML file could not be read. Export it again."
        ) from exc
    return root


def _voucher_row(voucher: Element, ledgers: Counter[str]) -> list[Any]:
    party = _text(voucher, "PARTYLEDGERNAME") or _text(voucher, "PARTYNAME")
    heads = {"IGST": Decimal(0), "CGST": Decimal(0), "SGST": Decimal(0), "Cess": Decimal(0)}
    taxable = Decimal(0)
    invoice_value = Decimal(0)
    for tag in _LEDGER_TAGS:
        for entry in voucher.findall(tag):
            name = _text(entry, "LEDGERNAME")
            amount = _amount(_text(entry, "AMOUNT"))
            upper = name.upper()
            if _yes(entry, "ISPARTYLEDGER") or (party and name == party):
                invoice_value += amount
                ledgers[f"invoice value: {name}"] += 1
                continue
            head = next((h for h, pattern in _HEADS if pattern.search(upper)), None)
            if head:
                heads[head] += amount
                ledgers[f"{head}: {name}"] += 1
            elif _ROUND_OFF.search(upper):
                ledgers[f"ignored (round off): {name}"] += 1
            else:
                taxable += amount
                ledgers[f"taxable: {name}"] += 1
    for tag in _INVENTORY_TAGS:
        for entry in voucher.findall(tag):
            taxable += _amount(_text(entry, "AMOUNT"))
            ledgers["taxable: inventory lines"] += 1
    voucher_type = _text(voucher, "VOUCHERTYPENAME") or voucher.get("VCHTYPE", "")
    reference_date = _text(voucher, "REFERENCEDATE") or _text(voucher, "DATE")
    return [
        _text(voucher, "PARTYGSTIN") or _text(voucher, "GSTREGISTRATIONNUMBER"),
        party,
        _text(voucher, "REFERENCE"),
        _date(reference_date),
        _doc_type(voucher_type),
        str(taxable),
        str(heads["IGST"]),
        str(heads["CGST"]),
        str(heads["SGST"]),
        str(heads["Cess"]),
        str(invoice_value),
        _text(voucher, "VOUCHERNUMBER"),
        voucher_type,
    ]


def open_tally_xml(data: bytes, max_rows: int) -> Source:
    root = _parse(data)
    vouchers = [root] if root.tag == "VOUCHER" else list(root.iter("VOUCHER"))
    if not vouchers:
        raise FileRejected("EMPTY_FILE", "No vouchers found in the Tally XML file.")
    rows: list[list[Any]] = [list(HEADERS)]
    numbers = [0]
    skipped: Counter[str] = Counter()
    ledgers: Counter[str] = Counter()
    for index, voucher in enumerate(vouchers, start=1):
        voucher_type = _text(voucher, "VOUCHERTYPENAME") or voucher.get("VCHTYPE", "")
        if (
            _yes(voucher, "ISCANCELLED")
            or _yes(voucher, "ISOPTIONAL")
            or _yes(voucher, "ISDELETED")
        ):
            skipped["cancelled or optional"] += 1
            continue
        if _doc_type(voucher_type) is None:
            skipped[voucher_type or "unknown type"] += 1
            continue
        rows.append(_voucher_row(voucher, ledgers))
        numbers.append(index)
        _too_many_rows(len(rows), max_rows)
    if len(rows) == 1:
        raise FileRejected(
            "EMPTY_FILE",
            "No purchase vouchers found in the Tally XML file "
            f"({sum(skipped.values())} other vouchers skipped).",
        )
    table = Table(rows, numbers, "voucher:")
    extra = {
        "tally": {
            "vouchers": len(vouchers),
            "imported": len(rows) - 1,
            "skipped": dict(skipped),
            "ledgers": dict(sorted(ledgers.items())),
        }
    }
    return Source("XML", [SHEET], lambda _sheet: table, extra=extra)
