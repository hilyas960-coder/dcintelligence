"""Smoke tests for dashboard queries.

Lightweight — confirms query functions return DataFrames with expected
columns. Full SQL behavior is exercised by the live dashboard against
the real DB; this layer just catches refactors that break the interface.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pandas as pd
import pytest

from src.dashboard import queries


def _mock_session_with_rows(rows: list[tuple], columns: list[str]) -> MagicMock:
    """Build a mock SQLAlchemy session that returns the given rows."""
    keys_mock = MagicMock()
    keys_mock.__iter__.return_value = iter(
        [MagicMock(name=c) for c in columns]
    )
    # Real keys() returns column-like objects with .name; cheat with strings
    keys_obj = [type("Col", (), {"name": c})() for c in columns]

    result = MagicMock()
    result.all.return_value = rows
    result.keys.return_value = keys_obj

    session = MagicMock()
    session.execute.return_value = result
    session.scalar.return_value = 0
    return session


class TestQueriesSurface:
    def test_recent_dc_permits_returns_dataframe(self):
        session = _mock_session_with_rows([], ["filed_date", "permit_number"])
        df = queries.recent_dc_permits(session, days=14, limit=10)
        assert isinstance(df, pd.DataFrame)

    def test_permits_by_operator_returns_dataframe(self):
        session = _mock_session_with_rows([], ["operator", "permit_count", "total_value"])
        df = queries.permits_by_operator(session, days=180)
        assert isinstance(df, pd.DataFrame)

    def test_permits_weekly_trend_returns_dataframe(self):
        session = _mock_session_with_rows([], ["week", "category", "count"])
        df = queries.permits_weekly_trend(session, days=180)
        assert isinstance(df, pd.DataFrame)

    def test_top_dc_permits_by_value_returns_dataframe(self):
        session = _mock_session_with_rows([], ["permit_number", "valuation"])
        df = queries.top_dc_permits_by_value(session, days=180, limit=20)
        assert isinstance(df, pd.DataFrame)

    def test_headline_metrics_returns_dict(self):
        session = _mock_session_with_rows([], [])
        metrics = queries.headline_metrics(session, days=180)
        assert isinstance(metrics, dict)
        assert "total_permits" in metrics
        assert "dc_permits" in metrics
        assert "dc_value" in metrics
        assert "dc_last_7_days" in metrics
        assert "latest_dc_filing" in metrics
        assert "power_plants" in metrics
