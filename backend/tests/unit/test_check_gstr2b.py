"""The GSTR-2B format checker reports structure only, never values (D3; Phase 7)."""

import json

from scripts.check_gstr2b import check, render
from tests.conftest import GOLDEN


def test_golden_file_parses_and_report_holds_no_values() -> None:
    data = (GOLDEN / "01-core-matching" / "gstr2b.json").read_bytes()
    report = check(data)
    assert report["parser"]["ok"] and report["parser"]["documents"] == 34
    assert report["parser"]["parsed_by_section"]["b2b"] == 29
    assert "pos" in report["keys_not_read"] and "inum" not in report["keys_not_read"]
    text = render(report) + json.dumps(report)
    document = json.loads(data)
    secrets = {document["data"]["gstin"]}
    for supplier in document["data"]["docdata"]["b2b"]:
        secrets.add(supplier["ctin"])
        secrets.add(supplier["trdnm"])
        secrets.update(inv["inum"] for inv in supplier["inv"])
    leaked = sorted(s for s in secrets if s and s in text)
    assert leaked == []


def test_unexpected_format_is_reported_with_a_path_only() -> None:
    document = json.loads((GOLDEN / "01-core-matching" / "gstr2b.json").read_bytes())
    document["data"]["docdata"]["b2b"][0]["inv"][0]["items"] = "oops"
    report = check(json.dumps(document).encode())
    assert report["parser"]["ok"] is False and "items" in report["parser"]["problem"]
    assert check(b"{not json")["readable"] is False
    bad_period = check(json.dumps({"data": {"rtnprd": "2026-11"}}).encode())
    assert bad_period["parser"]["problem"] == "data.rtnprd is not MMYYYY"
