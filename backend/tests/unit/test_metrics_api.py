"""Pilot metrics dashboard, weekly AI review and organisation settings (arch 12; Phase 7)."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import update

from app.db import get_session_factory
from app.models import User
from app.services.metrics import active_minutes
from tests.unit.test_periods_api import OCT_BOOKS, OCT_PORTAL, NewRun, Upload, decide, month, rows


def test_active_review_time_ignores_long_breaks() -> None:
    start = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    times = [
        start,
        start + timedelta(minutes=5),
        start + timedelta(minutes=12),
        start + timedelta(hours=3),
        start + timedelta(hours=3, minutes=4),
    ]
    # 12 minutes + 1 for the first session; 1 + 4 for the second.
    assert active_minutes(times) == 18.0
    assert active_minutes([]) == 0.0


def test_dashboard_after_a_reconciled_month(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    by_no = rows(client, run_id)
    message = client.post(
        f"/api/runs/{run_id}/supplier-messages", json={"row_ids": [by_no["B-1"]["id"]]}
    ).json()
    client.patch(f"/api/supplier-messages/{message['id']}", json={"status": "COPIED"})
    decide(client, run_id, by_no["A-1"], "ACCEPT")
    decide(client, run_id, by_no["B-1"], "ACCEPT")  # supplier fixed it: reminder resolved
    assert (
        client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True}).status_code == 200
    )

    data = client.get("/api/metrics").json()
    timing = data["time_to_reconcile"]
    assert timing["locked_runs"] == 1 and timing["per_run"][0]["active_review_minutes"] >= 1
    followed = data["suggestions_followed"]
    assert followed["decided"] == 1  # B-1 is Red; A-1 is Green
    assert followed["followed_rate"] == 0.0  # Accept went against "keep pending"
    assert followed["template"]["decided"] == 1 and followed["ai"]["decided"] == 0
    recovered = data["recovered_after_reminders"]
    assert recovered["reminders"] == 1 and recovered["reminders_sent"] == 1
    assert recovered["resolved_same_month_items"] == 1
    assert recovered["same_month_tax"] == "450.00"  # B-1 portal tax (2500 x 18%)
    review = data["review"]
    assert review["carried_forward_items"] == 1 and review["carry_forward_match_rate"] == 0.0
    assert data["files"]["files"] == 2 and data["files"]["most_rows"] == 3
    assert data["ai"]["ai_explained"] == 0

    later = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
    assert client.get(f"/api/metrics?since={later}").json()["review"]["runs"] == 0


def test_ai_review_and_admin_only(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    review = client.get("/api/metrics/ai-review").json()
    assert review["not_helpful"] == [] and review["fallbacks"]["count"] == 0
    with get_session_factory()() as session:
        session.execute(update(User).values(role="USER"))
        session.commit()
    assert client.get("/api/metrics").status_code == 403
    assert client.get("/api/metrics/ai-review").status_code == 403
    assert client.patch("/api/organisation", json={"name": "Acme"}).status_code == 403
    assert client.get("/api/organisation").status_code == 200


def test_organisation_name_is_used_in_reminders(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    updated = client.patch("/api/organisation", json={"name": "  Acme Traders  "}).json()
    assert updated["name"] == "Acme Traders"
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    assert client.get("/api/organisation").json()["buyer_gstins"]
    message = client.post(
        f"/api/runs/{run_id}/supplier-messages",
        json={"row_ids": [rows(client, run_id)["B-1"]["id"]]},
    ).json()
    assert "Acme Traders" in message["email_body"]
    assert client.patch("/api/organisation", json={"name": "A"}).status_code == 422
