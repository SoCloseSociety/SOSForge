"""Give the WMO alerts the position they publish in their CAP document.

Measured on the live feed: **287 of 900 events had no position, 256 of them
from `wmo`**. The aggregated JSON (`wmo_all.json`, 2224 items on 2026-08-26)
carries no geometry at all -- not a polygon, not a coordinate, nothing. Its
only positional lead is the CAP document it links, and that link comes under
two different names: `url` for 1247 items and `capURL` for the other 977.

Fetching 771 of those documents says what is actually reachable. Of the 444
alerts ranked Severe or Extreme, **194 publish an `<area><polygon>`**
(Kazakhstan, Russia, Algeria, Saudi Arabia, Argentina, Spain, Germany, Canada,
New Zealand, part of the NWS relay), 191 publish only a `<geocode>` and 45
publish nothing. So roughly one severe alert in two can be placed exactly, and
the rest cannot be placed at all without a gazetteer we do not own -- see
`alerts_world.py` for why guessing one is refused.

A CAP document is immutable: its URL carries the minute it was issued and a
hash of its content. So this is a cache that fills once and is right forever,
exactly like `nws_zones.py`, and for the same reason -- an alert that misses
its turn this cycle is placed on the next, instead of a thousand requests
fired at an agency in one burst.
"""

from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from app.sources import geometry
from app.sources.cap_text import CapText, parse_cap_text

if TYPE_CHECKING:  # pragma: no cover -- typing only, no import cycle at runtime
    from app.sources.base import SourceHealth

log = logging.getLogger(__name__)

WMO_CAP_BASE = "https://severeweather.wmo.int/v2/cap-alerts/"

# How many unknown CAP documents to fetch per polling cycle. The WMO aggregate
# republishes its whole list every cycle, so nothing is lost by waiting: from
# cold, a 2200-alert list fills in over a few cycles instead of in one burst.
CAP_DOCUMENTS_PER_CYCLE = 40

# Unlike an NWS zone, a CAP document is not a fixed set: there is a new one for
# every alert ever issued, roughly 2000 a day. So this cache is bounded and
# evicts the oldest entries, otherwise a process running for a month holds a
# dictionary of every alert the planet published. Eviction is free here: an
# alert that has left the aggregate is never asked for again.
CAP_CACHE_MAX = 20_000

# The texts get a far smaller ceiling. A position is a pair of floats; an
# instruction block is about a kilobyte, and only the alerts currently in the
# feed can still need theirs. Two thousand covers today's whole Severe-and-
# above set several times over.
CAP_TEXT_CACHE_MAX = 2_000
# Bumped when a stored centre can no longer be trusted. 2: centres through
# `geometry.center` (antimeridian), lane Q 2026-10-27.
CAP_CACHE_VERSION = 2

# The document is not there, and a CAP document is immutable: a 404 will
# still be a 404 tomorrow. That is a permanent answer and worth caching.
PERMANENT_STATUS = frozenset({404, 410})

# Consecutive transient failures (timeout, reset, 503) before a document is
# abandoned for this process. Caching the first one as "unplaceable" also
# threw away the instruction and the description that live in the same bytes,
# on disk, with no way back -- for an alert whose only crime was to be asked
# for while the network hiccupped.
MAX_TRANSIENT_FAILURES = 5


def _tag(element: ET.Element) -> str:
    """Local name. Every one of the 771 documents read declares
    `urn:oasis:names:tc:emergency:cap:1.2`, but the version is part of the
    namespace, so pinning it would break the day a producer moves to 1.1."""
    return element.tag.rsplit("}", 1)[-1]


def polygon_points(text: str | None) -> list[tuple[float, float]] | None:
    """CAP `<polygon>`: whitespace-separated `lat,lon` pairs, **latitude
    first** -- the opposite order from GeoJSON, which is the convention used
    everywhere else in this backend.

    One unreadable or out-of-range pair rejects the whole ring rather than
    being skipped: a polygon read half-right is a point in the wrong place,
    and lesson 15 says that is worse than no point at all.
    """
    if not text:
        return None
    points: list[tuple[float, float]] = []
    for pair in text.split():
        parts = pair.split(",")
        if len(parts) < 2:
            return None
        try:
            lat, lon = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        points.append((lat, lon))
    return points or None


def parse_polygon(text: str | None) -> tuple[float, float] | None:
    """The centre of one CAP ring (see `polygon_points`)."""
    points = polygon_points(text)
    return geometry.center(points) if points else None


def parse_cap_position(document: str | bytes) -> tuple[float, float] | None:
    """One point for one CAP alert, or nothing. See `parse_cap_area`."""
    return parse_cap_area(document)[0]


def parse_cap_area(
    document: str | bytes,
) -> tuple[tuple[float, float] | None, geometry.BBox | None]:
    """One point for one CAP alert, or nothing.

    Only `area/polygon` is read, and that restriction is not incidental: DWD
    publishes the area to SUBTRACT from the warning as a `geocode` named
    `EXCLUDE_POLYGON`, whose value is a coordinate list character for
    character identical to a polygon. Anything that scans the document for
    numbers averages that hole into the answer.

    Several areas are averaged together. A warning covering three valleys is
    one event here, and its centre is a fair answer to "where is this"; the
    alternative on offer is no answer at all.
    """
    try:
        root = ET.fromstring(document)
    except ET.ParseError:
        return None, None

    centres: list[tuple[float, float]] = []
    vertices: list[tuple[float, float]] = []
    for element in root.iter():
        if _tag(element) != "area":
            continue
        for child in element:
            if _tag(child) != "polygon":
                continue
            ring = polygon_points(child.text)
            middle = geometry.center(ring) if ring else None
            if ring and middle:
                centres.append(middle)
                vertices += ring
    if not centres:
        return None, None
    # The point is the centre of the rings' centres, the extent covers every
    # vertex of every ring -- the EXCLUDE_POLYGON never enters either, since
    # only `area/polygon` is read. Both through `geometry`, which knows the
    # antimeridian (Alaska, Fiji, Tonga, the Kermadecs).
    return geometry.center(centres), geometry.extent(vertices)


class CapAreaCache:
    """CAP document path -> position, filled a few per cycle, kept on disk
    when the caller gives a path (in memory only otherwise).

    `None` is a real answer and is remembered as such: of the 443 Severe or
    Extreme alerts published today, 144 are Chinese county warnings and 34
    Indian bulletins that carry an administrative code, or nothing, and never
    a shape. Without that memory they would be re-fetched every five minutes
    forever, for an answer that cannot change.
    """

    def __init__(
        self,
        cache_path: Path | None = None,
        base: str = WMO_CAP_BASE,
        per_cycle: int = CAP_DOCUMENTS_PER_CYCLE,
        max_entries: int = CAP_CACHE_MAX,
        max_texts: int = CAP_TEXT_CACHE_MAX,
    ):
        self._positions: dict[str, tuple[float, float] | None] = {}
        # The extent of the same areas. Documents cached before extents were
        # kept have a position and no extent: `_legacy` marks them so they
        # are read again, within the same per-cycle budget as any unknown one.
        self._extents: dict[str, geometry.BBox | None] = {}
        self._legacy: set[str] = set()
        # The actionable text from the SAME bytes: what to do, and how the
        # agency describes it. Costs zero extra requests -- we already have the
        # document open for its polygon. Kept apart from the positions and NOT
        # persisted: a position is a few numbers and worth carrying across a
        # restart, a text block is about a kilobyte and there is one per alert
        # ever issued, so writing them to disk would grow without bound.
        self._texts: dict[str, CapText] = {}
        # Consecutive transient failures per document path, in memory only.
        self._failures: dict[str, int] = {}
        self.max_texts = max_texts
        self._cache_path = cache_path
        self.base = base
        self.per_cycle = per_cycle
        self.max_entries = max_entries
        self._load()

    def _load(self) -> None:
        if not self._cache_path or not self._cache_path.exists():
            return
        try:
            stored = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if not isinstance(stored, dict) or stored.get("version") != CAP_CACHE_VERSION:
                # Written before the antimeridian fix: a stored centre may be
                # on the wrong side of the planet. Read the documents again.
                log.warning("wmo cap cache predates version %d, discarded", CAP_CACHE_VERSION)
                return
            data = stored.get("documents") or {}
            for key, value in data.items():
                self._positions[key] = (float(value[0]), float(value[1])) if value else None
                if value and len(value) == 6:
                    west, south, east, north = (float(v) for v in value[2:])
                    self._extents[key] = (west, south, east, north)
                elif value:
                    self._legacy.add(key)
            log.info("wmo cap: %d documents restored from cache", len(self._positions))
        except (OSError, TypeError, ValueError) as exc:
            log.warning("wmo cap cache unreadable (%s), starting empty", exc)

    def _save(self) -> None:
        if not self._cache_path:
            return
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            for key, value in self._positions.items():
                extent = self._extents.get(key)
                data[key] = (list(value) + (list(extent) if extent else [])) if value else None
            self._cache_path.write_text(
                json.dumps({"version": CAP_CACHE_VERSION, "documents": data}), encoding="utf-8"
            )
        except OSError as exc:  # a cache is an optimisation, never a dependency
            log.warning("could not write the wmo cap cache: %s", exc)

    def known(self, path: str) -> tuple[float, float] | None:
        return self._positions.get(path)

    def extent(self, path: str) -> geometry.BBox | None:
        return self._extents.get(path)

    def text(self, path: str) -> CapText | None:
        """What that document told people to do, if we have read it."""
        return self._texts.get(path)

    def has(self, path: str) -> bool:
        return path in self._positions and path not in self._legacy

    def _give_up(self, path: str) -> None:
        """Remember this document as unplaceable. A legacy entry keeps the
        position it already had."""
        self._positions[path] = self._positions.get(path)
        self._extents[path] = None
        self._legacy.discard(path)
        self._failures.pop(path, None)

    async def resolve(
        self,
        client: httpx.AsyncClient,
        paths: list[str],
        health: SourceHealth | None = None,
    ) -> int:
        """Fetches up to `per_cycle` unknown documents. Returns how many it read.

        A 404 is the aggregate pointing at a document that is not there, and
        a CAP document is immutable: that answer is permanent and is cached.
        A timeout or a 503 is not an answer at all -- cached as one, it cost
        the alert its position AND the instruction and description that come
        out of the same bytes, permanently and on disk. Those are retried,
        and abandoned only after MAX_TRANSIENT_FAILURES in a row.
        """
        unknown = [p for p in dict.fromkeys(paths) if not self.has(p)][: self.per_cycle]
        learned = 0
        dirty = False
        last_error: Exception | None = None
        for path in unknown:
            try:
                response = await client.get(self.base + path)
                response.raise_for_status()
                position, extent = parse_cap_area(response.text)
                text = parse_cap_text(response.text)
            except Exception as exc:
                last_error = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in PERMANENT_STATUS:
                    log.info("wmo cap %s is gone (%s), remembered as unplaceable", path, status)
                    self._give_up(path)
                    dirty = True
                    continue
                failures = self._failures.get(path, 0) + 1
                self._failures[path] = failures
                if failures >= MAX_TRANSIENT_FAILURES:
                    log.warning(
                        "wmo cap %s failed %d times in a row (%s), given up on for now",
                        path,
                        failures,
                        exc,
                    )
                    self._give_up(path)
                    dirty = True
                else:
                    log.warning("wmo cap %s did not resolve (%s), will retry", path, exc)
                continue
            self._texts[path] = text
            self._positions[path] = position
            self._extents[path] = extent
            self._legacy.discard(path)
            self._failures.pop(path, None)
            learned += 1
            dirty = True
        if health is not None:
            # The CAP resolver is where half the WMO alerts get their position
            # and all of them their instruction: when it stops answering, the
            # footer says so instead of the source staying plain green.
            if learned or not last_error:
                health.feed_ok("cap-documents")
            else:
                health.feed_failed("cap-documents", last_error)
        if dirty:
            self._evict()
            self._save()
        return learned

    def _evict(self) -> None:
        """Oldest first. A dict preserves insertion order, and insertion order
        here is the order the alerts were met -- close enough to their age."""
        # max(..., 0) is load-bearing. A negative `excess` fed to a slice does
        # not mean "evict nothing": `list(d)[:-1]` is every key BUT the last,
        # so a cache of 1999 against a ceiling of 2000 deleted 1998 of its 1999
        # entries, every cycle, and the CAP documents were all fetched again.
        # Measured: n=1200/max=2000 dropped 400, n=1999/max=2000 dropped 1998.
        excess = max(len(self._positions) - self.max_entries, 0)
        for path in list(self._positions)[:excess]:
            del self._positions[path]
            self._extents.pop(path, None)
            self._legacy.discard(path)
            self._texts.pop(path, None)

        # The texts have their own, much smaller ceiling: about a kilobyte
        # each against a few dozen bytes for a position, and only the alerts
        # currently in the feed can still need theirs.
        text_excess = max(len(self._texts) - self.max_texts, 0)
        for path in list(self._texts)[:text_excess]:
            del self._texts[path]
