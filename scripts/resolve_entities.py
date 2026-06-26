"""Run the entity-resolution pass.

Populates canonical companies / locations / projects from ingested permits and
links permits to their project. Idempotent — safe to run after every scrape.

Usage:
    poetry run python scripts/resolve_entities.py --dry-run   # report, no writes
    poetry run python scripts/resolve_entities.py             # commit
    poetry run python scripts/resolve_entities.py --no-geocode
"""

from __future__ import annotations

import click

from src.common.db import SessionLocal
from src.common.logging import configure_logging, get_logger
from src.resolution.entity_resolver import resolve

log = get_logger(__name__)


@click.command()
@click.option("--dry-run", is_flag=True, help="Resolve but roll back — no DB writes.")
@click.option("--geocode/--no-geocode", default=True, show_default=True,
              help="Resolve parcel centroids + owner via the county parcel layer (cached).")
def main(dry_run: bool, geocode: bool) -> None:
    configure_logging()
    log.info("entity_resolution.start", dry_run=dry_run, geocode=geocode)

    session = SessionLocal()
    try:
        stats = resolve(session, geocode=geocode, logger=log)
        if dry_run:
            session.rollback()
            log.info("entity_resolution.rolled_back", reason="dry-run")
        else:
            session.commit()
            log.info("entity_resolution.committed", **stats)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        log.error("entity_resolution.failed", error=str(exc))
        raise SystemExit(1) from exc
    finally:
        session.close()


if __name__ == "__main__":
    main()
