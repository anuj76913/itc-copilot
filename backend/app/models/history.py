"""Cross-period open items, the audit log and sign-in sessions (arch 6.10, 6.11, 7; Phase 6)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.core import utcnow


class OpenItem(Base):
    """A books entry still waiting for the supplier when its month was locked (PER-01).

    The next months' runs offer it to matching pass 5. ``status``: OPEN (still waiting),
    MATCHED (found on a later GSTR-2B; ``matched_in_run_id`` set when that month is locked)
    or CLOSED (no longer tracked, e.g. the month was unlocked and changed).
    """

    __tablename__ = "open_item"
    __table_args__ = (UniqueConstraint("invoice_id", "from_run_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    buyer_gstin: Mapped[str] = mapped_column(String(15), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"), index=True)
    from_run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    from_period: Mapped[str] = mapped_column(String(7))
    mismatch_type: Mapped[str] = mapped_column(String(30))
    decision: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="OPEN", index=True)
    matched_in_run_id: Mapped[int | None] = mapped_column(ForeignKey("recon_run.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Append-only record of who did what (arch 6.10). Payloads hold IDs, counts, codes and
    versions; never raw invoice rows or AI prompts (SEC-05). Never updated or deleted."""

    __tablename__ = "audit_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("recon_run.id"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    # Row identity (stable across re-matching), so the trail survives rebuilt rows.
    identity_key: Mapped[str | None] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthSession(Base):
    """A signed-in browser session. Only a SHA-256 hash of the cookie token is stored."""

    __tablename__ = "auth_session"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class ImportToken(Base):
    """A machine credential for the pickup agent (Phase 8). Only good for automatic
    imports; acts on behalf of the admin who created it. Only a SHA-256 hash is stored."""

    __tablename__ = "import_token"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(12))  # shown in lists to tell tokens apart
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
