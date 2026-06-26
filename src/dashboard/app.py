"""DC Intel — internal dashboard.

Run locally:
    poetry run streamlit run src/dashboard/app.py

For showing the product to potential customers. Not yet hardened for
multi-tenant production use. That comes later with Next.js + Clerk.
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from src.common.db import get_session
from src.dashboard import queries

# ── Page setup ─────────────────────────────────────────────

st.set_page_config(
    page_title="DC Intel — Data Center Construction Pipeline",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Light professional styling
st.markdown(
    """
    <style>
        .block-container { padding-top: 2rem; padding-bottom: 2rem; }
        [data-testid="stMetricValue"] { font-size: 1.6rem; }
        [data-testid="stMetricLabel"] { font-size: 0.85rem; color: #4a4a4a; }
        h1 { font-weight: 600; }
        h2, h3 { font-weight: 500; color: #1f2937; }
        .small-muted { color: #6b7280; font-size: 0.85rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ── Cached data layer ─────────────────────────────────────


@st.cache_data(ttl=300, show_spinner="Loading pipeline data...")
def load_headline_metrics(days: int) -> dict:
    with get_session() as s:
        return queries.headline_metrics(s, days=days)


@st.cache_data(ttl=300, show_spinner="Loading recent filings...")
def load_recent_permits(days: int, limit: int) -> pd.DataFrame:
    with get_session() as s:
        return queries.recent_dc_permits(s, days=days, limit=limit)


@st.cache_data(ttl=300, show_spinner="Loading operator pipeline...")
def load_operator_pipeline(days: int, dc_only: bool) -> pd.DataFrame:
    with get_session() as s:
        return queries.permits_by_operator(s, days=days, dc_only=dc_only)


@st.cache_data(ttl=300, show_spinner="Loading trend data...")
def load_weekly_trend(days: int) -> pd.DataFrame:
    with get_session() as s:
        return queries.permits_weekly_trend(s, days=days)


@st.cache_data(ttl=300, show_spinner="Loading top deals...")
def load_top_permits(days: int, limit: int) -> pd.DataFrame:
    with get_session() as s:
        return queries.top_dc_permits_by_value(s, days=days, limit=limit)


# ── Sidebar filters ───────────────────────────────────────

with st.sidebar:
    st.markdown("### Filters")
    days = st.select_slider(
        "Time window (days)",
        options=[7, 14, 30, 60, 90, 180, 365],
        value=180,
        help="How far back to look at permit filings",
    )
    st.markdown("---")
    st.markdown("### About")
    st.markdown(
        '<div class="small-muted">'
        "Real-time intelligence on data center construction "
        "permits in Loudoun County, VA. New permits appear within "
        "24 hours of filing — months before GC selection."
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown("---")
    st.markdown("**Sources**")
    st.markdown("- Loudoun County LandMARC")
    st.markdown("- EIA Form 860 / 860M")
    st.markdown("---")
    if st.button("Refresh data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()


# ── Header ─────────────────────────────────────────────────

st.title("Data Center Construction Pipeline")
st.markdown(
    '<div class="small-muted">'
    "Find data center projects before the GC is selected."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown("")

metrics = load_headline_metrics(days)

col1, col2, col3, col4 = st.columns(4)
col1.metric(
    "Data Center Permits",
    f"{metrics['dc_permits']:,}",
    help=f"DC-related permits filed in last {days} days",
)
col2.metric(
    "Total Pipeline Value",
    f"${metrics['dc_value']/1_000_000:,.1f}M",
    help="Sum of valuations on DC-flagged permits",
)
col3.metric(
    "Filed Last 7 Days",
    f"{metrics['dc_last_7_days']:,}",
    help="New DC permits in the last week",
)
col4.metric(
    "All Commercial Permits",
    f"{metrics['total_permits']:,}",
    help=f"All commercial permits (DC + other) in last {days} days",
)

if metrics["latest_dc_filing"]:
    st.caption(f"Latest DC filing: {metrics['latest_dc_filing']}")

st.markdown("---")


# ── Section: Today's Signal ────────────────────────────────

st.subheader("Today's Signal — Recent DC Permits")
st.markdown(
    '<div class="small-muted">'
    "Permits filed in the last 14 days that match data-center keywords. "
    "This is the morning-brief view a BD lead would scan."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown("")

recent = load_recent_permits(days=14, limit=100)
if recent.empty:
    st.info("No DC permits filed in the last 14 days.")
else:
    display_df = recent.copy()
    if "valuation" in display_df.columns:
        display_df["valuation"] = display_df["valuation"].apply(
            lambda v: f"${v:,.0f}" if pd.notna(v) else "—"
        )
    if "description" in display_df.columns:
        display_df["description"] = display_df["description"].fillna("").str.slice(0, 140)
    column_config = {
        "filed_date": st.column_config.DateColumn("Filed"),
        "permit_number": "Permit #",
        "permit_type_normalized": "Type",
        "applicant_raw": "Applicant",
        "address_line": "Address",
        "valuation": "Value",
        "description": "Description",
        "permit_status_raw": "Status",
    }
    st.dataframe(
        display_df,
        hide_index=True,
        use_container_width=True,
        column_config=column_config,
    )

st.markdown("---")


# ── Section: Top Pipeline by Operator ──────────────────────

st.subheader("Pipeline by Operator")
st.markdown(
    '<div class="small-muted">'
    "Operators driving DC construction. Useful for prioritizing outreach."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown("")

col_a, col_b = st.columns([3, 2])
ops = load_operator_pipeline(days=days, dc_only=True)

if ops.empty:
    col_a.info("No operator data in the selected window.")
else:
    ops_display = ops.head(15).copy()
    ops_display["total_value_millions"] = ops_display["total_value"].fillna(0) / 1_000_000

    chart = (
        alt.Chart(ops_display)
        .mark_bar(color="#3b82f6")
        .encode(
            x=alt.X("total_value_millions:Q", title="Total Permit Value ($M)"),
            y=alt.Y("operator:N", sort="-x", title=None),
            tooltip=[
                alt.Tooltip("operator:N", title="Operator"),
                alt.Tooltip("permit_count:Q", title="Permits"),
                alt.Tooltip("total_value_millions:Q", title="Value ($M)", format=",.2f"),
            ],
        )
        .properties(height=400)
    )
    col_a.altair_chart(chart, use_container_width=True)

    with col_b:
        st.markdown("**Top 10 by Value**")
        top_table = ops_display.head(10)[["operator", "permit_count", "total_value"]].copy()
        top_table["total_value"] = top_table["total_value"].apply(
            lambda v: f"${v/1_000_000:,.1f}M" if pd.notna(v) and v else "—"
        )
        top_table.columns = ["Operator", "Permits", "Value"]
        st.dataframe(top_table, hide_index=True, use_container_width=True)

st.markdown("---")


# ── Section: Weekly Trend ──────────────────────────────────

st.subheader("Permit Volume Trend")
st.markdown(
    '<div class="small-muted">'
    "Weekly permit filings. Data center activity vs. other commercial."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown("")

trend = load_weekly_trend(days=days)
if trend.empty:
    st.info("No trend data in the selected window.")
else:
    chart = (
        alt.Chart(trend)
        .mark_bar()
        .encode(
            x=alt.X("week:T", title="Week"),
            y=alt.Y("count:Q", title="Permits Filed"),
            color=alt.Color(
                "category:N",
                title=None,
                scale=alt.Scale(
                    domain=["Data Center", "Other Commercial"],
                    range=["#2563eb", "#cbd5e1"],
                ),
            ),
            tooltip=[
                alt.Tooltip("week:T", title="Week of"),
                alt.Tooltip("category:N", title="Type"),
                alt.Tooltip("count:Q", title="Permits"),
            ],
        )
        .properties(height=350)
    )
    st.altair_chart(chart, use_container_width=True)

st.markdown("---")


# ── Section: Top Deals ─────────────────────────────────────

st.subheader("Top Deals — Highest-Value DC Permits")
st.markdown(
    '<div class="small-muted">'
    "Big-ticket projects in the window. These are where the contractor BD money is."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown("")

top = load_top_permits(days=days, limit=25)
if top.empty:
    st.info("No high-value DC permits in the window.")
else:
    top_display = top.copy()
    if "valuation" in top_display.columns:
        top_display["valuation"] = top_display["valuation"].apply(
            lambda v: f"${v:,.0f}" if pd.notna(v) else "—"
        )
    if "description" in top_display.columns:
        top_display["description"] = top_display["description"].fillna("").str.slice(0, 140)
    column_config = {
        "filed_date": st.column_config.DateColumn("Filed"),
        "permit_number": "Permit #",
        "applicant_raw": "Applicant",
        "permit_type_normalized": "Type",
        "address_line": "Address",
        "valuation": "Value",
        "description": "Description",
    }
    st.dataframe(
        top_display,
        hide_index=True,
        use_container_width=True,
        column_config=column_config,
    )

# ── Footer ─────────────────────────────────────────────────

st.markdown("---")
st.caption(
    f"DC Intel — internal preview · Power plants in DB: {metrics['power_plants']:,} · "
    "Data refreshes every 5 minutes from cached queries"
)
