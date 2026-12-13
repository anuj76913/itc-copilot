"""Structured JSON logging that never writes raw invoice data (edge case SEC-05).

Two protections:
1. Extra fields whose names suggest raw data (rows, invoices, prompts, payloads) are
   dropped and replaced with a marker.
2. Anything that looks like a GSTIN is masked in the message and in kept fields,
   e.g. ``27ZZZCA0001A1Z5`` -> ``27**********1Z5``.

Log IDs and counts instead of data: ``log.info("rows parsed", extra={"run_id": id, "count": n})``.
"""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

GSTIN_PATTERN = re.compile(r"\b(\d{2})[A-Z]{5}\d{4}[A-Z]([1-9A-Z]Z[0-9A-Z])\b")

# Extra-field names that must never be logged (raw invoice data or AI prompts).
DENYLISTED_FIELDS = frozenset(
    {
        "row",
        "rows",
        "invoice",
        "invoices",
        "record",
        "records",
        "prompt",
        "messages",
        "payload",
        "content",
        "file_content",
        "raw",
    }
)

# Attributes every LogRecord has; anything else was passed via ``extra=``.
_STANDARD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys() | {"message", "asctime"}
)

REDACTED = "[redacted]"


def mask_gstins(text: str) -> str:
    return GSTIN_PATTERN.sub(lambda m: f"{m.group(1)}{'*' * 10}{m.group(2)}", text)


def _clean_value(value: Any) -> Any:
    if isinstance(value, str):
        return mask_gstins(value)
    if isinstance(value, int | float | bool) or value is None:
        return value
    return mask_gstins(str(value))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": mask_gstins(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            entry[key] = REDACTED if key.lower() in DENYLISTED_FIELDS else _clean_value(value)
        if record.exc_info:
            entry["exc"] = mask_gstins(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = []
        uv_logger.propagate = True
