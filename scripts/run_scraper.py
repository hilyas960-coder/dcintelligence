"""CLI to run scrapers.

Usage:
    poetry run python scripts/run_scraper.py eia_powerplants
    poetry run python scripts/run_scraper.py loudoun_permits
    poetry run python scripts/run_scraper.py loudoun_permits --dry-run
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import click

from src.common.logging import configure_logging, get_logger

if TYPE_CHECKING:
    from src.common.base_scraper import BaseScraper


def _get_scrapers() -> dict[str, type[BaseScraper]]:
    """Lazy import scrapers so missing deps in one don't break others."""
    from src.scrapers.eia_powerplants.scraper import EIAPowerPlantsScraper
    from src.scrapers.loudoun_permits.scraper import LoudounPermitsScraper

    return {
        "eia_powerplants": EIAPowerPlantsScraper,
        "loudoun_permits": LoudounPermitsScraper,
    }


def _run_resolution(log) -> None:
    """Refresh canonical entities from freshly-ingested rows. Idempotent."""
    from src.common.db import SessionLocal
    from src.resolution.entity_resolver import resolve

    session = SessionLocal()
    try:
        stats = resolve(session, logger=log)
        session.commit()
        log.info("run_scraper.resolved", **stats)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        # Resolution is a follow-on step: a failure here must not mask a
        # successful scrape. Surface it loudly but don't fail the whole run.
        log.error("run_scraper.resolve_failed", error=str(exc))
    finally:
        session.close()


@click.command()
@click.argument("scraper_name")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Fetch and transform but do not persist to DB.",
)
@click.option(
    "--resolve/--no-resolve",
    default=True,
    show_default=True,
    help="Run entity resolution after a successful scrape to refresh canonical projects.",
)
def main(scraper_name: str, dry_run: bool, resolve: bool) -> None:
    """Run a scraper by name."""
    configure_logging()
    log = get_logger("run_scraper")

    scrapers = _get_scrapers()
    if scraper_name not in scrapers:
        log.error(
            "run_scraper.unknown",
            requested=scraper_name,
            available=list(scrapers.keys()),
        )
        sys.exit(1)

    log.info("run_scraper.start", scraper=scraper_name, dry_run=dry_run, resolve=resolve)
    scraper = scrapers[scraper_name]()
    try:
        result = scraper.run(dry_run=dry_run)
        log.info("run_scraper.done", **result)
    except Exception as exc:
        log.exception("run_scraper.failed", error=str(exc))
        sys.exit(1)

    if dry_run:
        log.info("run_scraper.resolve_skipped", reason="dry-run")
    elif not resolve:
        log.info("run_scraper.resolve_skipped", reason="--no-resolve")
    else:
        _run_resolution(log)


if __name__ == "__main__":
    main()
