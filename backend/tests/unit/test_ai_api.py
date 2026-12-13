"""AI explanations through the API (Phase 4) with a fake Groq client."""

import itertools
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.client import Explainer
from app.ai.facts import build_facts
from app.ai.numbers import check_numbers
from app.settings import Settings, get_settings
from tests.ai_contract.fake_groq import FakeGroq, answer, error, reply
from tests.conftest import BUYER, GOLDEN

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]
PRIMARY = "openai/gpt-oss-120b"
SECONDARY = "openai/gpt-oss-20b"


def _number(facts: dict[str, Any]) -> str:
    for side in ("books", "portal", "candidates"):
        for invoice in facts.get(side) or []:
            if invoice.get("invoice_no"):
                return str(invoice["invoice_no"])
    return "this invoice"


def good(facts: dict[str, Any]) -> Any:
    text = f"Invoice {_number(facts)} needs your attention."
    return reply(answer(facts["rule_action"], text))


def chaotic() -> Callable[[dict[str, Any]], Any]:
    counter = itertools.count()

    def respond(facts: dict[str, Any]) -> Any:
        n = next(counter)
        if n % 3 == 1:  # ignores the rule
            return reply(
                answer(
                    "ACCEPT" if facts["rule_action"] != "ACCEPT" else "REJECT", "Looks fine to me."
                )
            )
        if n % 4 == 2:  # invents a number
            return reply(answer(facts["rule_action"], "The tax differs by Rs 7,777.00."))
        return good(facts)

    return respond


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[dict[str, list[Any]]], FakeGroq]]:
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_not_real")
    monkeypatch.setenv("AI_REQUESTS_PER_MINUTE", "100000")
    monkeypatch.setenv("AI_TOKENS_PER_MINUTE", "100000000")  # no throttling in tests
    get_settings.cache_clear()
    holder: dict[str, FakeGroq] = {}

    def install(script: dict[str, list[Any]]) -> FakeGroq:
        holder["fake"] = FakeGroq(script)
        return holder["fake"]

    monkeypatch.setattr(
        "app.services.ai_suggestions.make_explainer",
        lambda settings: Explainer(settings, client=holder["fake"]),
    )
    yield install
    get_settings.cache_clear()


def golden_run(client: TestClient, new_run: NewRun, upload: Upload) -> int:
    folder = GOLDEN / "01-core-matching"
    run_id = new_run("2026-11", BUYER)["id"]
    upload(run_id, "purchase_register.csv", (folder / "purchase_register.csv").read_bytes())
    upload(run_id, "gstr2b.json", (folder / "gstr2b.json").read_bytes(), kind="GSTR2B")
    assert client.post(f"/api/runs/{run_id}/match").status_code == 200
    return int(run_id)


def rows(client: TestClient, run_id: int) -> list[dict[str, Any]]:
    return client.get(f"/api/runs/{run_id}/rows?page_size=500").json()["items"]  # type: ignore[no-any-return]


def test_golden_01_actions_always_follow_rules_and_numbers_come_from_facts(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:
    """Phase 4 exit criterion with an unreliable model: 100% of displayed actions match the
    guardrail table and no displayed explanation has a number that is not in the facts."""
    fake = ai_on({PRIMARY: [chaotic()], SECONDARY: [good]})
    run_id = golden_run(client, new_run, upload)
    status = client.get(f"/api/runs/{run_id}/ai").json()
    assert status["status"] == "DONE"
    assert status["done"] == status["total"] == 27  # every amber and red row

    all_rows = rows(client, run_id)
    review = [r for r in all_rows if r["status"] in ("AMBER", "RED")]
    assert {r["suggestion"]["source"] for r in all_rows if r["status"] in ("GREEN", "GREY")} == {
        "TEMPLATE"
    }
    sources = [r["suggestion"]["source"] for r in review]
    assert sources.count("AI") == len(review)  # secondary model recovered every failure
    assert any(r["suggestion"]["guardrail_override"] for r in review)
    for row in review:
        suggestion = row["suggestion"]
        assert suggestion["suggested_action"] == row["rule_action"], row["type"]
        detail = client.get(f"/api/runs/{run_id}/rows/{row['id']}").json()
        text = " ".join(
            filter(
                None,
                [
                    suggestion["explanation"],
                    suggestion["reason"],
                    suggestion["supplier_action_needed"],
                ],
            )
        )
        assert check_numbers(text, build_facts(detail)) == [], (row["type"], text)
    assert fake.calls_for(SECONDARY) > 0


def test_results_are_cached(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:
    fake = ai_on({PRIMARY: [good]})
    run_id = golden_run(client, new_run, upload)
    calls = len(fake.requests)
    assert calls == 27
    client.post(f"/api/runs/{run_id}/match")  # rows are rebuilt with the same facts
    assert len(fake.requests) == calls  # AI-15: nothing new to ask
    assert all(
        r["suggestion"]["source"] == "AI"
        for r in rows(client, run_id)
        if r["status"] in ("AMBER", "RED")
    )


def test_daily_limit_pauses_and_resume_finishes(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:  # AI-12
    ai_on({PRIMARY: [error("daily")], SECONDARY: [good]})
    run_id = golden_run(client, new_run, upload)
    status = client.get(f"/api/runs/{run_id}/ai").json()
    assert status["status"] == "PAUSED"
    assert "limit" in status["message"]
    assert all(r["suggestion"]["source"] == "TEMPLATE" for r in rows(client, run_id))

    ai_on({PRIMARY: [good]})  # the next day
    assert client.post(f"/api/runs/{run_id}/ai/start").status_code == 200
    assert client.get(f"/api/runs/{run_id}/ai").json()["status"] == "DONE"


def test_ai_off_keeps_templates(
    client: TestClient, new_run: NewRun, upload: Upload, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(settings: Settings) -> Explainer:
        raise AssertionError("AI must not be called when it is off")

    monkeypatch.setattr("app.services.ai_suggestions.make_explainer", never)
    run_id = golden_run(client, new_run, upload)
    status = client.get(f"/api/runs/{run_id}/ai").json()
    assert status["enabled"] is False and status["status"] == "OFF"
    assert {r["suggestion"]["source"] for r in rows(client, run_id)} == {"TEMPLATE"}
    row = next(r for r in rows(client, run_id) if r["status"] == "RED")
    retry = client.post(f"/api/runs/{run_id}/rows/{row['id']}/ai-retry")
    assert retry.json()["error"]["code"] == "AI_OFF"


def test_ai_waits_for_the_sanity_warning(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:
    from tests.unit.test_decisions_api import S1, S2, books, portal

    fake = ai_on({PRIMARY: [good]})
    run = new_run()
    upload(run["id"], "books.csv", books([(S1, f"A-{i}", "1000") for i in range(5)]))
    upload(
        run["id"], "gstr2b.json", portal([(S2, f"Z-{i}", "100") for i in range(5)]), kind="GSTR2B"
    )
    client.post(f"/api/runs/{run['id']}/match")
    assert client.get(f"/api/runs/{run['id']}/ai").json()["status"] == "WAITING"
    assert fake.requests == []
    client.post(f"/api/runs/{run['id']}/continue")
    assert client.get(f"/api/runs/{run['id']}/ai").json()["status"] == "DONE"
    assert len(fake.requests) == 10


def test_retry_and_feedback(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:
    fake = ai_on({PRIMARY: [good]})
    run_id = golden_run(client, new_run, upload)
    red = next(r for r in rows(client, run_id) if r["status"] == "RED")
    green = next(r for r in rows(client, run_id) if r["status"] == "GREEN")
    before = len(fake.requests)
    body = client.post(f"/api/runs/{run_id}/rows/{red['id']}/ai-retry").json()
    assert len(fake.requests) == before + 1  # fresh call, no cache
    assert body["suggestion"]["source"] == "AI"
    assert body["suggestion"]["id"] != red["suggestion"]["id"]
    assert (
        client.post(f"/api/runs/{run_id}/rows/{green['id']}/ai-retry").json()["error"]["code"]
        == "AI_NOT_NEEDED"
    )

    url = f"/api/suggestions/{body['suggestion']['id']}/feedback"
    assert client.post(url, json={"comment": "too vague"}).status_code == 204
    assert client.post("/api/suggestions/99999/feedback", json={}).status_code == 404


def test_corrected_rows_get_ai_too(
    client: TestClient, new_run: NewRun, upload: Upload, ai_on: Callable[..., FakeGroq]
) -> None:
    fake = ai_on({PRIMARY: [good]})
    run_id = golden_run(client, new_run, upload)
    hint = next(r["hint"] for r in rows(client, run_id) if r["hint"])
    before = len(fake.requests)
    client.post(f"/api/runs/{run_id}/hints/{hint['id']}", json={"confirm": False})
    assert len(fake.requests) == before + 2  # two rebuilt unmatched rows, new facts
