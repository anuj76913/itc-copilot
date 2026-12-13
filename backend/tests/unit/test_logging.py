import json
import logging

import pytest

from app.common.gstin import build_gstin
from app.logging_config import REDACTED, JsonFormatter, mask_gstins

GSTIN = build_gstin("27", "ZZZCA0001A")


def _format(record: logging.LogRecord) -> dict[str, object]:
    return json.loads(JsonFormatter().format(record))  # type: ignore[no-any-return]


def _record(msg: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, (), None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_gstin_masked_in_message() -> None:
    out = _format(_record(f"supplier {GSTIN} not found"))
    assert GSTIN not in str(out["msg"])
    assert str(out["msg"]).startswith("supplier 27**********")


def test_raw_data_fields_are_dropped() -> None:
    out = _format(_record("parsed", run_id=7, count=120, row={"invoice_no": "INV-1"}, prompt="x"))
    assert out["run_id"] == 7
    assert out["count"] == 120
    assert out["row"] == REDACTED
    assert out["prompt"] == REDACTED


def test_gstin_masked_in_extra_fields() -> None:
    out = _format(_record("lookup", supplier=GSTIN))
    assert out["supplier"] == mask_gstins(GSTIN)
    assert GSTIN not in json.dumps(out)


@pytest.mark.parametrize("text", ["INV-1001", "27-11-2026", "Rs 1,08,000.00"])
def test_non_gstin_text_unchanged(text: str) -> None:
    assert mask_gstins(text) == text
