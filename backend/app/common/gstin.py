"""GSTIN helpers: structure check, checksum, PAN extraction.

A GSTIN has 15 characters: 2-digit state code, 10-character PAN, entity number,
the letter Z, and a check character computed with a base-36 mod algorithm.

Used by the golden-sample generator now and by import validation in Phase 1
(edge cases VAL-01, VAL-02, MAT-04).
"""

import re

_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_STRUCTURE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def clean_gstin(value: str) -> str:
    """Upper-case and remove whitespace, including non-breaking and zero-width spaces."""
    return re.sub(r"[\s ​‌‍﻿]", "", value).upper()


def checksum_char(first14: str) -> str:
    if len(first14) != 14:
        raise ValueError("checksum needs the first 14 characters")
    total = 0
    for index, char in enumerate(first14.upper()):
        product = _CHARSET.index(char) * (1 if index % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _CHARSET[(36 - total % 36) % 36]


def is_valid_gstin(value: str) -> bool:
    gstin = clean_gstin(value)
    return bool(_STRUCTURE.match(gstin)) and checksum_char(gstin[:14]) == gstin[14]


def build_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    first14 = f"{state_code}{pan}{entity}Z"
    return first14 + checksum_char(first14)


def pan_of(gstin: str) -> str:
    return clean_gstin(gstin)[2:12]
