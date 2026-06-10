"""Transform raw EIA API records into PowerPlant ORM instances.

Kept separate from the scraper so it's pure-function and easy to unit test
without hitting the network.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import structlog

from src.common.models import PowerPlant


def transform_records(
    raw_records: list[dict[str, Any]],
    logger: structlog.stdlib.BoundLogger | None = None,
) -> list[PowerPlant]:
    """Convert EIA raw records to PowerPlant instances.

    EIA returns one row per generator-month. We dedupe to one row per plant_id+
    generator, keeping the most recent period.
    """
    log = logger or structlog.get_logger(__name__)

    # Group by (plantid, generatorid), keep the most recent period per group
    latest_by_unit: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in raw_records:
        raw_plant_id = rec.get("plantid")
        raw_gen_id = rec.get("generatorid")
        if raw_plant_id is None or raw_gen_id is None:
            continue
        plant_id = str(raw_plant_id).strip()
        gen_id = str(raw_gen_id).strip()
        if not plant_id:
            continue
        key = (plant_id, gen_id)
        if key not in latest_by_unit:
            latest_by_unit[key] = rec
        else:
            existing_period = latest_by_unit[key].get("period", "")
            new_period = rec.get("period", "")
            if new_period > existing_period:
                latest_by_unit[key] = rec

    log.info("eia.dedup", input=len(raw_records), unique_units=len(latest_by_unit))

    # Now aggregate generators up to plants. Sum nameplate, take earliest operating date.
    plants_agg: dict[str, dict[str, Any]] = {}
    for (plant_id, _gen_id), rec in latest_by_unit.items():
        agg = plants_agg.setdefault(
            plant_id,
            {
                "eia_plant_id": plant_id,
                "plant_name": rec.get("plantName"),
                "utility_id": str(rec.get("entityid", "")) or None,
                "utility_name": rec.get("entityName"),
                "primary_fuel": rec.get("energy_source_code") or rec.get("energySourceCode"),
                "nameplate_mw_total": Decimal("0"),
                "earliest_op": None,
                "raw_units": [],
            },
        )
        nameplate = _safe_decimal(rec.get("nameplate-capacity-mw"))
        if nameplate is not None:
            agg["nameplate_mw_total"] += nameplate
        op_date = _parse_year_month(rec.get("operating-year-month"))
        if op_date is not None:
            if agg["earliest_op"] is None or op_date < agg["earliest_op"]:
                agg["earliest_op"] = op_date
        agg["raw_units"].append(rec)

    log.info("eia.plants_aggregated", count=len(plants_agg))

    models: list[PowerPlant] = []
    for plant_id, agg in plants_agg.items():
        try:
            models.append(
                PowerPlant(
                    eia_plant_id=plant_id,
                    plant_name=agg["plant_name"],
                    utility_id=agg["utility_id"],
                    utility_name=agg["utility_name"],
                    primary_fuel=agg["primary_fuel"],
                    nameplate_mw=agg["nameplate_mw_total"] or None,
                    operating_date=agg["earliest_op"],
                    raw_data={"units": agg["raw_units"]},
                )
            )
        except Exception as e:
            log.warning("eia.transform_skip", plant_id=plant_id, error=str(e))
            continue

    return models


def _safe_decimal(value: Any) -> Decimal | None:
    """Convert messy strings/floats to Decimal, returning None on failure."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_year_month(value: Any) -> date | None:
    """Parse EIA's YYYY-MM strings into a date (day=1)."""
    if not value:
        return None
    try:
        s = str(value).strip()
        # Expect "YYYY-MM"
        parts = s.split("-")
        if len(parts) < 2:
            return None
        year = int(parts[0])
        month = int(parts[1])
        return date(year, month, 1)
    except (ValueError, IndexError):
        return None
