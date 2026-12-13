"""Spreadsheet output helpers (SEC-02)."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def safe_cell(value: Any) -> Any:
    """Text that a spreadsheet could run as a formula is prefixed with an apostrophe."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def ist(value: datetime | None) -> str | None:
    """Timestamp as IST text (UX-04, PER-10); stored timestamps are UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(IST).strftime("%d-%m-%Y %H:%M IST")
