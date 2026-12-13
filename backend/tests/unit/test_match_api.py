"""Matching API (arch 9): readiness, results, filters, detail, sanity warning, background."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import BUYER

S1 = "27ZZZCA0001A1Z4"
S2 = "27ZZZCA0002A1Z3"
HEADER = "Supplier GSTIN,Supplier Name,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


def books_csv(rows: list[tuple[str, str, str]]) -> bytes:
    lines = "".join(
        f"{g},Alpha Steel,{n},04-11-2026,{t},0,{float(t) * 0.09},{float(t) * 0.09}\n"
        for g, n, t in rows
    )
    return (HEADER + lines).encode()


def portal_json(rows: list[tuple[str, str, str]]) -> bytes:
    groups: dict[str, list[dict[str, Any]]] = {}
    for gstin, number, taxable in rows:
        t = float(taxable)
        groups.setdefault(gstin, []).append(
            {
                "inum": number,
                "dt": "04-11-2026",
                "items": [{"txval": t, "cgst": t * 0.09, "sgst": t * 0.09}],
            }
        )
    b2b = [{"ctin": g, "trdnm": "Alpha Steel", "inv": docs} for g, docs in groups.items()]
    data = {"gstin": BUYER, "rtnprd": "112026", "docdata": {"b2b": b2b}}
    return json.dumps({"data": data}).encode()


@pytest.fixture
def matched(client: TestClient, new_run: NewRun, upload: Upload) -> dict[str, Any]:
    run = new_run()
    upload(
        run["id"],
        "books.csv",
        books_csv([(S1, "INV-1", "1000"), (S1, "INV-2", "2000"), (S2, "B-9", "500")]),
    )
    upload(
        run["id"],
        "gstr2b.json",
        portal_json([(S1, "INV-1", "1000"), (S1, "INV-2", "1500"), (S1, "INV-3", "700")]),
        kind="GSTR2B",
    )
    response = client.post(f"/api/runs/{run['id']}/match")
    assert response.status_code == 200, response.text
    return {"run": run, "status": response.json()}


def test_not_ready_lists_missing_steps(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    body = client.post(f"/api/runs/{run['id']}/match").json()
    assert body["error"]["code"] == "NOT_READY"
    assert len(body["error"]["details"]["steps"]) == 2
    upload(run["id"], "odd.csv", b"A,B\n1,2\n")  # needs mapping
    upload(run["id"], "gstr2b.json", portal_json([(S1, "INV-1", "1000")]), kind="GSTR2B")
    body = client.post(f"/api/runs/{run['id']}/match").json()
    assert body["error"]["details"]["steps"] == ["Finish the column mapping."]


def test_match_results_and_counts(client: TestClient, matched: dict[str, Any]) -> None:
    status = matched["status"]
    assert status["status"] == "MATCHED"
    assert status["rule_table_version"] == "draft-1"
    assert status["stats"]["by_status"] == {"RED": 3, "AMBER": 0, "GREEN": 1, "GREY": 0}
    assert status["stats"]["unconfirmed_mappings"]  # auto-mapped file still to be confirmed

    run_id = matched["run"]["id"]
    page = client.get(f"/api/runs/{run_id}/rows").json()
    assert page["total"] == 4
    assert page["counts"]["RED"] == 3
    assert [r["status"] for r in page["items"]] == ["RED", "RED", "RED", "GREEN"]  # worst first
    green = page["items"][-1]
    assert green["type"] == "MATCHED"
    assert green["allowed_actions"] == ["ACCEPT", "PENDING", "REJECT"]
    assert green["books"][0]["file_name"] == "books.csv"
    assert green["portal"][0]["source_row_ref"] == "b2b/0/inv/0"


def test_filters(client: TestClient, matched: dict[str, Any]) -> None:
    run_id = matched["run"]["id"]
    url = f"/api/runs/{run_id}/rows"
    assert client.get(url, params={"status": "GREEN"}).json()["total"] == 1
    assert client.get(url, params={"type": "AMOUNT_DIFF_BIG"}).json()["total"] == 1
    assert client.get(url, params={"supplier": S2}).json()["total"] == 1
    assert client.get(url, params={"supplier": "alpha"}).json()["total"] == 4
    assert client.get(url, params={"page_size": 2, "page": 2}).json()["items"].__len__() == 2
    assert client.get(url, params={"status": "PURPLE"}).status_code == 422


def test_row_detail_has_facts_and_issue_details(
    client: TestClient, matched: dict[str, Any]
) -> None:
    run_id = matched["run"]["id"]
    rows = client.get(f"/api/runs/{run_id}/rows", params={"type": "AMOUNT_DIFF_BIG"}).json()
    detail = client.get(f"/api/runs/{run_id}/rows/{rows['items'][0]['id']}").json()
    assert detail["facts"]["differences"]["taxable_value"] == "500.00"
    assert detail["issue_details"][0]["type"] == "AMOUNT_DIFF_BIG"
    assert client.get(f"/api/runs/{run_id}/rows/99999").status_code == 404


def test_rematch_replaces_results(client: TestClient, matched: dict[str, Any]) -> None:
    run_id = matched["run"]["id"]
    client.post(f"/api/runs/{run_id}/match")
    assert client.get(f"/api/runs/{run_id}/rows").json()["total"] == 4


def test_reimport_clears_results(
    client: TestClient, matched: dict[str, Any], upload: Upload
) -> None:  # DEC-10 groundwork
    run_id = matched["run"]["id"]
    upload(run_id, "more.csv", books_csv([(S1, "INV-3", "700")]))
    assert client.get(f"/api/runs/{run_id}/match").json()["status"] == "IMPORTED"
    assert client.get(f"/api/runs/{run_id}/rows").json()["total"] == 0


def test_sanity_warning_and_continue(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    upload(run["id"], "books.csv", books_csv([(S1, f"A-{i}", "1000") for i in range(5)]))
    upload(
        run["id"],
        "gstr2b.json",
        portal_json([(S2, f"Z-{i}", str(100 + i)) for i in range(5)]),
        kind="GSTR2B",
    )
    assert client.post(f"/api/runs/{run['id']}/continue").json()["error"]["code"] == "NOT_MATCHED"
    status = client.post(f"/api/runs/{run['id']}/match").json()
    warning = status["sanity_warning"]
    assert warning["books_unmatched_share"] == 1.0
    assert "same month and GSTIN" in warning["message"]
    assert status["sanity_acknowledged"] is False
    assert client.post(f"/api/runs/{run['id']}/continue").json()["sanity_acknowledged"] is True


def test_hint_rows_point_at_each_other(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    upload(run["id"], "books.csv", books_csv([(S1, "4512", "1000"), (S1, "INV-1", "1000")]))
    upload(
        run["id"],
        "gstr2b.json",
        portal_json([(S1, "4521", "1000"), (S1, "INV-1", "1000")]),
        kind="GSTR2B",
    )
    client.post(f"/api/runs/{run['id']}/match")
    rows = client.get(f"/api/runs/{run['id']}/rows", params={"type": "POSSIBLE_TYPO"}).json()[
        "items"
    ]
    assert len(rows) == 2
    assert {r["hint"]["hint_type"] for r in rows} == {"NUMBER_TYPO"}
    assert rows[0]["hint"]["other_row_id"] == rows[1]["id"]
    assert rows[1]["hint"]["other_row_id"] == rows[0]["id"]


def test_large_runs_match_in_background(
    client: TestClient, new_run: NewRun, upload: Upload, monkeypatch: pytest.MonkeyPatch
) -> None:  # PRF-01
    monkeypatch.setenv("MATCH_BACKGROUND_THRESHOLD", "1")
    from app.settings import get_settings

    get_settings.cache_clear()
    run = new_run()
    upload(run["id"], "books.csv", books_csv([(S1, "INV-1", "1000")]))
    upload(run["id"], "gstr2b.json", portal_json([(S1, "INV-1", "1000")]), kind="GSTR2B")
    response = client.post(f"/api/runs/{run['id']}/match")
    assert response.status_code == 202
    assert response.json()["status"] == "MATCHING"
    # TestClient runs background tasks before returning; the job has finished by now.
    status = client.get(f"/api/runs/{run['id']}/match").json()
    assert status["status"] == "MATCHED"
    assert status["progress"] == 100
