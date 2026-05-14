"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import pytest


@pytest.fixture
def sample_eia_records() -> list[dict[str, object]]:
    """A handful of realistic EIA records for transformer tests."""
    return [
        {
            "period": "2024-09",
            "plantid": "55097",
            "plantName": "Loudoun County DC1",
            "generatorid": "GT1",
            "entityid": "12345",
            "entityName": "Dominion Energy Virginia",
            "energy_source_code": "NG",
            "nameplate-capacity-mw": "150.5",
            "operating-year-month": "2018-06",
            "status": "OP",
            "county": "Loudoun",
            "latitude": "39.0438",
            "longitude": "-77.4874",
        },
        {
            "period": "2024-09",
            "plantid": "55097",
            "plantName": "Loudoun County DC1",
            "generatorid": "GT2",
            "entityid": "12345",
            "entityName": "Dominion Energy Virginia",
            "energy_source_code": "NG",
            "nameplate-capacity-mw": "150.5",
            "operating-year-month": "2020-04",
            "status": "OP",
            "county": "Loudoun",
            "latitude": "39.0438",
            "longitude": "-77.4874",
        },
        {
            "period": "2024-08",
            "plantid": "55097",
            "plantName": "Loudoun County DC1",
            "generatorid": "GT1",
            "entityid": "12345",
            "entityName": "Dominion Energy Virginia",
            "energy_source_code": "NG",
            "nameplate-capacity-mw": "150.5",
            "operating-year-month": "2018-06",
            "status": "OP",
            "county": "Loudoun",
            "latitude": "39.0438",
            "longitude": "-77.4874",
        },
        {
            "period": "2024-09",
            "plantid": "60001",
            "plantName": "Phoenix Solar Farm",
            "generatorid": "INV1",
            "entityid": "67890",
            "entityName": "Arizona Public Service",
            "energy_source_code": "SUN",
            "nameplate-capacity-mw": "75.0",
            "operating-year-month": "2022-11",
            "status": "OP",
            "county": "Maricopa",
            "latitude": "33.4484",
            "longitude": "-112.0740",
        },
    ]
