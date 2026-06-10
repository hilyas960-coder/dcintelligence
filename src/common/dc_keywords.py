"""Heuristics for flagging permits as data-center-related.

Single source of truth for what counts as 'DC-related'.
Used at scraper ingest time so the flag is queryable instantly.
"""

import re

# Compiled at import time for speed
_DC_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bdata\s*centers?\b", re.IGNORECASE),
    re.compile(r"\bdata\s*centres?\b", re.IGNORECASE),
    re.compile(r"\bhyperscale\b", re.IGNORECASE),
    re.compile(r"\bcolocation\b", re.IGNORECASE),
    re.compile(r"\bcolo\b", re.IGNORECASE),
    re.compile(r"\bserver\s*(room|farm|hall)\b", re.IGNORECASE),
    re.compile(r"\bSDC\b"),  # case-sensitive — Stack/Sabey/etc. fit-outs
    re.compile(r"\bDCx\b"),  # Digital Realty internal naming
    re.compile(r"\bMEP\s+fit[\s-]?out\b", re.IGNORECASE),
    # Operators when they appear in descriptions
    re.compile(
        r"\b(digital\s+realty|equinix|qts|aligned|switch|stack|vantage|cyrusone|sabey)\b",
        re.IGNORECASE,
    ),
]


def is_data_center_related(*fields: str | None) -> bool:
    """Return True if ANY of the provided text fields match a DC keyword.

    Pass description, permit_type, address — any free-text source data.
    Conservative: requires a match in at least one field.
    """
    for text in fields:
        if not text:
            continue
        for pattern in _DC_PATTERNS:
            if pattern.search(text):
                return True
    return False
