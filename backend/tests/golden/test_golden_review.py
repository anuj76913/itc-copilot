"""End-to-end review on the golden dataset (Phase 3): upload -> match -> accept green ->
resolve hint -> decide amber/red, until nothing needs action."""

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import BUYER, GOLDEN

GREEN_TAX = "42660.00"  # hand-checked sum of the 9 green rows' tax (see samples expected.json)


def test_full_review_of_golden_01(
    client: TestClient, new_run: Callable[..., dict[str, Any]], upload: Callable[..., Any]
) -> None:
    folder = GOLDEN / "01-core-matching"
    run_id = new_run("2026-11", BUYER)["id"]
    upload(run_id, "purchase_register.csv", (folder / "purchase_register.csv").read_bytes())
    upload(run_id, "gstr2b.json", (folder / "gstr2b.json").read_bytes(), kind="GSTR2B")
    assert client.post(f"/api/runs/{run_id}/match").json()["status"] == "MATCHED"

    summary = client.get(f"/api/runs/{run_id}/summary").json()
    assert summary["green_to_accept"] == 9
    assert summary["green_to_accept_tax"] == GREEN_TAX
    assert summary["needs_action"] == 27  # 14 amber + 13 red

    body = client.post(
        f"/api/runs/{run_id}/decisions/accept-all-green", json={"expected_count": 9}
    ).json()
    assert body["count"] == 9
    assert body["summary"]["safe_to_claim"] == GREEN_TAX

    # Confirm the GSTIN-typo hint (C16): the two unmatched rows become one manual pair.
    rows = client.get(f"/api/runs/{run_id}/rows?page_size=500").json()["items"]
    gstin_hint = next(
        r["hint"] for r in rows if r["hint"] and r["hint"]["hint_type"] == "GSTIN_TYPO"
    )
    paired = client.post(f"/api/runs/{run_id}/hints/{gstin_hint['id']}", json={"confirm": True})
    assert paired.json()["rows"][0]["type"] == "MATCHED"

    # Decide every remaining open row with the rule's own suggestion (no notes needed).
    open_rows = client.get(
        f"/api/runs/{run_id}/rows", params={"needs_action": True, "page_size": 500}
    ).json()["items"]
    for row in open_rows + [paired.json()["rows"][0]]:
        response = client.post(
            f"/api/runs/{run_id}/decisions",
            json={
                "row_ids": [row["id"]],
                "action": row["rule_action"],
                "row_versions": {str(row["id"]): row["row_version"]},
            },
        )
        assert response.status_code == 200, (row["type"], response.text)

    final = client.get(f"/api/runs/{run_id}/summary").json()
    assert final["needs_action"] == 0
    assert final["green_to_accept"] == 0
    assert final["decided"] == final["rows"] - final["not_applicable"]
    # Safe to claim = green 42,660 + rows whose suggestion is also Accept:
    # C16 manual pair 2,700; format-only C02 7,560 + C03 1,980 + C04 3,060; split C20 5,400.
    assert final["safe_to_claim"] == "63360.00"
