"""Pairing corrections (MAT-09 to MAT-11) and hint confirm / dismiss."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.common.gstin import build_gstin
from tests.unit.test_decisions_api import S1, books, portal

S1_KA = build_gstin("29", "ZZZCA0001A")  # same PAN as S1, another state
S1_TN = build_gstin("33", "ZZZCA0001A")
NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


@pytest.fixture
def setup(client: TestClient, new_run: NewRun, upload: Upload) -> Callable[..., int]:
    def make(book_rows: list[tuple[str, str, str]], portal_rows: list[tuple[str, str, str]]) -> int:
        run = new_run()
        upload(run["id"], "books.csv", books(book_rows))
        upload(run["id"], "gstr2b.json", portal(portal_rows), kind="GSTR2B")
        assert client.post(f"/api/runs/{run['id']}/match").status_code == 200
        return int(run["id"])

    return make


def all_rows(client: TestClient, run_id: int) -> list[dict[str, Any]]:
    return client.get(f"/api/runs/{run_id}/rows?page_size=500").json()["items"]  # type: ignore[no-any-return]


def types(client: TestClient, run_id: int) -> list[str]:
    return sorted(r["type"] for r in all_rows(client, run_id))


def test_confirm_number_typo_hint_pairs_rows(client: TestClient, setup: Callable[..., int]) -> None:
    run_id = setup([(S1, "4512", "1000")], [(S1, "4521", "1000")])
    row = next(r for r in all_rows(client, run_id) if r["hint"])
    body = client.post(
        f"/api/runs/{run_id}/hints/{row['hint']['id']}", json={"confirm": True}
    ).json()
    (paired,) = body["rows"]
    assert paired["status"] == "GREEN"
    assert paired["origin"] == "MANUAL"
    assert "MANUAL_MATCH" in paired["info"]
    assert "matched these invoices by hand" in paired["suggestion"]["explanation"]
    assert types(client, run_id) == ["MATCHED"]


def test_dismiss_hint_leaves_plain_unmatched_rows(
    client: TestClient, setup: Callable[..., int]
) -> None:
    run_id = setup([(S1, "4512", "1000")], [(S1, "4521", "1000")])
    hint_id = next(r for r in all_rows(client, run_id) if r["hint"])["hint"]["id"]
    client.post(f"/api/runs/{run_id}/hints/{hint_id}", json={"confirm": False})
    assert types(client, run_id) == ["MISSING_IN_BOOKS", "MISSING_ON_PORTAL"]
    assert all(r["hint"] is None for r in all_rows(client, run_id))


def test_unpair_then_manual_pair(
    client: TestClient, setup: Callable[..., int]
) -> None:  # MAT-10/11
    run_id = setup([(S1, "INV-1", "1000")], [(S1, "INV-1", "1000")])
    (pair,) = all_rows(client, run_id)
    client.post(f"/api/runs/{run_id}/rows/{pair['id']}/unpair")
    assert types(client, run_id) == ["MISSING_IN_BOOKS", "MISSING_ON_PORTAL"]

    books_row = next(r for r in all_rows(client, run_id) if r["books"])
    portal_row = next(r for r in all_rows(client, run_id) if r["portal"])
    candidates = client.get(f"/api/runs/{run_id}/rows/{books_row['id']}/pair-candidates").json()
    assert [c["id"] for c in candidates] == [portal_row["id"]]

    url = f"/api/runs/{run_id}/rows/{books_row['id']}/pair"
    invoice_ids = [books_row["books"][0]["id"], portal_row["portal"][0]["id"]]
    no_note = client.post(url, json={"invoice_ids": invoice_ids, "note": " "})
    assert no_note.json()["error"]["code"] == "NOTE_REQUIRED"
    body = client.post(url, json={"invoice_ids": invoice_ids, "note": "Same invoice"}).json()
    assert body["rows"][0]["type"] == "MATCHED"
    assert "MANUAL_MATCH" in body["rows"][0]["info"]


def test_cannot_pair_into_an_existing_match(client: TestClient, setup: Callable[..., int]) -> None:
    run_id = setup([(S1, "INV-1", "1000"), (S1, "X-9", "50")], [(S1, "INV-1", "1000")])
    rows = all_rows(client, run_id)
    leftover = next(r for r in rows if r["type"] == "MISSING_ON_PORTAL")
    matched = next(r for r in rows if r["type"] == "MATCHED")
    response = client.post(
        f"/api/runs/{run_id}/rows/{leftover['id']}/pair",
        json={"invoice_ids": [leftover["books"][0]["id"], matched["portal"][0]["id"]], "note": "x"},
    )
    assert response.json()["error"]["code"] == "ALREADY_MATCHED"
    unpair_leftover = client.post(f"/api/runs/{run_id}/rows/{leftover['id']}/unpair")
    assert unpair_leftover.json()["error"]["code"] == "NOT_PAIRED"


def test_resolve_ambiguous_by_choosing_a_candidate(
    client: TestClient, setup: Callable[..., int]
) -> None:  # MAT-09
    run_id = setup([(S1, "JIT-55", "1000")], [(S1_KA, "JIT-55", "1000"), (S1_TN, "JIT-55", "1000")])
    (ambiguous,) = all_rows(client, run_id)
    assert ambiguous["type"] == "AMBIGUOUS"
    assert ambiguous["allowed_actions"] == ["PENDING"]
    chosen = ambiguous["candidates"][0]
    body = client.post(
        f"/api/runs/{run_id}/rows/{ambiguous['id']}/pair",
        json={
            "invoice_ids": [ambiguous["books"][0]["id"], chosen["id"]],
            "note": "KA branch billed",
        },
    ).json()
    assert body["rows"][0]["type"] == "GSTIN_MISMATCH"  # rules still apply to manual pairs
    assert sorted(types(client, run_id)) == ["GSTIN_MISMATCH", "MISSING_IN_BOOKS"]


def test_pair_needs_one_portal_record(client: TestClient, setup: Callable[..., int]) -> None:
    run_id = setup([(S1, "A-1", "1000"), (S1, "A-2", "1000")], [])
    rows = all_rows(client, run_id)
    ids = [r["books"][0]["id"] for r in rows]
    response = client.post(
        f"/api/runs/{run_id}/rows/{rows[0]['id']}/pair", json={"invoice_ids": ids, "note": "x"}
    )
    assert response.json()["error"]["code"] == "PAIR_INVALID"
