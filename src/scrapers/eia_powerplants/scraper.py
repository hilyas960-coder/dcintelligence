"""EIA Power Plants scraper.

Hits the EIA v2 API for operating-generator-capacity data, paginates through
all results, and yields raw records ready for transform.

API: https://api.eia.gov/v2/electricity/operating-generator-capacity/data/
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import yaml

from src.common.base_scraper import BaseScraper, FetchError
from src.config import settings
from src.scrapers.eia_powerplants.transformer import transform_records


class EIAPowerPlantsScraper(BaseScraper):
    source_name = "eia_powerplants"

    def __init__(self) -> None:
        super().__init__()
        self.config = self._load_config()
        if not settings.eia_api_key:
            raise FetchError(
                "EIA_API_KEY is not set in environment. "
                "Register at https://www.eia.gov/opendata/register.php"
            )

    @staticmethod
    def _load_config() -> dict[str, Any]:
        config_path = Path(__file__).parent / "config.yaml"
        return yaml.safe_load(config_path.read_text())

    def fetch_raw(self) -> list[dict[str, Any]]:
        """Paginate through the EIA API and collect all records."""
        all_records: list[dict[str, Any]] = []
        page_size = self.config["page_size"]
        offset = 0

        with httpx.Client(timeout=self.config["timeout"]) as client:
            while True:
                params = self._build_params(offset, page_size)
                self.log.info(
                    "eia.request",
                    offset=offset,
                    page_size=page_size,
                    cumulative=len(all_records),
                )
                try:
                    response = client.get(self.config["base_url"], params=params)
                    response.raise_for_status()
                except httpx.HTTPError as e:
                    raise FetchError(f"EIA API error at offset {offset}: {e}") from e

                payload = response.json()
                data = payload.get("response", {}).get("data", [])
                if not data:
                    break

                all_records.extend(data)
                self.log.debug("eia.page", returned=len(data))

                # EIA returns fewer than page_size when at the end
                if len(data) < page_size:
                    break

                offset += page_size

        self.log.info("eia.fetch_complete", total_records=len(all_records))
        return all_records

    def transform(self, raw_records: list[dict[str, Any]]) -> list[Any]:
        """Delegate to the transformer module."""
        return transform_records(raw_records, logger=self.log)

    def persist(self, models: list[Any], session: Any) -> int:
        """Override default persist to upsert on eia_plant_id.

        EIA data is annual snapshots — we want to update existing rows, not duplicate them.
        """
        from sqlalchemy.dialects.postgresql import insert

        from src.common.models import PowerPlant

        if not models:
            return 0

        # Build the insert ... on conflict do update statement
        rows = [
            {
                "eia_plant_id": m.eia_plant_id,
                "plant_name": m.plant_name,
                "utility_id": m.utility_id,
                "utility_name": m.utility_name,
                "primary_fuel": m.primary_fuel,
                "nameplate_mw": m.nameplate_mw,
                "operating_date": m.operating_date,
                "raw_data": m.raw_data,
            }
            for m in models
        ]

        stmt = insert(PowerPlant).values(rows)
        update_cols = {
            col.name: col
            for col in stmt.excluded
            if col.name not in ("id", "eia_plant_id", "ingested_at", "project_id")
        }
        stmt = stmt.on_conflict_do_update(
            index_elements=["eia_plant_id"],
            set_=update_cols,
        )
        session.execute(stmt)
        return len(rows)

    def _build_params(self, offset: int, page_size: int) -> list[tuple[str, str]]:
        """Build query params. EIA wants repeated keys for arrays (data[], facets[]).

        Returns list-of-tuples instead of dict so httpx serializes repeated keys correctly.
        """
        params: list[tuple[str, str]] = [
            ("api_key", settings.eia_api_key),
            ("frequency", "monthly"),
            ("offset", str(offset)),
            ("length", str(page_size)),
            ("sort[0][column]", "period"),
            ("sort[0][direction]", "desc"),
        ]
        for field in self.config["data_fields"]:
            params.append(("data[]", field))
        for facet_key, facet_values in self.config.get("facets", {}).items():
            if facet_values:
                for val in facet_values:
                    params.append((f"facets[{facet_key}][]", val))
        return params
