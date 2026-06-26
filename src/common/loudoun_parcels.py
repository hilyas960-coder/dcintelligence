"""Loudoun County parcel geocoding + owner lookup.

The permit feed carries a parcel id (`ParcelPIN`) but no coordinates. The
county's lat/long parcel layer resolves a PIN to a polygon (and the owner of
record), so we derive a centroid for mapping and read `PA_SUBD_NAME` as the
operator signal.

Service (already in WGS84):
    COL_LatLong/Parcels_LatLong/MapServer/0   field PA_MCPI == ParcelPIN

Results are cached to disk so repeated exports/builds don't re-hit the service.
Misses are negatively cached so we don't retry them every run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import structlog

PARCEL_QUERY_URL = (
    "https://logis.loudoun.gov/gis/rest/services/"
    "COL_LatLong/Parcels_LatLong/MapServer/0/query"
)
_BATCH = 100  # PINs per request via a PA_MCPI IN (...) clause


def _centroid(geometry: dict[str, Any]) -> tuple[float, float] | None:
    """Average of all ring vertices — a stable interior-ish label point.

    Good enough for a map marker; we are not doing area math."""
    rings = geometry.get("rings") or []
    pts = [p for ring in rings for p in ring if len(p) >= 2]
    if not pts:
        return None
    lng = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    return (round(lat, 6), round(lng, 6))


def lookup_parcels(
    pins: list[str],
    cache_path: str | Path,
    logger: structlog.stdlib.BoundLogger | None = None,
) -> dict[str, dict[str, Any]]:
    """Resolve parcel PINs to ``{pin: {"lat", "lng", "owner"}}``.

    Reads/writes a JSON cache at ``cache_path``. Only uncached PINs are fetched.
    Network failures degrade gracefully — affected PINs are simply left out of
    the cache and can be retried on a later run.
    """
    log = logger or structlog.get_logger(__name__)
    cache_path = Path(cache_path)

    cache: dict[str, dict[str, Any]] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except (json.JSONDecodeError, OSError):
            cache = {}

    # de-dupe, keep only PINs we don't already have
    todo = [p for p in dict.fromkeys(pins) if p and p not in cache]
    if not todo:
        return cache

    log.info("loudoun_parcels.geocode_start", to_fetch=len(todo), cached=len(cache))
    fetched = 0
    with httpx.Client(timeout=60) as client:
        for i in range(0, len(todo), _BATCH):
            batch = todo[i : i + _BATCH]
            where = "PA_MCPI IN (" + ",".join(f"'{p}'" for p in batch) + ")"
            params = {
                "where": where,
                "returnGeometry": "true",
                "outFields": "PA_MCPI,PA_SUBD_NAME",
                "outSR": "4326",
                "f": "json",
            }
            try:
                resp = client.get(PARCEL_QUERY_URL, params=params)
                resp.raise_for_status()
                data = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("loudoun_parcels.batch_failed", start=i, error=str(exc))
                continue

            seen: set[str] = set()
            for feat in data.get("features", []):
                attrs = feat.get("attributes", {})
                pin = str(attrs.get("PA_MCPI") or "")
                if not pin:
                    continue
                centroid = _centroid(feat.get("geometry") or {})
                cache[pin] = {
                    "lat": centroid[0] if centroid else None,
                    "lng": centroid[1] if centroid else None,
                    "owner": attrs.get("PA_SUBD_NAME"),
                }
                seen.add(pin)
                fetched += 1
            # negative-cache PINs the service didn't return
            for pin in batch:
                cache.setdefault(pin, {"lat": None, "lng": None, "owner": None})

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=0))
    except OSError as exc:
        log.warning("loudoun_parcels.cache_write_failed", error=str(exc))

    located = sum(1 for v in cache.values() if v.get("lat") is not None)
    log.info("loudoun_parcels.geocode_done", fetched=fetched, located_total=located)
    return cache
