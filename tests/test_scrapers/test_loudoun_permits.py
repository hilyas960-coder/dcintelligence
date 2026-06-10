"""Unit tests for the Loudoun permits transformer.

No network, no DB. Tests transform logic in isolation.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from src.common.dc_keywords import is_data_center_related
from src.common.models import Permit
from src.scrapers.loudoun_permits.transformer import (
    _build_full_address,
    _parse_arcgis_date,
    _safe_decimal,
    transform_records,
)

NORM_MAP = {
    "Building (Commercial)": "commercial_building",
    "Electrical (Commercial)": "commercial_electrical",
    "Zoning (Commercial)": "commercial_zoning",
}


@pytest.fixture
def sample_loudoun_records() -> list[dict[str, object]]:
    # ArcGIS timestamps are ms since epoch. These are real-feel values.
    feb_1_2026 = int(datetime(2026, 2, 1, tzinfo=timezone.utc).timestamp() * 1000)
    mar_15_2026 = int(datetime(2026, 3, 15, tzinfo=timezone.utc).timestamp() * 1000)

    return [
        # Real-looking data center permit
        {
            "attributes": {
                "PermitNumber": "BLDC-2026-026885",
                "PermitType": "Building (Commercial)",
                "PermitWorkClass": "Alteration",
                "PermitStatus": "Submitted",
                "APPLYDATE": feb_1_2026,
                "ISSUEDATE": 0,
                "FINALIZEDATE": 0,
                "EXPIREDATE": 0,
                "DESCRIPTION": "Electrical equipment updates with related overhead cable supports within existing data center building",
                "ADDRESSLINE1": "22015",
                "STREETTYPE": "Davis Drive",
                "CITY": "ASHBURN",
                "STATE": "VA",
                "UNITORSUITE": None,
                "PREDIRECTION": None,
                "POSTDIRECTION": None,
                "ADDRESSLINE2": None,
                "ADDRESSLINE3": None,
                "VALUE": 47800,
                "SQUAREFEET": 15,
                "NAME": "Digital Realty Trust",
                "ParcelPIN": "123456789",
            }
        },
        # Commercial permit, not data center
        {
            "attributes": {
                "PermitNumber": "BLDC-2026-027722",
                "PermitType": "Building (Commercial)",
                "PermitWorkClass": "Alteration",
                "PermitStatus": "Submitted",
                "APPLYDATE": mar_15_2026,
                "ISSUEDATE": 0,
                "FINALIZEDATE": 0,
                "EXPIREDATE": 0,
                "DESCRIPTION": "Removal of existing non-structural partial wall",
                "ADDRESSLINE1": "22015",
                "STREETTYPE": "Loudoun County Pkwy",
                "CITY": "LEESBURG",
                "STATE": "VA",
                "VALUE": 25789,
                "SQUAREFEET": 15,
                "NAME": "Acme Builders",
                "ParcelPIN": "987654321",
            }
        },
        # SDC fit-out (common DC subcontractor pattern)
        {
            "attributes": {
                "PermitNumber": "ELECC-2026-026648",
                "PermitType": "Electrical (Commercial)",
                "PermitWorkClass": "New",
                "PermitStatus": "Submitted",
                "APPLYDATE": mar_15_2026,
                "ISSUEDATE": 0,
                "FINALIZEDATE": 0,
                "EXPIREDATE": 0,
                "DESCRIPTION": 'Electrical Low Voltage Security Pathway Only Construction of "SDC Fit out Scope"',
                "ADDRESSLINE1": "44000",
                "STREETTYPE": "Loudoun Tech Drive",
                "CITY": "ASHBURN",
                "STATE": "VA",
                "VALUE": 0,
                "SQUAREFEET": 0,
                "NAME": "MEP Subcontractor",
                "ParcelPIN": "111222333",
            }
        },
        # Record without PermitNumber — should be skipped
        {
            "attributes": {
                "PermitNumber": None,
                "PermitType": "Building (Commercial)",
                "DESCRIPTION": "should be filtered",
                "APPLYDATE": mar_15_2026,
            }
        },
    ]


class TestTransform:
    def test_returns_permit_instances(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        assert all(isinstance(p, Permit) for p in result)

    def test_skips_records_without_permit_number(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        permit_numbers = {p.permit_number for p in result}
        assert None not in permit_numbers
        assert len(result) == 3  # 4 input, 1 skipped

    def test_flags_data_center_in_description(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        dc_permit = next(p for p in result if p.permit_number == "BLDC-2026-026885")
        assert dc_permit.is_data_center_related is True

    def test_flags_sdc_fitout_as_data_center(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        sdc = next(p for p in result if p.permit_number == "ELECC-2026-026648")
        assert sdc.is_data_center_related is True

    def test_does_not_flag_non_data_center(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        non_dc = next(p for p in result if p.permit_number == "BLDC-2026-027722")
        assert non_dc.is_data_center_related is False

    def test_normalizes_permit_type(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        bldc = next(p for p in result if p.permit_number == "BLDC-2026-026885")
        assert bldc.permit_type_normalized == "commercial_building"
        elec = next(p for p in result if p.permit_number == "ELECC-2026-026648")
        assert elec.permit_type_normalized == "commercial_electrical"

    def test_parses_filed_date_correctly(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        bldc = next(p for p in result if p.permit_number == "BLDC-2026-026885")
        assert bldc.filed_date == date(2026, 2, 1)

    def test_zero_value_becomes_none(self, sample_loudoun_records):
        """Loudoun encodes 'no value' as 0; we normalize to None."""
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        sdc = next(p for p in result if p.permit_number == "ELECC-2026-026648")
        assert sdc.valuation is None
        assert sdc.square_feet is None

    def test_preserves_raw_data(self, sample_loudoun_records):
        result = transform_records(
            sample_loudoun_records, "submitted", NORM_MAP
        )
        bldc = next(p for p in result if p.permit_number == "BLDC-2026-026885")
        assert bldc.raw_data["layer"] == "submitted"
        assert "attributes" in bldc.raw_data

    def test_unknown_permit_type_normalizes_to_other(self):
        # Edge case — unmapped type should fall through to 'other'
        records = [
            {
                "attributes": {
                    "PermitNumber": "WEIRD-001",
                    "PermitType": "Some Brand New Type",
                    "APPLYDATE": int(
                        datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
                    ),
                }
            }
        ]
        result = transform_records(records, "submitted", NORM_MAP)
        assert result[0].permit_type_normalized == "other"

    def test_empty_input(self):
        assert transform_records([], "submitted", NORM_MAP) == []


class TestParseArcgisDate:
    def test_valid_epoch_ms(self):
        # 2024-01-15 in epoch ms
        ts = int(datetime(2024, 1, 15, tzinfo=timezone.utc).timestamp() * 1000)
        assert _parse_arcgis_date(ts) == date(2024, 1, 15)

    def test_zero_is_none(self):
        assert _parse_arcgis_date(0) is None

    def test_none(self):
        assert _parse_arcgis_date(None) is None

    def test_empty_string(self):
        assert _parse_arcgis_date("") is None

    def test_garbage(self):
        assert _parse_arcgis_date("not a number") is None


class TestSafeDecimal:
    def test_valid(self):
        assert _safe_decimal("100.50") == Decimal("100.50")

    def test_zero_is_none(self):
        assert _safe_decimal(0) is None

    def test_none(self):
        assert _safe_decimal(None) is None


class TestBuildFullAddress:
    def test_assembles_parts(self):
        attrs = {
            "ADDRESSLINE1": "21900",
            "STREETTYPE": "Davis Dr",
            "CITY": "Sterling",
            "STATE": "VA",
        }
        assert "21900" in _build_full_address(attrs)
        assert "Davis Dr" in _build_full_address(attrs)
        assert "Sterling" in _build_full_address(attrs)
        assert "VA" in _build_full_address(attrs)

    def test_empty_returns_none(self):
        assert _build_full_address({}) is None


class TestDataCenterKeywords:
    def test_obvious_match(self):
        assert is_data_center_related("This is a data center project") is True

    def test_case_insensitive(self):
        assert is_data_center_related("DATA CENTER expansion") is True

    def test_sdc_pattern(self):
        assert is_data_center_related('Construction of "SDC Fit out scope"') is True

    def test_operator_name(self):
        assert is_data_center_related("New build for Digital Realty Trust") is True

    def test_unrelated(self):
        assert is_data_center_related("Residential closet renovation") is False

    def test_multiple_fields_any_match(self):
        assert (
            is_data_center_related("residential", "commercial", "data center fit-out")
            is True
        )

    def test_none_fields_ignored(self):
        assert is_data_center_related(None, None, "data center") is True

    def test_empty(self):
        assert is_data_center_related() is False
        assert is_data_center_related(None, None) is False
