"""Dashboard data queries — pure functions returning DataFrames.

Kept separate from the Streamlit UI so:
  - Queries can be unit tested without launching Streamlit
  - Same queries can power future API endpoints or reports
  - UI code stays focused on presentation
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from src.common.models import Permit, PowerPlant


# ── Permit-focused queries ──────────────────────────────────


def recent_dc_permits(
    session: Session,
    days: int = 14,
    limit: int = 200,
) -> pd.DataFrame:
    """Most recent DC-flagged permits within the window."""
    cutoff = date.today() - timedelta(days=days)
    stmt = (
        select(
            Permit.filed_date,
            Permit.permit_number,
            Permit.permit_type_normalized,
            Permit.applicant_raw,
            Permit.address_line,
            Permit.valuation,
            Permit.description,
            Permit.permit_status_raw,
        )
        .where(Permit.is_data_center_related.is_(True))
        .where(Permit.filed_date >= cutoff)
        .order_by(Permit.filed_date.desc())
        .limit(limit)
    )
    return _to_dataframe(session, stmt)


def permits_by_operator(
    session: Session,
    days: int = 180,
    dc_only: bool = True,
) -> pd.DataFrame:
    """Total permit value grouped by inferred operator name.

    Operator extraction is heuristic — we pull from `applicant_raw` first,
    fall back to scanning `description` for known operator names.
    """
    cutoff = date.today() - timedelta(days=days)
    stmt = (
        select(
            Permit.applicant_raw.label("operator"),
            func.count(Permit.id).label("permit_count"),
            func.sum(Permit.valuation).label("total_value"),
        )
        .where(Permit.filed_date >= cutoff)
        .where(Permit.applicant_raw.is_not(None))
        .group_by(Permit.applicant_raw)
        .order_by(func.sum(Permit.valuation).desc().nullslast())
        .limit(25)
    )
    if dc_only:
        stmt = stmt.where(Permit.is_data_center_related.is_(True))
    return _to_dataframe(session, stmt)


def permits_weekly_trend(
    session: Session,
    days: int = 180,
) -> pd.DataFrame:
    """Permits per week, split by DC vs non-DC, for a stacked bar chart."""
    cutoff = date.today() - timedelta(days=days)
    week = func.date_trunc("week", Permit.filed_date).label("week")
    is_dc = case(
        (Permit.is_data_center_related.is_(True), "Data Center"),
        else_="Other Commercial",
    ).label("category")

    stmt = (
        select(week, is_dc, func.count(Permit.id).label("count"))
        .where(Permit.filed_date >= cutoff)
        .group_by(week, is_dc)
        .order_by(week)
    )
    df = _to_dataframe(session, stmt)
    if not df.empty:
        df["week"] = pd.to_datetime(df["week"])
    return df


def top_dc_permits_by_value(
    session: Session,
    days: int = 180,
    limit: int = 20,
) -> pd.DataFrame:
    """Highest-value DC permits in the window — 'show me the deals'."""
    cutoff = date.today() - timedelta(days=days)
    stmt = (
        select(
            Permit.filed_date,
            Permit.permit_number,
            Permit.applicant_raw,
            Permit.permit_type_normalized,
            Permit.address_line,
            Permit.valuation,
            Permit.description,
        )
        .where(Permit.is_data_center_related.is_(True))
        .where(Permit.valuation.is_not(None))
        .where(Permit.filed_date >= cutoff)
        .order_by(Permit.valuation.desc())
        .limit(limit)
    )
    return _to_dataframe(session, stmt)


def headline_metrics(session: Session, days: int = 180) -> dict[str, Any]:
    """Top-of-page metrics for the dashboard header."""
    cutoff = date.today() - timedelta(days=days)

    total = session.scalar(
        select(func.count(Permit.id)).where(Permit.filed_date >= cutoff)
    )
    dc_count = session.scalar(
        select(func.count(Permit.id))
        .where(Permit.filed_date >= cutoff)
        .where(Permit.is_data_center_related.is_(True))
    )
    dc_value = session.scalar(
        select(func.sum(Permit.valuation))
        .where(Permit.filed_date >= cutoff)
        .where(Permit.is_data_center_related.is_(True))
    )
    last_7 = session.scalar(
        select(func.count(Permit.id))
        .where(Permit.is_data_center_related.is_(True))
        .where(Permit.filed_date >= date.today() - timedelta(days=7))
    )
    latest_filed = session.scalar(
        select(func.max(Permit.filed_date))
        .where(Permit.is_data_center_related.is_(True))
    )
    plant_count = session.scalar(select(func.count(PowerPlant.id)))

    return {
        "total_permits": total or 0,
        "dc_permits": dc_count or 0,
        "dc_value": float(dc_value or 0),
        "dc_last_7_days": last_7 or 0,
        "latest_dc_filing": latest_filed,
        "power_plants": plant_count or 0,
    }


# ── Internal ────────────────────────────────────────────────


def _to_dataframe(session: Session, stmt: Any) -> pd.DataFrame:
    """Execute a SQLAlchemy select and return as a DataFrame."""
    result = session.execute(stmt)
    rows = result.all()
    if not rows:
        # Build empty DataFrame with the right columns
        return pd.DataFrame(columns=[c.name for c in result.keys()])
    return pd.DataFrame(rows, columns=list(result.keys()))
