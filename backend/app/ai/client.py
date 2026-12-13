"""Groq explainer with the failure chain (arch 8.3; AI-02 to AI-05, AI-11 to AI-14).

primary model -> (any failure) -> secondary model -> (any failure) -> rule template.
The SDK itself retries timeouts, 5xx and 429 (honouring retry-after). A 429 that says a
*daily* limit is used up stops the whole run (PAUSED) instead of hammering the API.
"""

import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import groq

from app.ai.postprocess import Checked, InvalidOutput, check_output
from app.ai.prompt import PROMPT_VERSION, system_message
from app.ai.schemas import RESPONSE_SCHEMA
from app.settings import Settings

log = logging.getLogger(__name__)


class DailyLimitReached(Exception):
    """Groq's per-day token or request limit is used up (AI-12)."""


class AiUnavailable(Exception):
    """AI cannot run at all (no key, key rejected)."""


class ChatClient(Protocol):
    """The part of the Groq SDK client we use; tests pass a fake."""

    @property
    def chat(self) -> Any: ...


@dataclass(frozen=True)
class Template:
    explanation: str
    reason: str
    supplier_action_needed: str | None


@dataclass
class ChainResult[T]:
    value: T | None  # None -> the caller uses its template
    model: str | None
    fallback_reason: str | None
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int | None = None
    latency_ms: int = 0


@dataclass
class ExplainResult:
    checked: Checked | None  # None -> use the template
    model: str | None
    fallback_reason: str | None
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int | None = None
    latency_ms: int = 0


CHARS_PER_TOKEN = 3.4  # measured on this prompt with gpt-oss (11,451 chars = 3,326 tokens)
OUTPUT_TOKENS_ESTIMATE = 700  # JSON answer plus medium reasoning


def estimate_tokens(*texts: str) -> int:
    return int(sum(len(t) for t in texts) / CHARS_PER_TOKEN) + OUTPUT_TOKENS_ESTIMATE


class RateLimiter:
    """At most ``per_minute`` requests and ``tokens_per_minute`` tokens in any 60-second
    window, shared by all threads. Keeps the run under Groq's limits instead of relying on
    429 retries (which would push rows to the template fallback)."""

    def __init__(self, per_minute: int, tokens_per_minute: int | None = None) -> None:
        self.per_minute = per_minute
        self.tokens_per_minute = tokens_per_minute
        self._times: deque[tuple[float, int]] = deque()
        self._lock = threading.Lock()

    def acquire(self, tokens: int = 0) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._times and now - self._times[0][0] >= 60:
                    self._times.popleft()
                used = sum(t for _, t in self._times)
                fits_tokens = (
                    self.tokens_per_minute is None
                    or not self._times
                    or used + tokens <= self.tokens_per_minute
                )
                if len(self._times) < self.per_minute and fits_tokens:
                    self._times.append((now, tokens))
                    return
                wait = 60 - (now - self._times[0][0])
            time.sleep(min(max(wait, 0.05), 5))


def _is_daily_limit(exc: groq.RateLimitError) -> bool:
    text = str(exc).lower()
    return any(
        k in text for k in ("per day", "tokens per day", "requests per day", "(tpd)", "(rpd)")
    )


class Explainer:
    def __init__(self, settings: Settings, client: ChatClient | None = None) -> None:
        self.settings = settings
        if client is None:
            key = settings.groq_api_key.get_secret_value() if settings.groq_api_key else ""
            if not key:
                raise AiUnavailable("GROQ_API_KEY is not set")
            client = groq.Groq(
                api_key=key,
                max_retries=settings.ai_max_retries,
                timeout=settings.ai_timeout_seconds,
            )
        self.client = client
        self.limiter = RateLimiter(settings.ai_requests_per_minute, settings.ai_tokens_per_minute)
        self.models = [settings.groq_primary_model, settings.groq_secondary_model]

    @property
    def primary_model(self) -> str:
        return self.models[0]

    def _call(
        self, model: str, system: str, user: str, schema_name: str, schema: dict[str, Any]
    ) -> tuple[Any, float]:
        """Returns the response and when the request was sent (after rate-limit waiting)."""
        self.limiter.acquire(estimate_tokens(system, user))
        sent_at = time.monotonic()
        response = self.client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
            temperature=self.settings.ai_temperature,
            max_completion_tokens=self.settings.ai_max_completion_tokens,
            reasoning_effort=self.settings.groq_reasoning_effort,
        )
        return response, sent_at

    def run_chain[T](
        self,
        system: str,
        payload: dict[str, Any],
        schema_name: str,
        schema: dict[str, Any],
        check: Callable[[str | None, str | None], T],
        row_id: int | None = None,
        prompt_version: str = PROMPT_VERSION,
    ) -> ChainResult[T]:
        """primary -> secondary -> give up (caller uses its template). ``check`` raises
        InvalidOutput for an unusable answer. Daily limits and a rejected key stop the run."""
        user = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        reasons: list[str] = []
        for model in self.models:
            try:
                response, started = self._call(model, system, user, schema_name, schema)
            except groq.AuthenticationError as exc:
                raise AiUnavailable("Groq rejected the API key") from exc
            except groq.RateLimitError as exc:
                if _is_daily_limit(exc):
                    raise DailyLimitReached(str(exc)[:200]) from exc
                self._failed(reasons, model, "RATE_LIMIT", row_id)
                continue
            except groq.NotFoundError:
                log.error("ai model not found", extra={"model": model})  # AI-13: ops alert
                self._failed(reasons, model, "MODEL_NOT_FOUND", row_id)
                continue
            except groq.APITimeoutError:
                self._failed(reasons, model, "TIMEOUT", row_id)
                continue
            except groq.APIConnectionError:
                self._failed(reasons, model, "CONNECTION", row_id)
                continue
            except groq.APIStatusError as exc:
                self._failed(reasons, model, f"HTTP_{exc.status_code}", row_id)
                continue
            latency = int((time.monotonic() - started) * 1000)
            usage = getattr(response, "usage", None)
            details = getattr(usage, "prompt_tokens_details", None)
            tokens_in = getattr(usage, "prompt_tokens", 0) or 0
            tokens_out = getattr(usage, "completion_tokens", 0) or 0
            cached = getattr(details, "cached_tokens", None) if details else None
            choice = response.choices[0] if response.choices else None
            try:
                value = check(
                    choice.message.content if choice else None,
                    choice.finish_reason if choice else None,
                )
            except InvalidOutput as exc:
                reasons.append(f"{model}:{exc.code}")
                self._log(
                    row_id,
                    schema_name,
                    prompt_version,
                    model,
                    tokens_in,
                    tokens_out,
                    cached,
                    latency,
                    exc.code,
                    False,
                )
                continue
            override = bool(getattr(value, "guardrail_override", False))
            self._log(
                row_id,
                schema_name,
                prompt_version,
                model,
                tokens_in,
                tokens_out,
                cached,
                latency,
                "OK",
                override,
            )
            return ChainResult(value, model, None, tokens_in, tokens_out, cached, latency)
        return ChainResult(None, None, ";".join(reasons)[:200] or "UNKNOWN")

    def explain(
        self, facts: dict[str, Any], rule_action: str, template: Template, row_id: int | None = None
    ) -> ExplainResult:
        result = self.run_chain(
            system_message(),
            facts,
            "row_explanation",
            RESPONSE_SCHEMA,
            lambda content, finish: check_output(
                content, finish, facts, rule_action, template.reason
            ),
            row_id,
        )
        return ExplainResult(
            result.value,
            result.model,
            result.fallback_reason,
            result.tokens_in,
            result.tokens_out,
            result.cached_tokens,
            result.latency_ms,
        )

    @staticmethod
    def _failed(reasons: list[str], model: str, code: str, row_id: int | None) -> None:
        """A call that got no usable response (ops alerts: rate limits, time-outs...)."""
        reasons.append(f"{model}:{code}")
        log.warning("ai call failed", extra={"model": model, "reason": code, "row_id": row_id})

    def _log(
        self,
        row_id: int | None,
        task: str,
        prompt_version: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        cached: int | None,
        latency: int,
        outcome: str,
        override: bool,
    ) -> None:
        # IDs and counts only; never the prompt or the answer (SEC-05).
        log.info(
            "ai call",
            extra={
                "row_id": row_id,
                "task": task,
                "model": model,
                "prompt_version": prompt_version,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cached_tokens": cached,
                "latency_ms": latency,
                "outcome": outcome,
                "guardrail_override": override,
            },
        )
