"""Reconciliation runs, uploaded files, mapping templates and canonical invoices (arch 7)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.core import utcnow

MONEY = Numeric(14, 2, asdecimal=True)


class ReconRun(Base):
    __tablename__ = "recon_run"
    __table_args__ = (UniqueConstraint("org_id", "buyer_gstin", "return_period", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    buyer_gstin: Mapped[str] = mapped_column(String(15))
    return_period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    version: Mapped[int] = mapped_column(Integer, default=1)
    previous_run_id: Mapped[int | None] = mapped_column(ForeignKey("recon_run.id"))
    status: Mapped[str] = mapped_column(String(20), default="IMPORTED")
    rule_table_version: Mapped[str | None] = mapped_column(String(40))
    # Matching state (Phase 2): progress for background runs, stats and the sanity warning.
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    match_progress: Mapped[int] = mapped_column(Integer, default=0)
    match_error: Mapped[str | None] = mapped_column(String(500))
    match_stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sanity_warning: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    sanity_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    # AI explanations (Phase 4): OFF | QUEUED | RUNNING | PAUSED | DONE | FAILED
    ai_status: Mapped[str] = mapped_column(String(10), default="OFF")
    ai_total: Mapped[int] = mapped_column(Integer, default=0)
    ai_done: Mapped[int] = mapped_column(Integer, default=0)
    ai_message: Mapped[str | None] = mapped_column(String(300))
    locked_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unlocked_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    unlocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unlock_reason: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MappingTemplate(Base):
    """Saved column mapping, applied automatically to files with the same headers."""

    __tablename__ = "mapping_template"
    __table_args__ = (UniqueConstraint("org_id", "header_signature"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    header_signature: Mapped[str] = mapped_column(String(64))
    sheet_name: Mapped[str | None] = mapped_column(String(200))
    mapping: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SourceFile(Base):
    __tablename__ = "source_file"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # PURCHASE_REGISTER | GSTR2B
    original_name: Mapped[str] = mapped_column(String(255))
    storage_id: Mapped[str] = mapped_column(String(64), unique=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    file_format: Mapped[str] = mapped_column(String(10))  # CSV | XLSX | XLS | JSON
    sheet_name: Mapped[str | None] = mapped_column(String(200))
    header_row: Mapped[int | None] = mapped_column(Integer)
    encoding: Mapped[str | None] = mapped_column(String(20))
    delimiter: Mapped[str | None] = mapped_column(String(4))
    mapping: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    mapping_template_id: Mapped[int | None] = mapped_column(ForeignKey("mapping_template.id"))
    mapping_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20))  # NEEDS_MAPPING | PARSED
    import_report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey("source_file.id"))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invoice(Base):
    """Canonical invoice shape (arch 6.1). Both books and portal records use it."""

    __tablename__ = "invoice"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    source_file_id: Mapped[int] = mapped_column(ForeignKey("source_file.id"), index=True)
    source: Mapped[str] = mapped_column(String(10))  # BOOKS | PORTAL
    buyer_gstin: Mapped[str] = mapped_column(String(15))
    supplier_gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    supplier_pan: Mapped[str | None] = mapped_column(String(10))
    supplier_name: Mapped[str | None] = mapped_column(String(300))
    invoice_no_raw: Mapped[str] = mapped_column(String(100))
    invoice_no_norm: Mapped[str | None] = mapped_column(String(100))  # filled in Phase 2
    invoice_date: Mapped[date] = mapped_column(Date)
    financial_year: Mapped[str] = mapped_column(String(7))
    doc_type: Mapped[str] = mapped_column(String(15))  # INVOICE | DEBIT_NOTE | CREDIT_NOTE
    portal_section: Mapped[str | None] = mapped_column(String(10))
    amends_invoice_no: Mapped[str | None] = mapped_column(String(100))
    amends_invoice_date: Mapped[date | None] = mapped_column(Date)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    itc_available: Mapped[bool] = mapped_column(Boolean, default=True)
    itc_unavailable_reason: Mapped[str | None] = mapped_column(String(200))
    taxable_value: Mapped[Decimal] = mapped_column(MONEY)
    igst: Mapped[Decimal] = mapped_column(MONEY)
    cgst: Mapped[Decimal] = mapped_column(MONEY)
    sgst: Mapped[Decimal] = mapped_column(MONEY)
    cess: Mapped[Decimal] = mapped_column(MONEY)
    total_tax: Mapped[Decimal] = mapped_column(MONEY)
    invoice_value: Mapped[Decimal] = mapped_column(MONEY)
    tax_computed: Mapped[bool] = mapped_column(Boolean, default=False)
    tax_heads_known: Mapped[bool] = mapped_column(Boolean, default=True)
    not_applicable_reason: Mapped[str | None] = mapped_column(String(40))
    source_row_ref: Mapped[str] = mapped_column(String(300))
    validation_warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
