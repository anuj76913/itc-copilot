"""Supplier reminders (arch 6.9, 7; edge cases MSG-01 to MSG-09)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.core import utcnow
from app.models.runs import MONEY


class SupplierMessage(Base):
    """A drafted reminder to one supplier GSTIN. The system never sends it; the user
    copies it or opens it in WhatsApp / email."""

    __tablename__ = "supplier_message"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    supplier_gstin: Mapped[str] = mapped_column(String(15), index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(300))
    # Rows covered, by identity (survives re-matching) plus display facts (MSG-08 history).
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    invoice_count: Mapped[int] = mapped_column(Integer)
    total_tax: Mapped[Decimal] = mapped_column(MONEY)
    whatsapp_text: Mapped[str] = mapped_column(String(2000))
    email_subject: Mapped[str] = mapped_column(String(200))
    email_body: Mapped[str] = mapped_column(String(8000))
    final_whatsapp_text: Mapped[str | None] = mapped_column(String(4000))
    final_email_subject: Mapped[str | None] = mapped_column(String(200))
    final_email_body: Mapped[str | None] = mapped_column(String(8000))
    channel: Mapped[str | None] = mapped_column(String(10))  # WHATSAPP | EMAIL
    status: Mapped[str] = mapped_column(String(12), default="DRAFTED")
    # DRAFTED | COPIED (sent by the user) | RESOLVED | NOT_NEEDED
    source: Mapped[str] = mapped_column(String(10), default="TEMPLATE")  # AI | TEMPLATE
    fallback_reason: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
