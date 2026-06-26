"""Parcel-keyed entity resolution for county permits.

Groups substantive data-center permits by (source, parcel) — every permit on a
parcel belongs to the same physical project/campus — then upserts a canonical
`Project` per parcel, a `Company` per operator, and a `Location` per parcel, and
links the permits to the project.

Deterministic and idempotent:
  - Company is keyed on canonical operator name.
  - Project is keyed on (source, parcel_id), stored in `Project.metadata`.
  - Re-running updates in place instead of duplicating.

This is Phase 0. It does not yet do cross-source matching (permit campus to EIA
plant) or fuzzy operator disambiguation — those are later passes that can read
these canonical rows as their starting point.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.dc_keywords import is_substantive_dc_project
from src.common.loudoun_parcels import lookup_parcels
from src.common.models import Company, Location, Permit, Project
from src.common.operators import normalize_operator

# Source -> human county. Mirrors the export's derivation; lives here so the
# resolver is self-contained.
_COUNTY_BY_SOURCE = {"loudoun_county": "Loudoun County"}

# Permit lifecycle -> canonical project status, ranked so a group rolls up to its
# most-advanced permit.
_STATUS_RANK = {"announced": 1, "permitted": 2, "under_construction": 3, "operational": 4}


def _permit_status(pm: Permit) -> str:
    if pm.finalized_date:
        return "operational"
    if pm.issued_date:
        return "under_construction"
    return "announced"


def rollup_status(permits: list[Permit]) -> str:
    """Most-advanced lifecycle stage across a parcel's permits."""
    best = "announced"
    for pm in permits:
        s = _permit_status(pm)
        if _STATUS_RANK[s] > _STATUS_RANK[best]:
            best = s
    return best


def _county_for(source: str) -> str | None:
    return _COUNTY_BY_SOURCE.get(source)


def _project_name(operator: str, rep: Permit, parcel: str) -> str:
    where = rep.address_street or rep.city or f"Parcel {parcel}"
    base = operator if operator != "Unknown" else "Data center"
    return f"{base} — {where}".strip()[:480]


def _get_or_create_company(
    session: Session, cache: dict[str, Company], name: str, raw_owner: str | None
) -> Company:
    if name in cache:
        company = cache[name]
    else:
        company = session.execute(
            select(Company).where(Company.canonical_name == name)
        ).scalar_one_or_none()
        if company is None:
            company = Company(canonical_name=name, company_type="operator", aliases=[])
            session.add(company)
            session.flush()
        cache[name] = company
    # track the raw owner-of-record string as an alias for provenance
    if raw_owner and raw_owner not in (company.aliases or []):
        company.aliases = [*(company.aliases or []), raw_owner]
    return company


def _find_project(session: Session, source: str, parcel: str) -> Project | None:
    return session.execute(
        select(Project)
        .where(Project.metadata_json["parcel_id"].astext == parcel)
        .where(Project.metadata_json["source"].astext == source)
    ).scalar_one_or_none()


def _ensure_location(
    session: Session, project: Project, pinfo: dict[str, Any],
    source: str, rep: Permit, parcel: str,
) -> None:
    loc = session.get(Location, project.location_id) if project.location_id else None
    if loc is None:
        loc = Location()
        session.add(loc)
    loc.lat = pinfo.get("lat")
    loc.lng = pinfo.get("lng")
    loc.address = rep.address_line
    loc.county = _county_for(source)
    loc.state = rep.state
    loc.metadata_json = {"parcel_id": parcel, "source": source}
    session.flush()
    project.location_id = loc.id


def resolve(
    session: Session,
    *,
    geocode: bool = True,
    cache_path: str = "data/loudoun_parcel_cache.json",
    logger: structlog.stdlib.BoundLogger | None = None,
) -> dict[str, int]:
    """Resolve substantive DC permits into canonical projects. Mutates `session`
    (caller commits or rolls back). Returns run statistics."""
    log = logger or structlog.get_logger(__name__)

    permits = list(
        session.execute(
            select(Permit)
            .where(Permit.is_data_center_related.is_(True))
            .order_by(Permit.filed_date.desc().nullslast())
        ).scalars().all()
    )
    permits = [
        pm for pm in permits
        if pm.parcel_id
        and is_substantive_dc_project(
            pm.description, pm.permit_work_class_raw, pm.permit_type_raw,
            float(pm.square_feet) if pm.square_feet is not None else None,
            float(pm.valuation) if pm.valuation is not None else None,
        )
    ]

    groups: dict[tuple[str, str], list[Permit]] = defaultdict(list)
    for pm in permits:
        groups[(pm.source, pm.parcel_id)].append(pm)

    parcels: dict[str, dict[str, Any]] = {}
    if geocode:
        pins = [p for (s, p) in groups if s == "loudoun_county"]
        if pins:
            parcels = lookup_parcels(pins, cache_path, logger=log)

    company_cache: dict[str, Company] = {}
    stats = {"permits": len(permits), "groups": len(groups),
             "projects_created": 0, "projects_updated": 0,
             "companies": 0, "permits_linked": 0}

    for (source, parcel), group in groups.items():
        pinfo = parcels.get(parcel, {})
        operator = normalize_operator(pinfo.get("owner"), *(pm.description for pm in group))
        company = None
        if operator != "Unknown":
            company = _get_or_create_company(session, company_cache, operator, pinfo.get("owner"))

        rep = group[0]  # most recent (ordered desc above)
        project = _find_project(session, source, parcel)
        if project is None:
            project = Project()
            session.add(project)
            stats["projects_created"] += 1
        else:
            stats["projects_updated"] += 1

        project.canonical_name = _project_name(operator, rep, parcel)
        project.operator_id = company.id if company else None
        project.project_type = "data_center"
        project.status = rollup_status(group)
        project.mw_capacity = None  # permits don't carry capacity
        project.metadata_json = {
            "parcel_id": parcel,
            "source": source,
            "permit_count": len(group),
            "permit_numbers": [pm.permit_number for pm in group][:25],
            "resolved_by": "parcel",
        }
        session.flush()  # assign project.id

        _ensure_location(session, project, pinfo, source, rep, parcel)

        for pm in group:
            if pm.project_id != project.id:
                pm.project_id = project.id
                stats["permits_linked"] += 1

    stats["companies"] = len(company_cache)
    log.info("entity_resolution.complete", **stats)
    return stats
