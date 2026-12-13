"""The in-memory record the matching engine works on (one per imported invoice)."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from app.importers.values import financial_year


@dataclass(eq=False)
class MatchRecord:
    id: int
    side: str  # BOOKS | PORTAL
    gstin: str | None
    name: str | None
    raw: str
    norm: str | None
    date: dt.date
    doc: str  # INVOICE | DEBIT_NOTE | CREDIT_NOTE
    taxable: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    ref: str = ""
    section: str | None = None
    amends_no: str | None = None
    amends_date: dt.date | None = None
    reverse_charge: bool = False
    itc_available: bool = True
    itc_reason: str | None = None
    heads_known: bool = True
    na_reason: str | None = None

    @property
    def pan(self) -> str | None:
        return self.gstin[2:12] if self.gstin else None

    @property
    def fy(self) -> str:
        return financial_year(self.date)

    @property
    def total_tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    @property
    def is_amendment(self) -> bool:
        return self.amends_no is not None
