"""Export the normalized DB into the public site's data file.

This closes the pipeline loop:

    scrape -> normalize -> Postgres -> [this script] -> site/data/projects.json -> build.py -> live site

Two modes:

  (default)        Export canonical `Project` rows (operator + location joined).
                   This is the correct long-term view and requires the
                   entity-resolution pass to have populated `projects`.

  --from-permits   Export DC-flagged `Permit` rows as provisional project
                   records. Use this before entity resolution is wired up so
                   the site has real data today. Permits lack MW and usually
                   lack coordinates, so the map may be sparse in this mode.

Usage:
    poetry run python scripts/export_site_data.py
    poetry run python scripts/export_site_data.py --from-permits
    poetry run python scripts/export_site_data.py --from-permits --build
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import click
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from src.common.db import get_session
from src.common.dc_keywords import is_substantive_dc_project
from src.common.logging import configure_logging, get_logger
from src.common.loudoun_parcels import lookup_parcels
from src.common.models import Company, Location, Permit, Project
from src.common.operators import normalize_operator

log = get_logger(__name__)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "site" / "data" / "projects.json"
PARCEL_CACHE = ROOT / "data" / "loudoun_parcel_cache.json"

# ── Vocabulary maps (DB enums -> site display labels) ──────────────────────────

# Project.status -> site status. 'cancelled' is dropped from the public site.
PROJECT_STATUS = {
    "announced": "Proposed",
    "permitted": "Permitted",
    "under_construction": "Under Construction",
    "operational": "Operational",
}

# Project types surfaced publicly by default. The site bills itself as a
# "data center & power infrastructure" tracker, so we include both.
DEFAULT_TYPES = {"data_center", "power_plant"}

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}

# ── Small helpers ──────────────────────────────────────────────────────────────


def _f(x: Any) -> float | None:
    """Decimal/number -> float (the site's JSON), preserving None."""
    if x is None:
        return None
    if isinstance(x, Decimal):
        return float(x)
    return float(x) if isinstance(x, (int, float)) else None


def _d(d: Any) -> str | None:
    """date -> ISO string, preserving None."""
    return d.isoformat() if isinstance(d, date) else None


def _state(code: str | None) -> str | None:
    """2-letter code -> full name (the site slugifies on the full name, and the
    county-boundary fetch keys on it). Pass through if already a name."""
    if not code:
        return None
    return STATE_NAMES.get(code.upper(), code)


def _county_from_source(source: str | None) -> str | None:
    """'loudoun_county' -> 'Loudoun County', 'prince_william_county' -> 'Prince William County'."""
    if not source:
        return None
    base = source.replace("_county", "").replace("_", " ").strip()
    return f"{base.title()} County" if base else None


def _humanize_source(source: str | None) -> str:
    if not source:
        return "Unknown source"
    return source.replace("_", " ").title() + (
        " Permits" if source.endswith("_county") or "permit" in source else ""
    )


def _extract_latlng(raw: Any) -> tuple[float | None, float | None]:
    """Best-effort lat/lng pull from a permit's raw_data JSON.

    County permit feeds (e.g. ArcGIS) often carry coordinates under varied keys.
    Returns (None, None) if nothing plausible is found."""
    if not isinstance(raw, dict):
        return (None, None)
    lat_keys = ("lat", "latitude", "y")
    lng_keys = ("lng", "lon", "long", "longitude", "x")

    def find(keys: tuple[str, ...]) -> float | None:
        for k, v in raw.items():
            if k.lower() in keys:
                try:
                    f = float(v)
                    if -180.0 <= f <= 180.0:
                        return f
                except (TypeError, ValueError):
                    pass
        # one level into a nested 'geometry'/'attributes' object
        for nested in ("geometry", "attributes", "location"):
            inner = raw.get(nested)
            if isinstance(inner, dict):
                got = _extract_latlng(inner)
                return got[0] if keys is lat_keys else got[1]
        return None

    return (find(lat_keys), find(lng_keys))


def _meta(mode: str) -> dict[str, Any]:
    """Preserve the operator's branding/domain from the existing file; flip the
    sample flag off and stamp today's date."""
    site_name, tagline, base_url = (
        "GridScope",
        "The U.S. data center & power infrastructure project tracker",
        "https://example.com",
    )
    if DEFAULT_OUTPUT.exists():
        try:
            old = json.loads(DEFAULT_OUTPUT.read_text()).get("meta", {})
            site_name = old.get("site_name", site_name)
            tagline = old.get("tagline", tagline)
            base_url = old.get("base_url", base_url)
        except (json.JSONDecodeError, OSError):
            pass
    return {
        "site_name": site_name,
        "tagline": tagline,
        "base_url": base_url,
        "is_sample_data": False,
        "last_updated": date.today().isoformat(),
        "generated_by": "scripts/export_site_data.py",
        "source_mode": mode,
    }


# ── Exporters ──────────────────────────────────────────────────────────────────


def export_from_projects(types: set[str], include_all_types: bool) -> list[dict[str, Any]]:
    """Canonical view: one site record per resolved Project."""
    out: list[dict[str, Any]] = []
    with get_session() as session:
        # Latest linked permit per project for provenance (parcel, permit #, source).
        latest_permit: dict[int, Permit] = {}
        permits = (
            session.execute(
                select(Permit)
                .where(Permit.project_id.is_not(None))
                .order_by(Permit.filed_date.desc().nullslast())
            )
            .scalars()
            .all()
        )
        for pm in permits:
            latest_permit.setdefault(pm.project_id, pm)

        projects = (
            session.execute(
                select(Project).options(
                    joinedload(Project.operator), joinedload(Project.location)
                )
            )
            .scalars()
            .all()
        )
        for p in projects:
            if not include_all_types and (p.project_type not in types):
                continue
            status = PROJECT_STATUS.get(p.status or "announced")
            if status is None:  # cancelled / unknown -> not public
                continue
            loc: Location | None = p.location
            op: Company | None = p.operator
            pm = latest_permit.get(p.id)
            out.append(
                {
                    "id": f"proj-{p.id}",
                    "name": p.canonical_name or (pm.description if pm else None) or "Untitled project",
                    "operator": op.canonical_name if op else "Unknown",
                    "status": status,
                    "county": (loc.county if loc else None) or (_county_from_source(pm.source) if pm else None),
                    "state": _state(loc.state if loc else (pm.state if pm else None)),
                    "capacity_mw": _f(p.mw_capacity),
                    "building_sqft": _f(pm.square_feet) if pm else None,
                    "parcel": (pm.parcel_id if pm else None),
                    "permit_id": (pm.permit_number if pm else None),
                    "permit_date": _d(pm.filed_date) if pm else None,
                    "source": _humanize_source(pm.source) if pm else "Aggregated",
                    "source_url": (pm.raw_url if pm else None),
                    "lat": _f(loc.lat) if loc else None,
                    "lng": _f(loc.lng) if loc else None,
                    "summary": (pm.description if pm else None) or "",
                }
            )
    return out


def export_from_permits(include_non_dc: bool, geocode: bool) -> list[dict[str, Any]]:
    """Provisional view: one site record per substantive DC permit.

    Applies three enrichments the raw permit lacks:
      #2 precision  — drops signs/banners/trivial scopes (is_substantive_dc_project)
      #1 operator   — real owner from the parcel layer, normalized
      #3 geocoding  — parcel centroid for the map
    """
    with get_session() as session:
        stmt = select(Permit).order_by(Permit.filed_date.desc().nullslast())
        if not include_non_dc:
            stmt = stmt.where(Permit.is_data_center_related.is_(True))
        permits = list(session.execute(stmt).scalars().all())

    # #2 — precision gate: keep only real projects.
    before = len(permits)
    permits = [
        pm
        for pm in permits
        if is_substantive_dc_project(
            pm.description,
            pm.permit_work_class_raw,
            pm.permit_type_raw,
            float(pm.square_feet) if pm.square_feet is not None else None,
            float(pm.valuation) if pm.valuation is not None else None,
        )
    ]
    log.info("precision_filter", kept=len(permits), dropped=before - len(permits))

    # #1 + #3 — resolve Loudoun parcels (coords + owner) in one batched, cached pass.
    parcels: dict[str, dict[str, Any]] = {}
    if geocode:
        pins = [pm.parcel_id for pm in permits if pm.source == "loudoun_county" and pm.parcel_id]
        if pins:
            parcels = lookup_parcels(pins, PARCEL_CACHE, logger=log)

    out: list[dict[str, Any]] = []
    for pm in permits:
        pinfo = parcels.get(pm.parcel_id or "", {})
        owner = pinfo.get("owner")

        if pm.finalized_date:
            status = "Operational"
        elif pm.issued_date:
            status = "Permitted"
        else:
            status = "Proposed"

        name = (
            (pm.description or "").strip()[:120]
            or pm.address_line
            or f"{_humanize_source(pm.source)} #{pm.permit_number}"
        )
        out.append(
            {
                "id": f"permit-{pm.id}",
                "name": name,
                "operator": normalize_operator(owner, pm.description),
                "status": status,
                "county": _county_from_source(pm.source),
                "state": _state(pm.state),
                "capacity_mw": None,  # permits don't carry MW
                "building_sqft": _f(pm.square_feet),
                "parcel": pm.parcel_id,
                "permit_id": pm.permit_number,
                "permit_date": _d(pm.filed_date),
                "source": _humanize_source(pm.source),
                "source_url": pm.raw_url,
                "lat": pinfo.get("lat"),
                "lng": pinfo.get("lng"),
                "summary": (pm.description or "").strip(),
            }
        )
    return out


# ── CLI ────────────────────────────────────────────────────────────────────────


@click.command()
@click.option("--from-permits", "from_permits", is_flag=True,
              help="Export DC-flagged permits instead of canonical projects (pre-entity-resolution).")
@click.option("--include-non-dc", is_flag=True,
              help="(permits mode) Include permits not flagged data-center-related.")
@click.option("--all-types", "all_types", is_flag=True,
              help="(projects mode) Include every project_type, not just data_center/power_plant.")
@click.option("--geocode/--no-geocode", default=True, show_default=True,
              help="(permits mode) Resolve parcel coordinates + owner via the county parcel layer (cached).")
@click.option("--output", type=click.Path(path_type=Path), default=DEFAULT_OUTPUT,
              show_default=True, help="Where to write the site data file.")
@click.option("--build", "do_build", is_flag=True,
              help="Run site/build.py after exporting to regenerate dist/.")
def main(from_permits: bool, include_non_dc: bool, all_types: bool,
         geocode: bool, output: Path, do_build: bool) -> None:
    configure_logging()
    mode = "permits" if from_permits else "canonical"
    log.info("exporting site data", mode=mode, output=str(output))

    try:
        if from_permits:
            projects = export_from_permits(include_non_dc=include_non_dc, geocode=geocode)
        else:
            projects = export_from_projects(types=DEFAULT_TYPES, include_all_types=all_types)
    except Exception as exc:  # noqa: BLE001
        log.error("export failed", error=str(exc))
        raise SystemExit(1) from exc

    if not projects:
        log.warning(
            "no records exported — the site would be empty",
            hint="if you haven't run entity resolution yet, try --from-permits",
        )

    payload = {"meta": _meta(mode), "projects": projects}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    with_coords = sum(1 for p in projects if p.get("lat") and p.get("lng"))
    log.info("wrote site data", records=len(projects), with_coordinates=with_coords,
             path=str(output))

    if do_build:
        build_py = ROOT / "site" / "build.py"
        log.info("rebuilding site", script=str(build_py))
        subprocess.run([sys.executable, str(build_py)], check=True)


if __name__ == "__main__":
    main()
