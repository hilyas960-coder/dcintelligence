"""Abstract base class for all scrapers.

Every scraper inherits BaseScraper and implements three methods:
  - fetch_raw(): hit the source, return raw records (list of dicts)
  - transform(raw): convert raw records to ORM model instances
  - persist(models, session): write to DB (default impl handles bulk upsert)

In return, the base class provides:
  - source_runs logging (start, complete, fail)
  - retries with exponential backoff (tenacity)
  - raw artifact persistence to disk (data/raw/<source>/<timestamp>.json)
  - transactional DB writes
  - structured logging with context
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy.orm import Session
from tenacity import (
    RetryError,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.common.db import get_session
from src.common.logging import get_logger
from src.common.models import SourceRun
from src.config import settings


class ScraperError(Exception):
    """Base exception for scraper failures."""


class FetchError(ScraperError):
    """Raised when the source returns an unrecoverable error."""


class TransformError(ScraperError):
    """Raised when raw data can't be mapped to the canonical schema."""


class BaseScraper(ABC):
    """Abstract base class for all data source scrapers.

    Subclasses must define `source_name` and implement fetch_raw + transform.
    """

    source_name: str  # e.g. "eia_powerplants", "loudoun_permits"

    def __init__(self) -> None:
        if not getattr(self, "source_name", None):
            raise ValueError(
                f"{self.__class__.__name__} must define class attribute 'source_name'"
            )
        self.log: structlog.stdlib.BoundLogger = get_logger(self.source_name)
        self._run_id: int | None = None
        self._raw_artifact_path: Path | None = None

    # ── Subclasses implement these ──────────────────────────

    @abstractmethod
    def fetch_raw(self) -> list[dict[str, Any]]:
        """Pull raw records from the source. Return a list of dicts."""

    @abstractmethod
    def transform(self, raw_records: list[dict[str, Any]]) -> list[Any]:
        """Convert raw records to ORM model instances ready for persist()."""

    # ── Default behavior subclasses can override ────────────

    def persist(self, models: list[Any], session: Session) -> int:
        """Write ORM instances to the DB. Default: simple add_all.

        Subclasses can override for upsert / bulk_insert_mappings for speed.
        Returns count of records persisted.
        """
        session.add_all(models)
        session.flush()
        return len(models)

    # ── Orchestration (don't override) ──────────────────────

    def run(self, dry_run: bool = False) -> dict[str, Any]:
        """Execute the full pipeline: fetch → save raw → transform → persist.

        Returns a summary dict with run_id, records_ingested, status, duration.
        """
        started_at = datetime.now(UTC)
        self.log = self.log.bind(started_at=started_at.isoformat(), dry_run=dry_run)
        self.log.info("scraper.start")

        # 1. Open source_runs row immediately so failures are tracked
        if not dry_run:
            self._begin_run()
            self.log = self.log.bind(run_id=self._run_id)

        try:
            # 2. Fetch (with retries)
            raw_records = self._fetch_with_retries()
            self.log.info("scraper.fetched", count=len(raw_records))

            # 3. Persist raw artifact to disk before any parsing
            #    Critical: if transform fails, we still have the raw data
            self._save_raw_artifact(raw_records, started_at)

            # 4. Transform
            models = self.transform(raw_records)
            self.log.info("scraper.transformed", count=len(models))

            if dry_run:
                self.log.info("scraper.dry_run_complete", would_persist=len(models))
                return {
                    "status": "dry_run",
                    "fetched": len(raw_records),
                    "would_persist": len(models),
                    "raw_artifact": str(self._raw_artifact_path),
                }

            # 5. Persist (transactional)
            with get_session() as session:
                count = self.persist(models, session)

            self._complete_run(count)
            duration_s = (datetime.now(UTC) - started_at).total_seconds()
            self.log.info("scraper.complete", records=count, duration_s=duration_s)

            return {
                "status": "success",
                "run_id": self._run_id,
                "fetched": len(raw_records),
                "persisted": count,
                "duration_s": duration_s,
                "raw_artifact": str(self._raw_artifact_path),
            }

        except Exception as exc:
            self.log.exception("scraper.failed", error=str(exc))
            if not dry_run:
                self._fail_run(str(exc))
            raise

    # ── Internal helpers ────────────────────────────────────

    @retry(
        retry=retry_if_exception_type(FetchError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=4, max=30),
        reraise=True,
    )
    def _fetch_with_retries(self) -> list[dict[str, Any]]:
        try:
            return self.fetch_raw()
        except FetchError:
            self.log.warning("scraper.fetch_retry")
            raise

    def _save_raw_artifact(
        self, raw_records: list[dict[str, Any]], started_at: datetime
    ) -> None:
        """Save raw JSON to disk for debugging and reprocessing."""
        source_dir = settings.raw_data_dir / self.source_name
        source_dir.mkdir(parents=True, exist_ok=True)

        # Auto-cleanup: delete artifacts older than retention window before saving new ones
        self._cleanup_old_artifacts(source_dir)

        filename = started_at.strftime("%Y%m%dT%H%M%SZ") + ".json"
        self._raw_artifact_path = source_dir / filename
        self._raw_artifact_path.write_text(
            json.dumps(raw_records, default=str, indent=2)
        )
        self.log.info(
            "scraper.raw_saved",
            path=str(self._raw_artifact_path),
            size_bytes=self._raw_artifact_path.stat().st_size,
        )

    def _cleanup_old_artifacts(self, source_dir: Path, retention_days: int = 7) -> None:
        """Delete raw artifacts older than retention_days. Keeps disk usage bounded."""
        from datetime import timedelta

        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        deleted = 0
        freed_bytes = 0
        for f in source_dir.glob("*.json"):
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=UTC)
            if mtime < cutoff:
                freed_bytes += f.stat().st_size
                f.unlink()
                deleted += 1
        if deleted > 0:
            self.log.info(
                "scraper.cleanup_old_artifacts",
                deleted=deleted,
                freed_mb=round(freed_bytes / 1_048_576, 1),
            )

    def _begin_run(self) -> None:
        with get_session() as session:
            run = SourceRun(source_name=self.source_name, status="running")
            session.add(run)
            session.flush()
            self._run_id = run.id

    def _complete_run(self, records_ingested: int) -> None:
        with get_session() as session:
            run = session.get(SourceRun, self._run_id)
            if run is None:
                self.log.warning("scraper.run_row_missing", run_id=self._run_id)
                return
            run.status = "success"
            run.records_ingested = records_ingested
            run.completed_at = datetime.now(UTC)

    def _fail_run(self, error_message: str) -> None:
        if self._run_id is None:
            return
        with get_session() as session:
            run = session.get(SourceRun, self._run_id)
            if run is None:
                return
            run.status = "failed"
            run.error_message = error_message[:5000]  # truncate just in case
            run.completed_at = datetime.now(UTC)
