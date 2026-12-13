"""Number check (arch 8.5 step 3; edge cases AI-07, AI-08, AI-09).

Every number in the AI's text must come from the row's facts. Formats are normalised
first: `1,08,000`, `108,000.00`, `108000`, `1.08 lakh`, `Rs 1.08L`, `2 crore`, `8%`.
Invoice numbers, GSTINs, dates and form names (GSTR-1...) are removed before checking,
and any law-section citation fails the check.
"""

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

# Numbers that are part of the rules the AI is given (tolerance, threshold, 1% limit).
RULE_CONSTANTS = (Decimal(10), Decimal(1000), Decimal(1))
SMALL_COUNTS = range(0, 11)  # "two entries", "1 of 3"

_FORMS = re.compile(r"\bGSTR[-\s]?(1A|1|2A|2B|3B|9C|9)\b|\bIMS\b|\bITC-?0\d\b", re.IGNORECASE)
_LAW = re.compile(
    r"\b(section|sec\.?|rule|article|clause|notification|circular)\s*(no\.?\s*)?\d+",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?<![\w.])"
    r"(?:(?:rs\.?|inr|₹)\s*)?"
    r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(lakhs?|lacs?|crores?|cr\b|l\b))?"
    r"(\s*(?:%|percent\b))?",
    re.IGNORECASE,
)
_SCALE = {"lakh": Decimal(100_000), "lac": Decimal(100_000), "l": Decimal(100_000),
          "crore": Decimal(10_000_000), "cr": Decimal(10_000_000)}  # fmt: skip


def _scale(word: str | None) -> Decimal:
    if not word:
        return Decimal(1)
    word = word.lower().rstrip("s")
    return _SCALE.get(word, Decimal(1))


def _collect(value: Any, out: set[Decimal], texts: set[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _collect(item, out, texts)
    elif isinstance(value, list):
        for item in value:
            _collect(item, out, texts)
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, int | float | Decimal):
        out.add(abs(Decimal(str(value))))
    elif isinstance(value, str):
        try:
            out.add(abs(Decimal(value)))
        except InvalidOperation:
            if value:
                texts.add(value)


def _strip_known(text: str, texts: Iterable[str]) -> str:
    for known in sorted(texts, key=len, reverse=True):
        if len(known) >= 2:
            text = re.sub(re.escape(known), " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b", " ", text)  # dates
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", text)
    return _FORMS.sub(" ", text)


def check_numbers(text: str, facts: dict[str, Any]) -> list[str]:
    """Return the problems found (empty list = passed)."""
    allowed: set[Decimal] = set()
    texts: set[str] = set()
    _collect(facts, allowed, texts)
    allowed.update(RULE_CONSTANTS)
    problems = [f"law reference: {m.group(0)}" for m in _LAW.finditer(text)]
    remaining = _strip_known(text, texts)
    for match in _NUMBER.finditer(remaining):
        digits, scale, percent = match.group(1), match.group(2), match.group(3)
        try:
            value = Decimal(digits.replace(",", "")) * _scale(scale)
        except InvalidOperation:
            problems.append(f"unreadable number: {match.group(0).strip()}")
            continue
        if (
            not percent
            and not scale
            and value == value.to_integral()
            and int(value) in SMALL_COUNTS
        ):
            continue
        tolerance = (
            Decimal("0.05")
            if percent
            else (Decimal("0.5") if value == value.to_integral() else Decimal("0.01"))
        )
        if scale:
            tolerance = max(tolerance, _scale(scale) / 200)  # "1.08 lakh" is rounded
        if not any(abs(value - a) <= tolerance for a in allowed):
            problems.append(f"number not in the data: {match.group(0).strip()}")
    return problems
