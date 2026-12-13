"""Match results, the invoices they link, their issues and hints (arch 7)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.core import utcnow
from app.models.runs import MONEY


class MatchResult(Base):
    """One row of the reconciliation grid."""

    __tablename__ = "match_result"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), index=True)  # GREEN|AMBER|RED|GREY
    primary_mismatch_type: Mapped[str] = mapped_column(String(30), index=True)
    rule_action: Mapped[str] = mapped_column(String(10))
    allowed_actions: Mapped[list[str]] = mapped_column(JSON, default=list)
    matched_via: Mapped[str | None] = mapped_column(String(20))
    supplier_gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(300))
    taxable_diff: Mapped[Decimal | None] = mapped_column(MONEY)
    tax_diff: Mapped[Decimal | None] = mapped_column(MONEY)
    portal_lower: Mapped[bool | None] = mapped_column(Boolean)
    facts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    input_hash: Mapped[str] = mapped_column(String(64))
    # Same invoices on the same sides -> same identity, across re-imports (DEC-10).
    identity_key: Mapped[str] = mapped_column(String(64), default="")
    books_tax: Mapped[Decimal | None] = mapped_column(MONEY)
    portal_tax: Mapped[Decimal | None] = mapped_column(MONEY)
    portal_itc_available: Mapped[bool | None] = mapped_column(Boolean)
    current_decision_id: Mapped[int | None] = mapped_column(Integer)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    origin: Mapped[str] = mapped_column(String(10), default="ENGINE")  # ENGINE | MANUAL
    sort_key: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MatchResultInvoice(Base):
    """Invoices in a result. Role: MATCH (paired or leftover), CANDIDATE (ambiguous),
    SUPERSEDED (original replaced by an amendment)."""

    __tablename__ = "match_result_invoice"

    match_result_id: Mapped[int] = mapped_column(
        ForeignKey("match_result.id", ondelete="CASCADE"), primary_key=True
    )
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"), primary_key=True, index=True)
    side: Mapped[str] = mapped_column(String(10))  # BOOKS | PORTAL
    role: Mapped[str] = mapped_column(String(12), default="MATCH")


class MatchIssue(Base):
    __tablename__ = "match_issue"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_result_id: Mapped[int] = mapped_column(
        ForeignKey("match_result.id", ondelete="CASCADE"), index=True
    )
    mismatch_type: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(6))  # INFO | AMBER | RED | GREY
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class MatchHint(Base):
    __tablename__ = "match_hint"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    books_invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"))
    portal_invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"))
    books_result_id: Mapped[int] = mapped_column(ForeignKey("match_result.id", ondelete="CASCADE"))
    portal_result_id: Mapped[int] = mapped_column(ForeignKey("match_result.id", ondelete="CASCADE"))
    hint_type: Mapped[str] = mapped_column(String(20))  # GSTIN_TYPO | NUMBER_TYPO | DOC_TYPE
    status: Mapped[str] = mapped_column(String(10), default="OPEN")
