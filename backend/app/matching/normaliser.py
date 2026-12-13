"""Invoice-number normalisation (arch 6.2; edge cases NRM-01 to NRM-11).

INV/001/24-25 -> 1      INV-0001 -> 1      0001 -> 1      45/A -> 45A
GST/2024/45 -> 202445   (a standalone year is part of the number)
A-12 -> A12, B-12 -> B12 (unknown letter prefixes are kept)
INV -> None             (never match on an empty key)
"""

import re
from collections.abc import Iterable

from app.importers.values import clean_text

# Longest first, so "INVOICE" wins over "INV".
KNOWN_PREFIXES: tuple[str, ...] = ("INVOICE", "BILL", "INV", "TAX", "GST")
_SEP = r"[/\-_. ]"
_FY_TAIL = re.compile(rf"{_SEP}+(?:FY\s*)?(\d{{4}}|\d{{2}})-(\d{{2}})$")
_FY_HEAD = re.compile(rf"^(?:FY\s*)?(\d{{4}}|\d{{2}})-(\d{{2}}){_SEP}+")
_SEPARATORS = re.compile(r"[/\-_.\s]")
_LOOKALIKE = str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2"})


def _is_fy(start: str, end: str) -> bool:
    """'24-25' or '2024-25': the second part must be the next year."""
    return (int(start[-2:]) + 1) % 100 == int(end)


def raw_key(value: str | None) -> str:
    """Comparison form of a raw number for the exact pass: cleaned and upper-cased."""
    return clean_text(value).upper()


def normalise_invoice_no(value: str | None, extra_prefixes: Iterable[str] = ()) -> str | None:
    text = raw_key(value)
    if not text:
        return None
    tail = _FY_TAIL.search(text)
    if tail and _is_fy(tail.group(1), tail.group(2)):
        text = text[: tail.start()]
    head = _FY_HEAD.match(text)
    if head and _is_fy(head.group(1), head.group(2)):
        text = text[head.end() :]
    prefixes = sorted(
        {p.upper() for p in extra_prefixes} | set(KNOWN_PREFIXES), key=len, reverse=True
    )
    for prefix in prefixes:
        if text.startswith(prefix):
            rest = text[len(prefix) :]
            # Only a whole prefix: alone, or followed by a separator or a digit (never a letter).
            if not rest or rest[0].isdigit() or _SEPARATORS.match(rest[0]):
                text = rest
                break
    text = _SEPARATORS.sub("", text)
    had_zeros = text.startswith("0")
    text = text.lstrip("0")
    if not text:
        return "0" if had_zeros else None
    return text


def lookalike_key(normalised: str | None) -> str | None:
    """Map look-alike letters to digits, for hints only (NRM-09). Never used to pair."""
    return normalised.translate(_LOOKALIKE) if normalised else None
