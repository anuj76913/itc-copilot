"""A fake Groq client: scripted outcomes per model, records every request."""

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import groq
import httpx

_REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def error(kind: str, message: str = "") -> Exception:
    def response(code: int) -> httpx.Response:
        return httpx.Response(code, request=_REQUEST)

    if kind == "429":
        return groq.RateLimitError(
            message or "Rate limit reached for requests per minute (RPM)",
            response=response(429),
            body=None,
        )
    if kind == "daily":
        return groq.RateLimitError(
            "Rate limit reached for model on tokens per day (TPD): Limit 500000",
            response=response(429),
            body=None,
        )
    if kind == "404":
        return groq.NotFoundError("The model `x` does not exist", response=response(404), body=None)
    if kind == "401":
        return groq.AuthenticationError("Invalid API Key", response=response(401), body=None)
    if kind == "500":
        return groq.InternalServerError("upstream error", response=response(500), body=None)
    if kind == "timeout":
        return groq.APITimeoutError(request=_REQUEST)
    raise ValueError(kind)


def reply(
    content: str | None, finish_reason: str = "stop", cached: int | None = 0
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)
        ],
        usage=SimpleNamespace(
            prompt_tokens=1200,
            completion_tokens=150,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


def answer(
    action: str,
    explanation: str = "The amounts in your books and on the portal differ.",
    **extra: Any,
) -> str:
    body = {
        "explanation": explanation,
        "suggested_action": action,
        "reason": "Keep it pending until the supplier fixes it.",
        "confidence": "high",
        "supplier_action_needed": None,
    }
    body.update(extra)
    return json.dumps(body)


Outcome = SimpleNamespace | Exception | Callable[[dict[str, Any]], SimpleNamespace | Exception]


class FakeGroq:
    """``script`` maps model -> list of outcomes (used in order, last one repeats)."""

    def __init__(self, script: dict[str, list[Outcome]]) -> None:
        self.script = {model: list(outcomes) for model, outcomes in script.items()}
        self.requests: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        self.requests.append(kwargs)
        outcomes = self.script[kwargs["model"]]
        outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        if callable(outcome) and not isinstance(outcome, SimpleNamespace):
            outcome = outcome(json.loads(kwargs["messages"][1]["content"]))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def calls_for(self, model: str) -> int:
        return sum(1 for r in self.requests if r["model"] == model)
