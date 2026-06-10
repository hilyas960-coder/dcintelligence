"""Database ORM models — SQLAlchemy 2.0 typed style.

Design principles:
- `Project` is the canonical join entity. Permits and power plants foreign-key to it.
- `project_id` is nullable on source-specific tables — entity resolution happens
  as a separate pass after raw ingestion.
- Every source-specific table keeps `raw_data` JSONB. Never lose the original.
- `source_runs` logs every scraper execution for operational visibility.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class for all ORM models."""

    type_annotation_map = {
        dict: JSONB,
        list[str]: ARRAY(String),
    }


# ─── Canonical entities ─────────────────────────────────────


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    company_type: Mapped[str | None] = mapped_column(String(50))
    # 'operator' | 'developer' | 'gc' | 'mep' | 'utility' | 'other'
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    projects: Mapped[list[Project]] = relationship(back_populates="operator")


class Location(Base):
    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    lng: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    address: Mapped[str | None] = mapped_column(Text)
    county: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(2))
    utility_territory: Mapped[str | None] = mapped_column(String(100))
    submarket: Mapped[str | None] = mapped_column(String(100))
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSONB)

    __table_args__ = (Index("ix_locations_county_state", "county", "state"),)

    projects: Mapped[list[Project]] = relationship(back_populates="location")


class Project(Base):
    """The canonical project entity — join key for everything else."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    canonical_name: Mapped[str | None] = mapped_column(String(500))
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    project_type: Mapped[str | None] = mapped_column(String(50))
    # 'data_center' | 'power_plant' | 'substation' | 'transmission' | 'other'
    status: Mapped[str | None] = mapped_column(String(50))
    # 'announced' | 'permitted' | 'under_construction' | 'operational' | 'cancelled'
    mw_capacity: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSONB)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    operator: Mapped[Company | None] = relationship(back_populates="projects")
    location: Mapped[Location | None] = relationship(back_populates="projects")
    permits: Mapped[list[Permit]] = relationship(back_populates="project")
    power_plants: Mapped[list[PowerPlant]] = relationship(back_populates="project")

    __table_args__ = (
        Index("ix_projects_status", "status"),
        Index("ix_projects_type", "project_type"),
    )


# ─── Source-specific tables ─────────────────────────────────

class Permit(Base):
    """Building/land permits from county jurisdictions.

    Generic schema that works across counties. Source-specific fields
    are preserved in raw_data JSONB for fidelity.

    Adding a new county = a new scraper that maps source fields to this schema.
    No table-per-county. One Permit table, source-tagged.
    """

    __tablename__ = "permits"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))

    # ── Identity ──
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    # e.g. 'loudoun_county', 'prince_william_county'
    permit_number: Mapped[str | None] = mapped_column(String(100))

    # ── Source-original type strings (NOT normalized) ──
    permit_type_raw: Mapped[str | None] = mapped_column(String(100))
    permit_work_class_raw: Mapped[str | None] = mapped_column(String(100))
    permit_status_raw: Mapped[str | None] = mapped_column(String(100))

    # ── Normalized type (for cross-county queries) ──
    permit_type_normalized: Mapped[str | None] = mapped_column(String(50))
    # 'commercial_building' | 'commercial_electrical' | 'commercial_mechanical' |
    # 'commercial_plumbing' | 'zoning_commercial' | 'land_development' | 'other'

    # ── Dates ──
    filed_date: Mapped[date | None] = mapped_column(Date)
    issued_date: Mapped[date | None] = mapped_column(Date)
    finalized_date: Mapped[date | None] = mapped_column(Date)
    expire_date: Mapped[date | None] = mapped_column(Date)

    # ── Project details ──
    description: Mapped[str | None] = mapped_column(Text)
    applicant_raw: Mapped[str | None] = mapped_column(Text)

    # ── Address (structured + display) ──
    address_line: Mapped[str | None] = mapped_column(Text)
    address_street: Mapped[str | None] = mapped_column(String(255))
    address_unit: Mapped[str | None] = mapped_column(String(50))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(2))
    zip_code: Mapped[str | None] = mapped_column(String(20))
    parcel_id: Mapped[str | None] = mapped_column(String(100))

    # ── Project size ──
    valuation: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    square_feet: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))

    # ── Computed flags (set at ingest time, indexed for fast queries) ──
    is_data_center_related: Mapped[bool] = mapped_column(default=False, nullable=False)

    # ── Source raw + provenance ──
    raw_data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    raw_url: Mapped[str | None] = mapped_column(Text)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    project: Mapped[Project | None] = relationship(back_populates="permits")

    __table_args__ = (
        UniqueConstraint("source", "permit_number", name="uq_permits_source_number"),
        Index("ix_permits_filed_date", "filed_date"),
        Index("ix_permits_project", "project_id"),
        Index("ix_permits_source", "source"),
        Index("ix_permits_dc_filed", "is_data_center_related", "filed_date"),
        Index("ix_permits_normalized_type", "permit_type_normalized"),
    )



class PowerPlant(Base):
    __tablename__ = "power_plants"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    eia_plant_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    plant_name: Mapped[str | None] = mapped_column(String(255))
    utility_id: Mapped[str | None] = mapped_column(String(50))
    utility_name: Mapped[str | None] = mapped_column(String(255))
    primary_fuel: Mapped[str | None] = mapped_column(String(50))
    nameplate_mw: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    operating_date: Mapped[date | None] = mapped_column(Date)
    raw_data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped[Project | None] = relationship(back_populates="power_plants")

    __table_args__ = (Index("ix_power_plants_fuel", "primary_fuel"),)


# ─── Operational ────────────────────────────────────────────


class SourceRun(Base):
    """Log row for every scraper execution. Operational visibility."""

    __tablename__ = "source_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_name: Mapped[str] = mapped_column(String(100), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="running")
    # 'running' | 'success' | 'failed' | 'partial'
    records_ingested: Mapped[int] = mapped_column(default=0)
    records_failed: Mapped[int] = mapped_column(default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    run_metadata: Mapped[dict | None] = mapped_column(JSONB)

    __table_args__ = (
        Index("ix_source_runs_source_started", "source_name", "started_at"),
    )
