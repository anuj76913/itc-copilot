"""Checks every AI answer before it is shown (arch 8.5; AI-02 to AI-09).

0. finish reason and empty content -> failure
1. one Markdown code fence is removed, then strict JSON + schema validation
2. suggested action != rule action -> replaced by the rule action ("rule-based")
3. explanation trimmed to 2 sentences, reason to 1
4. number check (formats, lakh/crore, percentages, law sections) on all text
"""

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.ai.numbers import check_numbers
from app.ai.schemas import AiExplanation

_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n?(.*?)\n?```\s*$", re.DOTALL)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
# Models sometimes write typographic hyphens/spaces; plain ones keep invoice numbers exact.
_TYPOGRAPHY = str.maketrans(
    {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-"}
    | {"\u00a0": " ", "\u202f": " "}
)


class InvalidOutput(Exception):
    def __init__(self, code: str, details: str = "") -> None:
        super().__init__(f"{code}: {details}" if details else code)
        self.code = code
        self.details = details


@dataclass(frozen=True)
class Checked:
    explanation: str
    suggested_action: str
    reason: str
    confidence: str | None
    confidence_display: str
    supplier_action_needed: str | None
    guardrail_override: bool


def _sentences(text: str, limit: int) -> str:
    parts = _SENTENCE_END.split(text.strip())
    return " ".join(parts[:limit]).strip()


def check_output(
    content: str | None,
    finish_reason: str | None,
    facts: dict[str, Any],
    rule_action: str,
    template_reason: str,
) -> Checked:
    if finish_reason == "length":
        raise InvalidOutput("LENGTH", "answer was cut off")
    if not content or not content.strip():
        raise InvalidOutput("EMPTY")
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidOutput("INVALID_JSON", str(exc)[:100]) from exc
    try:
        answer = AiExplanation.model_validate(data)
    except ValidationError as exc:
        fields = ",".join(str(e["loc"][0]) for e in exc.errors() if e["loc"])
        raise InvalidOutput("SCHEMA", fields[:100]) from exc

    explanation = _sentences(answer.explanation.translate(_TYPOGRAPHY), 2)
    reason = _sentences(answer.reason.translate(_TYPOGRAPHY), 1)
    supplier = (
        answer.supplier_action_needed.translate(_TYPOGRAPHY).strip()
        if answer.supplier_action_needed
        else None
    )
    override = answer.suggested_action != rule_action
    if override:
        # The rule decides the action; the AI's reason argued for another one, so the
        # rule's own reason is shown instead. The factual explanation is kept.
        reason = template_reason

    problems = check_numbers(" ".join(filter(None, [explanation, reason, supplier])), facts)
    if problems:
        raise InvalidOutput("NUMBER_CHECK", "; ".join(problems)[:200])
    return Checked(
        explanation=explanation,
        suggested_action=rule_action,
        reason=reason,
        confidence=None if override else answer.confidence,
        confidence_display="RULE_BASED" if override else "AI",
        supplier_action_needed=supplier or None,
        guardrail_override=override,
    )
