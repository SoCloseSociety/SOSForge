"""Give NWS alerts the position they publish somewhere else.

Measured on the live feed: **183 of 205 active alerts (89%) carry no geometry
at all**. They are issued for UGC zones -- counties, marine areas, fire zones --
and the alert names those zones instead of drawing them. Every one of those
zones has a real polygon, at a stable URL, and there were 511 distinct ones in
that whole snapshot.

Without this, nine US alerts out of ten cannot be put on the map, cannot be
ranked by distance, and cannot answer the only question that matters to the
person reading: is that near me. The local agent had to fall back to comparing
COUNTRIES, which for a country the size of the United States meant a marine
warning in South Carolina waking someone in Los Angeles -- measured, 79 times
in a day.

Zone boundaries do not change. So this is a cache that fills once and is right
forever, not a lookup on the hot path.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from app.sources import geometry

if TYPE_CHECKING:  # pragma: no cover -- typing only, no import cycle at runtime
    from app.sources.base import SourceHealth

log = logging.getLogger(__name__)

# How many unknown zones to resolve per polling cycle. NWS re-publishes its
# active alerts every cycle, so an alert that misses out this time gets its
# coordinates on the next one -- a few minutes to fill in from cold, instead of
# five hundred requests in one burst against an agency that asks for restraint.
ZONES_PER_CYCLE = 25

# Bumped when a stored centre can no longer be trusted. 2: centres computed
# through `geometry.center` (antimeridian), lane Q 2026-10-27.
CACHE_VERSION = 2

# The zone does not exist, and never will again. That is a real, permanent
# answer and the only one worth writing to disk as "unplaceable".
PERMANENT_STATUS = frozenset({404, 410})

# How many CONSECUTIVE transient failures (a timeout, a reset, a 503) before
# a zone is given up on for this process. A dropped packet used to be filed
# as "this zone has no position", on disk, forever: `has()` then answered
# True and the zone was never asked for again, so one bad second cost the
# position of every alert naming that zone until someone deleted the file.
MAX_TRANSIENT_FAILURES = 5


class ZoneResolver:
    def __init__(self, cache_path: Path | None = None):
        self._centroids: dict[str, tuple[float, float] | None] = {}
        # The extent of each zone, for "does this alert cover me". Zones cached
        # before extents were kept are `_legacy`: re-read, ZONES_PER_CYCLE at a
        # time, exactly like an unknown zone (511 zones: a few minutes).
        self._extents: dict[str, geometry.BBox | None] = {}
        self._legacy: set[str] = set()
        # Consecutive transient failures per zone url. In memory only: a
        # restart is a fresh chance, which is what a transient failure
        # deserves and exactly what persisting it would take away.
        self._failures: dict[str, int] = {}
        self._cache_path = cache_path
        self._load()

    def _load(self) -> None:
        if not self._cache_path or not self._cache_path.exists():
            return
        try:
            stored = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if not isinstance(stored, dict) or stored.get("version") != CACHE_VERSION:
                # Written before the antimeridian fix: its centres may be on
                # the wrong side of the planet. Re-read every zone instead.
                log.warning("nws zone cache predates version %d, discarded", CACHE_VERSION)
                return
            data = stored.get("zones") or {}
            for key, value in data.items():
                self._centroids[key] = (float(value[0]), float(value[1])) if value else None
                if value and len(value) == 6:
                    west, south, east, north = (float(v) for v in value[2:])
                    self._extents[key] = (west, south, east, north)
                elif value:
                    self._legacy.add(key)
            log.info("nws zones: %d positions restored from cache", len(self._centroids))
        except (OSError, ValueError) as exc:
            log.warning("nws zone cache unreadable (%s), starting empty", exc)

    def _save(self) -> None:
        if not self._cache_path:
            return
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            for key, value in self._centroids.items():
                extent = self._extents.get(key)
                data[key] = (list(value) + (list(extent) if extent else [])) if value else None
            self._cache_path.write_text(
                json.dumps({"version": CACHE_VERSION, "zones": data}), encoding="utf-8"
            )
        except OSError as exc:  # a cache is an optimisation, never a dependency
            log.warning("could not write the nws zone cache: %s", exc)

    def known(self, zone_url: str) -> tuple[float, float] | None:
        return self._centroids.get(zone_url)

    def extent(self, zone_url: str) -> geometry.BBox | None:
        return self._extents.get(zone_url)

    def has(self, zone_url: str) -> bool:
        return zone_url in self._centroids and zone_url not in self._legacy

    def _give_up(self, url: str) -> None:
        """Remember this zone as unplaceable. A legacy entry keeps the centroid
        it already had: a zone that has been withdrawn still happened, and the
        position we hold for it is the best answer there is."""
        self._centroids[url] = self._centroids.get(url)
        self._extents[url] = None
        self._legacy.discard(url)
        self._failures.pop(url, None)

    async def resolve(
        self,
        client: httpx.AsyncClient,
        zone_urls: list[str],
        health: SourceHealth | None = None,
    ) -> int:
        """Fetches up to ZONES_PER_CYCLE unknown zones. Returns how many it learned.

        A 404 is the zone saying it does not exist: that is cached. Anything
        else -- a timeout, a reset, a 503 -- is the network having a bad
        second, and caching it as "no position" would be a claim about the
        zone we have no business making. It is retried, and only abandoned
        after MAX_TRANSIENT_FAILURES consecutive attempts, loudly.
        """
        unknown = [z for z in dict.fromkeys(zone_urls) if not self.has(z)][:ZONES_PER_CYCLE]
        learned = 0
        dirty = False
        last_error: Exception | None = None
        for url in unknown:
            try:
                response = await client.get(url)
                response.raise_for_status()
                zone_geometry = response.json().get("geometry")
                centroid = _centroid_of(zone_geometry)
                extent = geometry.extent(_outer_points(zone_geometry)) if centroid else None
            except Exception as exc:
                last_error = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in PERMANENT_STATUS:
                    log.info("nws zone %s is gone (%s), remembered as unplaceable", url, status)
                    self._give_up(url)
                    dirty = True
                    continue
                failures = self._failures.get(url, 0) + 1
                self._failures[url] = failures
                if failures >= MAX_TRANSIENT_FAILURES:
                    log.warning(
                        "nws zone %s failed %d times in a row (%s), given up on for now",
                        url,
                        failures,
                        exc,
                    )
                    self._give_up(url)
                    dirty = True
                else:
                    log.warning("nws zone %s did not resolve (%s), will retry", url, exc)
                continue
            self._centroids[url] = centroid
            self._extents[url] = extent
            self._legacy.discard(url)
            self._failures.pop(url, None)
            learned += 1
            dirty = True
        if health is not None:
            # A zone resolver that has stopped answering costs nine US alerts
            # in ten their position, and that belongs in the footer, not in a
            # debug line nobody reads.
            if learned or not last_error:
                health.feed_ok("zones")
            else:
                health.feed_failed("zones", last_error)
        if dirty:
            self._save()
        return learned


def _outer_points(zone_geometry: dict | None) -> list[tuple[float, float]]:
    """(lat, lon) of the outer ring(s) of a zone Polygon / MultiPolygon."""
    if not zone_geometry:
        return []
    coordinates = zone_geometry.get("coordinates") or []
    kind = zone_geometry.get("type")
    if kind == "Polygon":
        rings = coordinates[:1]
    elif kind == "MultiPolygon":
        rings = [polygon[0] for polygon in coordinates if polygon]
    else:
        return []
    return [(point[1], point[0]) for ring in rings for point in ring if len(point) >= 2]


def _centroid_of(geometry: dict | None) -> tuple[float, float] | None:
    """Centre of the outer ring(s). A zone is a county or a stretch of coast:
    its centre is a fair answer to "where is this", and the alternative --
    keeping no position at all -- is what we are fixing.

    Through `geometry.center`, which knows the antimeridian: averaged
    naively, "Saint Matthew Island Waters" (PKZ767, Bering Sea, 177.4 E to
    169 W) came out at 59.99 N 26.48 W -- south-east of Greenland -- and
    that is where production drew it (lane Q, 2026-10-27).
    """
    from app.sources import geometry as geo

    return geo.center(_outer_points(geometry))
