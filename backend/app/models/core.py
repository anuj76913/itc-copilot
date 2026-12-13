"""Organisation, users and supplier profiles (arch 7)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Organisation(Base):
    __tablename__ = "organisation"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    buyer_gstins: Mapped[list[str]] = mapped_column(JSON, default=list)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="USER")  # USER | ADMIN
    # scrypt hash "scrypt$n$r$p$salt$hash"; None = cannot sign in (e.g. the local default user).
    password_hash: Mapped[str | None] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierProfile(Base):
    __tablename__ = "supplier_profile"
    __table_args__ = (UniqueConstraint("org_id", "supplier_gstin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"), index=True)
    supplier_gstin: Mapped[str] = mapped_column(String(15))
    name: Mapped[str | None] = mapped_column(String(300))
    files_quarterly: Mapped[bool] = mapped_column(Boolean, default=False)
    files_quarterly_source: Mapped[str | None] = mapped_column(String(20))  # USER | INFERRED
    confirmed_prefixes: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
