"""The canonical invoice shape both sides are converted to (arch 6.1)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.importers.values import financial_year

ZERO = Decimal("0.00")


@dataclass
class RunContext:
    buyer_gstin: str
    period: tuple[int, int]  # (year, month)
    today: date

    @property
    def period_text(self) -> str:
        return f"{self.period[0]}-{self.period[1]:02d}"


@dataclass
class CanonicalInvoice:
    source: str  # BOOKS | PORTAL
    buyer_gstin: str
    supplier_gstin: str | None
    supplier_name: str | None
    invoice_no_raw: str
    invoice_date: date
    doc_type: str  # INVOICE | DEBIT_NOTE | CREDIT_NOTE
    taxable_value: Decimal
    source_row_ref: str
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    invoice_value: Decimal | None = None
    portal_section: str | None = None
    amends_invoice_no: str | None = None
    amends_invoice_date: date | None = None
    reverse_charge: bool = False
    itc_available: bool = True
    itc_unavailable_reason: str | None = None
    tax_computed: bool = False
    tax_heads_known: bool = True
    not_applicable_reason: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def total_tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    @property
    def financial_year(self) -> str:
        return financial_year(self.invoice_date)

    @property
    def supplier_pan(self) -> str | None:
        return self.supplier_gstin[2:12] if self.supplier_gstin else None

    @property
    def value(self) -> Decimal:
        return (
            self.invoice_value
            if self.invoice_value is not None
            else self.taxable_value + self.total_tax
        )
