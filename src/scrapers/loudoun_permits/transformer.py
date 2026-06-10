"""Transform raw Loudoun ArcGIS permit records into Permit ORM instances.

Pure-function module — no network, no DB. Unit-testable without mocks.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import structlog

from src.common.dc_keywords import is_data_center_related
from src.common.models import Permit


def transform_records(
    raw_records: list[dict[str, Any]],
    layer_name: str,
    permit_type_normalization: dict[str, str],
    logger: structlog.stdlib.BoundLogger | None = None,
) -> list[Permit]:
    """Convert raw ArcGIS records to Permit instances.

    Args:
        raw_records: List of ArcGIS feature dicts (each with `attributes`).
        layer_name: 'submitted' or 'issued' — written into raw_data for provenance.
        permit_type_normalization: source-string → canonical-string mapping.
        logger: structlog logger; uses module default if not provided.

    Returns:
        List of Permit ORM instances ready to persist.
    """
    log = logger or structlog.get_logger(__name__)
    permits: list[Permit] = []

    for rec in raw_records:
        attrs = rec.get("attributes", {})

        permit_number = attrs.get("PermitNumber")
        if not permit_number:
            continue  # skip records without an ID — can't dedupe them

        try:
            permit_type_raw = attrs.get("PermitType")
            description = attrs.get("DESCRIPTION") or ""
            address_line = _build_full_address(attrs)

            permits.append(
                Permit(
                    source="loudoun_county",
                    permit_number=str(permit_number).strip(),

                    # Source-original
                    permit_type_raw=permit_type_raw,
                    permit_work_class_raw=attrs.get("PermitWorkClass"),
                    permit_status_raw=attrs.get("PermitStatus"),

                    # Normalized for cross-county queries
                    permit_type_normalized=permit_type_normalization.get(
                        permit_type_raw, "other"
                    ),

                    # Dates
                    filed_date=_parse_arcgis_date(attrs.get("APPLYDATE")),
                    issued_date=_parse_arcgis_date(attrs.get("ISSUEDATE")),
                    finalized_date=_parse_arcgis_date(attrs.get("FINALIZEDATE")),
                    expire_date=_parse_arcgis_date(attrs.get("EXPIREDATE")),

                    # Project details
                    description=description or None,
                    applicant_raw=attrs.get("NAME"),

                    # Address (structured + display)
                    address_line=address_line,
                    address_street=_build_street(attrs),
                    address_unit=attrs.get("UNITORSUITE") or None,
                    city=attrs.get("CITY"),
                    state=attrs.get("STATE"),
                    zip_code=None,  # Loudoun doesn't return ZIP in this endpoint
                    parcel_id=attrs.get("ParcelPIN"),

                    # Size & value
                    valuation=_safe_decimal(attrs.get("VALUE")),
                    square_feet=_safe_decimal(attrs.get("SQUAREFEET")),

                    # The flag that makes our product valuable.
                    # Check description, permit type, and address — any match flips it.
                    is_data_center_related=is_data_center_related(
                        description,
                        permit_type_raw,
                        address_line,
                    ),

                    # Provenance — keep everything original for debugging and re-processing
                    raw_data={
                        "layer": layer_name,
                        "attributes": attrs,
                    },
                )
            )
        except Exception as e:
            log.warning(
                "loudoun.transform_skip",
                permit_number=permit_number,
                error=str(e),
            )
            continue

    log.info(
        "loudoun.transformed",
        layer=layer_name,
        input=len(raw_records),
        output=len(permits),
    )
    return permits


# ── Helpers ────────────────────────────────────────────────


def _parse_arcgis_date(value: Any) -> date | None:
    """ArcGIS dates come as epoch milliseconds. Convert to a date.

    Returns None for missing, zero, or unparseable values.
    """
    if value is None or value == "" or value == 0:
        return None
    try:
        # ArcGIS returns milliseconds since epoch
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).date()
    except (ValueError, TypeError, OSError):
        return None


def _safe_decimal(value: Any) -> Decimal | None:
    """Convert messy numeric values to Decimal. None for unparseable."""
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
        # Loudoun encodes "no value" as 0; treat 0 as None for cleaner queries
        return d if d != 0 else None
    except (InvalidOperation, ValueError):
        return None


def _build_full_address(attrs: dict[str, Any]) -> str | None:
    """Assemble a display-ready full address from Loudoun's parts.

    Loudoun stores address in many sub-fields. We concatenate for the
    'address_line' display column. Structured parts stay in their own columns.
    """
    parts = [
        attrs.get("ADDRESSLINE1"),
        attrs.get("PREDIRECTION"),
        attrs.get("STREETTYPE"),
        attrs.get("POSTDIRECTION"),
        attrs.get("ADDRESSLINE2"),
        attrs.get("ADDRESSLINE3"),
    ]
    unit = attrs.get("UNITORSUITE")
    if unit:
        parts.append(f"Unit {unit}")
    city = attrs.get("CITY")
    state = attrs.get("STATE")
    if city:
        parts.append(city)
    if state:
        parts.append(state)

    joined = " ".join(str(p).strip() for p in parts if p)
    return joined or None


def _build_street(attrs: dict[str, Any]) -> str | None:
    """Just the street portion (without city/state)."""
    parts = [
        attrs.get("ADDRESSLINE1"),
        attrs.get("PREDIRECTION"),
        attrs.get("STREETTYPE"),
        attrs.get("POSTDIRECTION"),
    ]
    joined = " ".join(str(p).strip() for p in parts if p)
    return joined or None
