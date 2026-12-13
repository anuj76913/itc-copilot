"""Built-in sample data: list, download and one-click load (for reviewers trying the app)."""

import pytest
from fastapi.testclient import TestClient

from app.settings import get_settings
from tests.conftest import BUYER, REPO_ROOT

SAMPLES = REPO_ROOT / "samples"


def test_lists_the_sample_sets_with_download_links(client: TestClient) -> None:
    body = client.get("/api/samples").json()
    assert body["enabled"] is True
    sets = {s["id"]: s for s in body["sets"]}
    assert set(sets) == {"core", "tally", "two-month"}
    core = sets["core"]
    assert core["buyer_gstin"] == BUYER and core["periods"] == ["2026-11"]
    assert [(f["name"], f["kind"]) for f in core["files"]] == [
        ("purchase_register.csv", "PURCHASE_REGISTER"),
        ("gstr2b.json", "GSTR2B"),
    ]
    assert sets["two-month"]["periods"] == ["2026-10", "2026-11"]


def test_downloads_only_listed_files(client: TestClient) -> None:
    response = client.get("/api/samples/core/purchase_register.csv")
    assert response.status_code == 200
    assert response.content == (SAMPLES / "purchase_register.csv").read_bytes()
    assert "attachment" in response.headers["content-disposition"]
    for path in (
        "/api/samples/core/README.md",
        "/api/samples/core/..%2F..%2F.env",
        "/api/samples/nope/gstr2b.json",
    ):
        assert client.get(path).status_code == 404, path


def test_one_click_load_imports_and_matches(client: TestClient) -> None:
    loaded = client.post("/api/samples/core/load")
    assert loaded.status_code == 200, loaded.text
    run_id = loaded.json()["open_run_id"]
    status = client.get(f"/api/runs/{run_id}/match").json()
    assert status["status"] == "MATCHED"
    assert sum(status["stats"]["by_status"].values()) == 40
    again = client.post("/api/samples/core/load").json()
    assert client.get(f"/api/runs/{again['open_run_id']}").json()["version"] == 2


def test_two_month_sample_loads_both_months(client: TestClient) -> None:
    body = client.post("/api/samples/two-month/load").json()
    october, november = (client.get(f"/api/runs/{i}").json() for i in body["run_ids"])
    assert (october["return_period"], november["return_period"]) == ("2026-10", "2026-11")
    assert body["open_run_id"] == october["id"] and "lock October" in body["message"]


def test_samples_are_off_in_production(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_SAMPLES", "false")
    get_settings.cache_clear()
    try:
        assert client.get("/api/samples").json() == {"enabled": False, "sets": []}
        assert client.get("/api/samples/core/gstr2b.json").status_code == 404
        assert client.post("/api/samples/core/load").status_code == 404
    finally:
        get_settings.cache_clear()
