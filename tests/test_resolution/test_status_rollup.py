"""Pure-logic tests for status rollup and operator normalization — no DB."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from src.common.operators import normalize_operator
from src.resolution.entity_resolver import rollup_status


def _permit(filed=None, issued=None, finalized=None):
    return SimpleNamespace(filed_date=filed, issued_date=issued, finalized_date=finalized)


def test_rollup_picks_most_advanced_stage():
    permits = [
        _permit(filed=date(2025, 1, 1)),                       # announced
        _permit(filed=date(2025, 2, 1), issued=date(2025, 3, 1)),  # under_construction
    ]
    assert rollup_status(permits) == "under_construction"


def test_rollup_operational_wins():
    permits = [
        _permit(filed=date(2025, 1, 1), issued=date(2025, 2, 1)),
        _permit(filed=date(2025, 1, 1), issued=date(2025, 2, 1), finalized=date(2025, 6, 1)),
    ]
    assert rollup_status(permits) == "operational"


def test_rollup_filed_only_is_announced():
    assert rollup_status([_permit(filed=date(2025, 1, 1))]) == "announced"


def test_operator_known_from_parcel_owner():
    assert normalize_operator("AMAZON DATA SERVICES LLC") == "Amazon (AWS)"


def test_operator_generic_park_is_unknown():
    assert normalize_operator("Nova 1 Business Park Ld Condo") == "Unknown"


def test_operator_unknown_real_owner_is_cleaned():
    # not a known operator, not a generic container -> cleaned owner string
    assert normalize_operator("Vadata Holdings LLC") == "Vadata"
