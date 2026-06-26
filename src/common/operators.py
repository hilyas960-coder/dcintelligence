"""Operator name resolution.

The Loudoun permit feed has no usable applicant/operator field — its `NAME`
column is the magisterial *district* (Sterling, Dulles, ...), not a company.
The reliable operator signal is the parcel owner (`PA_SUBD_NAME` from the county
parcel layer, e.g. "AMAZON DATA SERVICES"), with the project description as a
secondary source.

This module normalizes those raw strings to canonical operator names. It is a
deliberately simple substring matcher — entity resolution proper (fuzzy match,
alias tables, cross-source linking) is a later pass; this gets the public site
to clean operator names today and is the natural seed for that pass.
"""

from __future__ import annotations

import re

# (substring, canonical display). Checked in order — list the most specific
# variants first. Matched case-insensitively against owner + description text.
KNOWN_OPERATORS: list[tuple[str, str]] = [
    ("amazon data services", "Amazon (AWS)"),
    ("amazon", "Amazon (AWS)"),
    ("aws", "Amazon (AWS)"),
    ("microsoft", "Microsoft"),
    ("google", "Google"),
    ("meta platforms", "Meta"),
    ("facebook", "Meta"),
    ("quality technology", "QTS"),  # QTS = Quality Technology Services
    ("qts", "QTS"),
    ("equinix", "Equinix"),
    ("digital realty", "Digital Realty"),
    ("cloudhq", "CloudHQ"),
    ("vantage", "Vantage Data Centers"),
    ("stack infrastructure", "STACK Infrastructure"),
    ("aligned", "Aligned Data Centers"),
    ("compass", "Compass Datacenters"),
    ("edgeconnex", "EdgeConneX"),
    ("iron mountain", "Iron Mountain"),
    ("cyrusone", "CyrusOne"),
    ("coresite", "CoreSite"),
    ("databank", "DataBank"),
    ("flexential", "Flexential"),
    ("sabey", "Sabey"),
    ("prime data", "Prime Data Centers"),
    ("ntt", "NTT"),
    ("switch", "Switch"),
]

# Entity suffixes to strip when falling back to a raw owner string for display.
_SUFFIX_RE = re.compile(
    r"\b(l\.?l\.?c\.?|l\.?p\.?|inc\.?|corp\.?|co\.?|company|holdings?|trust|"
    r"realty|properties|investments?|development|ventures?)\b\.?",
    re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[,\.]+\s*$")

# Subdivision names that are generic real-estate containers, not operators.
# When the parcel owner-of-record looks like one of these and isn't a known
# operator, we say "Unknown" rather than invent a company. Distinguishing a
# real single-tenant owner from a multi-tenant park is an entity-resolution
# problem; tax-owner data or LLM classification is the proper fix.
_GENERIC_OWNER_RE = re.compile(
    r"\b(business\s+park|business\s+center|business\s+centre|commerce\s+cent(er|re)|"
    r"office\s+park|industrial\s+park|business\s+campus|town\s+cent(er|re)|"
    r"subdivision|condo(minium)?|plaza|land\s+bay|data\s+site)\b",
    re.IGNORECASE,
)


def _match_known(text: str | None) -> str | None:
    if not text:
        return None
    low = text.lower()
    for needle, canonical in KNOWN_OPERATORS:
        if needle in low:
            return canonical
    return None


def _clean_owner(owner: str) -> str:
    """Title-case a raw parcel-owner string and drop entity suffixes for display."""
    cleaned = _SUFFIX_RE.sub("", owner).strip()
    cleaned = _PUNCT_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.title() if cleaned else owner.title()


def normalize_operator(owner: str | None = None, *fallback_texts: str | None) -> str:
    """Resolve a canonical operator name.

    Priority:
      1. A known operator matched in the parcel owner or any fallback text.
      2. The parcel owner string itself, cleaned for display (it is a real
         owner-of-record even when not in the known list).
      3. "Unknown" (fallback texts like the magisterial district are not used
         as a last resort — they are noise, not operators).
    """
    for text in (owner, *fallback_texts):
        canonical = _match_known(text)
        if canonical:
            return canonical
    if owner and owner.strip() and not _GENERIC_OWNER_RE.search(owner):
        return _clean_owner(owner)
    return "Unknown"
