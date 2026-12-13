"""The AI output contract (arch 8.4). Enums are exact upper/lower case; no extra fields."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AiExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    explanation: str = Field(min_length=1, max_length=1000)
    suggested_action: Literal["ACCEPT", "REJECT", "PENDING", "DEFER"]
    reason: str = Field(min_length=1, max_length=500)
    confidence: Literal["low", "medium", "high"]
    supplier_action_needed: str | None = Field(max_length=500)


# Sent to Groq as response_format.json_schema.schema (strict mode).
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "suggested_action": {"type": "string", "enum": ["ACCEPT", "REJECT", "PENDING", "DEFER"]},
        "reason": {"type": "string"},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "supplier_action_needed": {"type": ["string", "null"]},
    },
    "required": [
        "explanation",
        "suggested_action",
        "reason",
        "confidence",
        "supplier_action_needed",
    ],
    "additionalProperties": False,
}
