"""Loudoun County Permits scraper.

Hits the LandMARC_Permits ArcGIS REST service. Pulls BOTH layers:
  - Layer 2: Permits Submitted (lead indicator — appears the day filed)
  - Layer 1: Permits Issued (approved permits)

Pagination uses ArcGIS standard resultOffset / resultRecordCount.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from src.common.base_scraper import BaseScraper, FetchError
from src.scrapers.loudoun_permits.transformer import transform_records


class LoudounPermitsScraper(BaseScraper):
    source_name = "loudoun_permits"

    def __init__(self) -> None:
        super().__init__()
        self.config = self._load_config()

    @staticmethod
    def _load_config() -> dict[str, Any]:
        config_path = Path(__file__).parent / "config.yaml"
        return yaml.safe_load(config_path.read_text())

    # ── BaseScraper hooks ──────────────────────────────────────

    def fetch_raw(self) -> list[dict[str, Any]]:
        """Paginate through both layers, tag each record with its source layer."""
        all_records: list[dict[str, Any]] = []

        for layer in self.config["layers"]:
            layer_records = self._fetch_layer(layer["layer_id"], layer["layer_name"])
            self.log.info(
                "loudoun.layer_complete",
                layer=layer["layer_name"],
                count=len(layer_records),
            )
            all_records.extend(layer_records)

        self.log.info("loudoun.fetch_complete", total_records=len(all_records))
        return all_records

    def transform(self, raw_records: list[dict[str, Any]]) -> list[Any]:
        """Delegate to the transformer module.

        Records carry their `_layer` tag in the dict so the transformer
        knows whether each record came from submitted or issued.
        """
        # Group by layer so transformer can record provenance accurately
        all_permits = []
        norm_map = self.config["permit_type_normalization"]

        # Split records by layer
        by_layer: dict[str, list[dict[str, Any]]] = {}
        for rec in raw_records:
            layer = rec.pop("_layer", "unknown")
            by_layer.setdefault(layer, []).append(rec)

        for layer_name, recs in by_layer.items():
            all_permits.extend(
                transform_records(
                    recs,
                    layer_name=layer_name,
                    permit_type_normalization=norm_map,
                    logger=self.log,
                )
            )
        return all_permits

    def persist(self, models: list[Any], session: Any) -> int:
        """Upsert on (source, permit_number).

        Same record may appear in both layers (submitted, then issued later);
        we want a single canonical row that updates as the permit progresses.
        Batched at 500 rows to stay safely under Postgres bind-parameter limit
        (~28 columns × 500 rows = 14k params, comfortably under 65k).
        """
        from sqlalchemy.dialects.postgresql import insert

        from src.common.models import Permit

        if not models:
            return 0

        BATCH_SIZE = 500
        total = 0

        # Dedupe in memory by (source, permit_number) — keep last occurrence
        # since later layers (issued) supersede earlier (submitted)
        deduped: dict[tuple[str, str], Permit] = {}
        for m in models:
            key = (m.source, m.permit_number)
            deduped[key] = m  # last write wins
        models = list(deduped.values())

        rows = [
            {
                "source": m.source,
                "permit_number": m.permit_number,
                "permit_type_raw": m.permit_type_raw,
                "permit_work_class_raw": m.permit_work_class_raw,
                "permit_status_raw": m.permit_status_raw,
                "permit_type_normalized": m.permit_type_normalized,
                "filed_date": m.filed_date,
                "issued_date": m.issued_date,
                "finalized_date": m.finalized_date,
                "expire_date": m.expire_date,
                "description": m.description,
                "applicant_raw": m.applicant_raw,
                "address_line": m.address_line,
                "address_street": m.address_street,
                "address_unit": m.address_unit,
                "city": m.city,
                "state": m.state,
                "zip_code": m.zip_code,
                "parcel_id": m.parcel_id,
                "valuation": m.valuation,
                "square_feet": m.square_feet,
                "is_data_center_related": m.is_data_center_related,
                "raw_data": m.raw_data,
            }
            for m in models
        ]

        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i : i + BATCH_SIZE]
            stmt = insert(Permit).values(batch)
            update_cols = {
                col.name: col
                for col in stmt.excluded
                if col.name not in (
                    "id",
                    "source",
                    "permit_number",
                    "ingested_at",
                    "project_id",
                )
            }
            stmt = stmt.on_conflict_do_update(
                index_elements=["source", "permit_number"],
                set_=update_cols,
            )
            session.execute(stmt)
            total += len(batch)
            self.log.info(
                "loudoun.batch_persisted",
                batch_num=i // BATCH_SIZE + 1,
                batch_size=len(batch),
                cumulative=total,
            )

        return total

    # ── ArcGIS pagination ──────────────────────────────────────

    def _fetch_layer(self, layer_id: int, layer_name: str) -> list[dict[str, Any]]:
        """Pull all records from one ArcGIS layer, paginated."""
        url = f"{self.config['service_base_url']}/{layer_id}/query"
        page_size = self.config["page_size"]
        offset = 0
        records: list[dict[str, Any]] = []

        # ArcGIS doesn't return a real total in this version; we paginate until
        # a page returns fewer than page_size records.
        with httpx.Client(timeout=self.config["timeout"]) as client:
            while True:
                params = self._build_params(offset, page_size)
                self.log.info(
                    "loudoun.request",
                    layer=layer_name,
                    offset=offset,
                    page_size=page_size,
                    cumulative=len(records),
                )
                try:
                    response = client.get(url, params=params)
                    response.raise_for_status()
                except httpx.HTTPError as e:
                    raise FetchError(
                        f"Loudoun ArcGIS error layer {layer_id} offset {offset}: {e}"
                    ) from None

                payload = response.json()
                # ArcGIS error responses come back with status 200 but a JSON error body
                if "error" in payload:
                    raise FetchError(
                        f"Loudoun ArcGIS error layer {layer_id}: {payload['error']}"
                    )

                page = payload.get("features", [])
                if not page:
                    break

                # Tag each record with the layer it came from
                for feature in page:
                    feature["_layer"] = layer_name
                records.extend(page)

                if len(page) < page_size:
                    break

                offset += page_size

        return records

    def _build_params(self, offset: int, page_size: int) -> dict[str, str]:
        """Build query params for ArcGIS REST."""
        # Build the WHERE clause: only commercial types + within date window
        recent_days = self.config["recent_days"]
        cutoff = datetime.now(timezone.utc).date() - timedelta(days=recent_days)
        cutoff_str = cutoff.strftime("%Y-%m-%d")

        # Quote each permit type for the SQL IN clause
        types_quoted = ",".join(
            f"'{t}'" for t in self.config["allowed_permit_types"]
        )
        where = (
            f"PermitType IN ({types_quoted}) "
            f"AND APPLYDATE >= DATE '{cutoff_str}'"
        )

        return {
            "where": where,
            "outFields": ",".join(self.config["out_fields"]),
            "orderByFields": "APPLYDATE DESC",
            "resultOffset": str(offset),
            "resultRecordCount": str(page_size),
            "f": "json",
        }
