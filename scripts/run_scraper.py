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


@click.command()
@click.argument("scraper_name")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Fetch and transform but do not persist to DB.",
)
def main(scraper_name: str, dry_run: bool) -> None:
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

    log.info("run_scraper.start", scraper=scraper_name, dry_run=dry_run)
    scraper = scrapers[scraper_name]()
    try:
        result = scraper.run(dry_run=dry_run)
        log.info("run_scraper.done", **result)
    except Exception as exc:
        log.exception("run_scraper.failed", error=str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
