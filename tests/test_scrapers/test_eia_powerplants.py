"""Unit tests for the EIA powerplants transformer.

These hit no network and no DB. Pure transformer logic.
"""

from __future__ import annotations

from decimal import Decimal

from src.common.models import PowerPlant
from src.scrapers.eia_powerplants.transformer import (
    _parse_year_month,
    _safe_decimal,
    transform_records,
)


class TestTransformRecords:
    def test_dedupes_to_latest_period_per_generator(
        self, sample_eia_records: list[dict[str, object]]
    ) -> None:
        # Fixture has 3 records for plant 55097: GT1 in 2024-09, GT2 in 2024-09, GT1 in 2024-08.
        # Should dedupe to 2 unique generators, both at period 2024-09.
        result = transform_records(sample_eia_records)
        loudoun = next(p for p in result if p.eia_plant_id == "55097")
        assert len(loudoun.raw_data["units"]) == 2

    def test_aggregates_generators_to_plant(
        self, sample_eia_records: list[dict[str, object]]
    ) -> None:
        result = transform_records(sample_eia_records)
        loudoun = next(p for p in result if p.eia_plant_id == "55097")
        # Two generators at 150.5 MW each = 301.0 MW total
        assert loudoun.nameplate_mw == Decimal("301.0")

    def test_earliest_operating_date_wins(
        self, sample_eia_records: list[dict[str, object]]
    ) -> None:
        result = transform_records(sample_eia_records)
        loudoun = next(p for p in result if p.eia_plant_id == "55097")
        # GT1 came online 2018-06, GT2 in 2020-04. Earliest wins.
        assert loudoun.operating_date is not None
        assert loudoun.operating_date.year == 2018
        assert loudoun.operating_date.month == 6

    def test_returns_powerplant_instances(
        self, sample_eia_records: list[dict[str, object]]
    ) -> None:
        result = transform_records(sample_eia_records)
        assert all(isinstance(p, PowerPlant) for p in result)

    def test_handles_two_distinct_plants(
        self, sample_eia_records: list[dict[str, object]]
    ) -> None:
        result = transform_records(sample_eia_records)
        plant_ids = {p.eia_plant_id for p in result}
        assert plant_ids == {"55097", "60001"}

    def test_empty_input_returns_empty(self) -> None:
        assert transform_records([]) == []

    def test_skips_records_without_plant_id(self) -> None:
        bad_records = [
            {"plantid": "", "generatorid": "G1"},
            {"plantid": None, "generatorid": "G1"},
        ]
        assert transform_records(bad_records) == []


class TestSafeDecimal:
    def test_string_number(self) -> None:
        assert _safe_decimal("150.5") == Decimal("150.5")

    def test_int(self) -> None:
        assert _safe_decimal(42) == Decimal("42")

    def test_none(self) -> None:
        assert _safe_decimal(None) is None

    def test_empty_string(self) -> None:
        assert _safe_decimal("") is None

    def test_garbage(self) -> None:
        assert _safe_decimal("not a number") is None


class TestParseYearMonth:
    def test_valid(self) -> None:
        d = _parse_year_month("2024-09")
        assert d is not None
        assert d.year == 2024
        assert d.month == 9
        assert d.day == 1

    def test_none(self) -> None:
        assert _parse_year_month(None) is None

    def test_empty(self) -> None:
        assert _parse_year_month("") is None

    def test_malformed(self) -> None:
        assert _parse_year_month("2024") is None
        assert _parse_year_month("garbage") is None
