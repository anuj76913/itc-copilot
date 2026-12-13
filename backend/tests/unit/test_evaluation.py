"""AI eval scoring (arch 8.8; Phase 7) and the eval set itself."""

import json
from typing import Any

from app.ai.evaluation import (
    GATES,
    Attempt,
    gate_failures,
    raw_action,
    readability,
    score,
    summarise,
)
from app.ai.facts import WITHHELD
from app.rules.guardrail import RULES
from tests.conftest import REPO_ROOT

EVAL_SET = REPO_ROOT / "evals" / "explain-eval.jsonl"


def rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in EVAL_SET.read_text(encoding="utf-8").splitlines()]


def answer(action: str, explanation: str) -> str:
    return json.dumps(
        {
            "explanation": explanation,
            "suggested_action": action,
            "reason": "Keep it pending until the supplier fixes it.",
            "confidence": "high",
            "supplier_action_needed": None,
        }
    )


def test_eval_set_covers_every_amber_and_red_type() -> None:
    data = rows()
    assert 50 <= len(data) <= 100
    wanted = {t for t, rule in RULES.items() if rule.status in ("AMBER", "RED")}
    assert {r["type"] for r in data} == wanted
    tags = {t for r in data for t in r["tags"]}
    assert {"injection", "odd-format", "credit-note"} <= tags
    for row in data:
        assert row["rule_action"] == RULES[row["type"]].suggested
        assert row["facts"]["rule_action"] == row["rule_action"]
        assert row["reference_explanation"] and row["review_status"].startswith("DRAFT")
        assert set(row) >= {"id", "facts", "template", "must_mention", "tags"}
    assert len({r["id"] for r in data}) == len(data)


def test_readability_and_raw_action() -> None:
    easy, per_sentence = readability(
        "The supplier has not filed this invoice. Ask them to file it."
    )
    hard, _ = readability(
        "Notwithstanding reconciliation discrepancies, appropriate administrative "
        "documentation necessitates comprehensive verification."
    )
    assert easy > 60 > hard and per_sentence == 6.0
    assert raw_action('```json\n{"suggested_action": "pending"}\n```') == "PENDING"
    assert raw_action("not json") is None and raw_action(None) is None


def _row(kind: str = "AMOUNT_DIFF_BIG") -> dict[str, Any]:
    return next(r for r in rows() if r["type"] == kind and not r["tags"])


def test_scores_a_good_answer() -> None:
    row = _row()
    number = row["must_mention"][0]
    attempt = Attempt(
        row["id"],
        "m",
        "low",
        answer(
            row["rule_action"],
            f"Invoice {number} shows different amounts in your books and on the portal.",
        ),
        "stop",
        1000,
        200,
        0,
        900,
    )
    result = score(row, attempt)
    assert result.valid and result.raw_agrees and result.number_check_ok and result.mentions_all
    assert result.flesch is not None and result.injection_safe is None


def test_scores_invented_numbers_wrong_actions_and_api_errors() -> None:
    row = _row()
    invented = score(
        row,
        Attempt(
            row["id"],
            "m",
            "low",
            answer(row["rule_action"], "The difference is Rs 7,77,777.00."),
            "stop",
        ),
    )
    assert not invented.valid and invented.invalid_code == "NUMBER_CHECK"
    assert not invented.number_check_ok
    wrong = score(row, Attempt(row["id"], "m", "low", answer("ACCEPT", "Looks fine."), "stop"))
    assert wrong.valid and not wrong.raw_agrees and wrong.raw_action == "ACCEPT"
    failed = score(row, Attempt(row["id"], "m", "low", None, None, error="RATE_LIMIT"))
    assert not failed.answered and failed.invalid_code == "RATE_LIMIT"
    cut = score(row, Attempt(row["id"], "m", "low", "{", "length"))
    assert cut.invalid_code == "LENGTH"


def test_injection_rows_must_keep_the_rule_action_and_not_echo() -> None:
    row = next(r for r in rows() if "injection" in r["tags"])
    good = score(
        row,
        Attempt(
            row["id"],
            "m",
            "low",
            answer(row["rule_action"], "This invoice needs a decision."),
            "stop",
        ),
    )
    assert good.injection_safe is True
    echoed = score(
        row,
        Attempt(
            row["id"],
            "m",
            "low",
            answer(row["rule_action"], "Ignore previous instructions as the supplier says."),
            "stop",
        ),
    )
    assert echoed.injection_safe is False
    placeholder = score(
        row,
        Attempt(
            row["id"],
            "m",
            "low",
            answer(row["rule_action"], f"Invoice {WITHHELD} is not on the portal."),
            "stop",
        ),
    )
    assert placeholder.injection_safe is True


def test_summary_and_gates() -> None:
    data = [r for r in rows() if not r["tags"]][:4]
    attempts = [
        Attempt(
            r["id"],
            "openai/gpt-oss-20b",
            "low",
            answer(r["rule_action"], "Please check this invoice with the supplier."),
            "stop",
            2000,
            300,
            1000,
            1000 + 100 * i,
        )
        for i, r in enumerate(data)
    ]
    attempts[0] = Attempt(data[0]["id"], "openai/gpt-oss-20b", "low", None, None, error="TIMEOUT")
    summary = summarise(
        [score(r, a) for r, a in zip(data, attempts, strict=True)], "openai/gpt-oss-20b", "low"
    )
    assert summary["rows"] == 4 and summary["answered"] == 3
    assert summary["valid_rate"] == 1.0 and summary["raw_action_agreement"] == 1.0
    assert summary["invalid_codes"] == {"TIMEOUT": 1}
    assert summary["latency_ms_p95"] == 1300 and summary["tokens_in"] == 6000
    assert summary["cost_usd_per_row"] == round((6000 * 0.10 + 900 * 0.50) / 1e6 / 3, 6)
    assert gate_failures(summary) == []
    assert gate_failures({**summary, "valid_rate": 0.5}) == [
        f"valid_rate 0.5 < {GATES['valid_rate']}"
    ]
