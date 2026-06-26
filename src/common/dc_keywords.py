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


# ── Precision layer ─────────────────────────────────────────
# `is_data_center_related` flags anything DC-adjacent (high recall) — it sweeps
# in monument signs, banners, and trivial fit-outs that merely *mention* an
# operator. The public site wants real projects, so we add a precision gate.

# Explicit, unambiguous data-center work — keep regardless of size.
_STRONG_DC = re.compile(
    r"\b(data\s*centers?|data\s*centres?|data\s*hall|hyperscale|colocation|"
    r"server\s*(room|hall|farm))\b",
    re.IGNORECASE,
)

# Trivial scopes that are never a project milestone we track, even on a real
# data-center campus.
_TRIVIAL_WORK = re.compile(
    r"\b(sign|signage|monument|banner|awning|canopy|tent|fence|fencing|"
    r"trailer|temporary|antenna|flagpole)\b",
    re.IGNORECASE,
)

_SUBSTANTIVE_SQFT = 5_000.0
_SUBSTANTIVE_VALUE = 250_000.0


def is_substantive_dc_project(
    description: str | None,
    work_class: str | None = None,
    permit_type: str | None = None,
    square_feet: float | None = None,
    valuation: float | None = None,
) -> bool:
    """Precision gate: is this a *real* data-center project, not noise?

    Assumes the record already passed `is_data_center_related`.
      - Trivial scopes (signs, banners, fences, ...) are always rejected.
      - Explicit data-center work (shell, data hall, hyperscale, ...) is kept.
      - Otherwise keep only new construction of meaningful size or value.
    """
    text = description or ""

    if _TRIVIAL_WORK.search(text):
        return False
    if _STRONG_DC.search(text):
        return True

    classy = f"{work_class or ''} {permit_type or ''}".lower()
    is_new_construction = "new" in classy
    big = (float(square_feet or 0) >= _SUBSTANTIVE_SQFT) or (
        float(valuation or 0) >= _SUBSTANTIVE_VALUE
    )
    return is_new_construction and big
