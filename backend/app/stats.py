"""`GET /api/v1/internal/stats` -- the contract agreed with GStatsForge.

GStatsForge READS, products do not push. This module holds the counters that
answer it and nothing else: no persistence, no identifier of any kind, no
cookie, no per-visitor state. SOSForge sets no cookie and does no tracking,
and both nginx layers log in a deliberately redacted format with no IP; a
stats route is not where that stops being true.

**The honesty rules, which are the whole reason the contract was written
down.**

- A figure that is UNKNOWN is `null`, never 0. A zero is a claim ("nobody
  came"), and this product does not make claims it cannot support.
- A WINDOWED counter is `null` until the window has been covered since
  start. Nothing here is persisted, so a restart would otherwise read as a
  collapse: `page_loads_30d` on a service that redeploys weekly would say
  "traffic fell 80%" every Tuesday.
- `page_loads_*` is page loads, not people, and the field name says so.
- `sources_down` carries stable lowercase source codes, never a sentence.

**What this deployment cannot see.** nginx serves the SPA shell and
`/download/` straight from the image and the mounted volume
(`deploy/nginx.conf`: only `/api/`, `/healthz`, `/readyz` and `/ws` are
proxied), so the API observes neither a page load nor an APK download. Both
counters are wired here and both answer `null` until they have observed
something, rather than reporting the 0 they would otherwise hold for ever.
"""

from __future__ import annotations

import math
import time
from typing import Any

CONTRACT_VERSION = 1
PRODUCT = "sosforge"

HOUR = 3600.0
# 30 days plus the current hour. 721 integers, and a pruning pass that walks
# them: the whole structure is smaller than one event.
KEEP_HOURS = 24 * 30 + 1


class HourlyCounter:
    """Counts into one bucket per hour, and sums the last N hours.

    Hourly buckets, not a list of timestamps: the question asked is "how many
    in 24 h and in 30 d", a bucket answers both, and nothing about when any
    single one happened is kept. A 30-day window with second resolution would
    be a log of when people arrived.
    """

    def __init__(self, keep_hours: int = KEEP_HOURS):
        self.keep_hours = keep_hours
        self.total = 0
        self._buckets: dict[int, int] = {}

    def hit(self, now: float | None = None, count: int = 1) -> None:
        if count <= 0:
            return
        bucket = int((now if now is not None else time.time()) // HOUR)
        self._buckets[bucket] = self._buckets.get(bucket, 0) + count
        self.total += count
        self._prune(bucket)

    def _prune(self, newest: int) -> None:
        oldest = newest - self.keep_hours
        for bucket in [b for b in self._buckets if b < oldest]:
            del self._buckets[bucket]

    def window(self, hours: float, now: float | None = None) -> int:
        """How many fell in the last `hours`, counted by whole buckets. The
        current hour is partial and is counted in full: it is the only
        bucket that can be, and leaving it out would under-report by up to
        an hour on every read."""
        newest = int((now if now is not None else time.time()) // HOUR)
        first = newest - int(math.ceil(hours)) + 1
        return sum(count for bucket, count in self._buckets.items() if bucket >= first)


class PeakCounter:
    """The highest value seen in each hour. Same buckets, same reason."""

    def __init__(self, keep_hours: int = KEEP_HOURS):
        self.keep_hours = keep_hours
        self.observed = False
        self._buckets: dict[int, int] = {}

    def sample(self, value: int, now: float | None = None) -> None:
        bucket = int((now if now is not None else time.time()) // HOUR)
        if value > self._buckets.get(bucket, -1):
            self._buckets[bucket] = value
        self.observed = True
        oldest = bucket - self.keep_hours
        for old in [b for b in self._buckets if b < oldest]:
            del self._buckets[old]

    def peak(self, hours: float, now: float | None = None) -> int | None:
        newest = int((now if now is not None else time.time()) // HOUR)
        first = newest - int(math.ceil(hours)) + 1
        seen = [v for bucket, v in self._buckets.items() if bucket >= first]
        return max(seen) if seen else None


class Counters:
    """Everything the stats route reads, and the only state it keeps."""

    def __init__(self) -> None:
        # requests to GET / -- page loads, not people, and no identifier of
        # any kind is recorded with them
        self.page_loads = HourlyCounter()
        # complete 200 responses for an APK file. A 206 is a range (a phone
        # resuming), a HEAD is an update check: neither is a download.
        self.apk_downloads = HourlyCounter()
        # the pipeline's own ingest total, sampled so the last 24 h of it can
        # be answered without a second counter in the hot path
        self.ingested = HourlyCounter()
        self._ingested_seen = 0
        self.sockets = PeakCounter()

    def sample_ingested(self, total: int, now: float | None = None) -> None:
        """The pipeline counts; this records the DELTA into the current hour,
        so `events_last_24h` is literally the last 24 h of
        `events_ingested_since_start`."""
        if total > self._ingested_seen:
            self.ingested.hit(now, total - self._ingested_seen)
            self._ingested_seen = total

    def sample_sockets(self, open_now: int, now: float | None = None) -> None:
        self.sockets.sample(open_now, now)


counters = Counters()


# `latest.json` is written by tools/publish_apk.py on the host. Read at most
# once a minute: the stats route must not put a file read on the event loop
# of every call, and a release does not happen twice in a minute.
_APK_CACHE_SECONDS = 60.0
_apk_cache: tuple[float, str | None] = (float("-inf"), None)


def apk_version_live(downloads_dir: Any, now: float | None = None) -> str | None:
    """The version `/download/latest.json` currently names, or None when the
    file is not readable from here (which is the case in the compose stack:
    only the nginx container mounts it)."""
    global _apk_cache
    moment = now if now is not None else time.monotonic()
    if moment - _apk_cache[0] < _APK_CACHE_SECONDS:
        return _apk_cache[1]
    version: str | None = None
    try:
        import json
        from pathlib import Path

        data = json.loads(Path(downloads_dir).joinpath("latest.json").read_text(encoding="utf-8"))
        candidate = data.get("version") if isinstance(data, dict) else None
        version = str(candidate)[:32] if candidate else None
    except (OSError, ValueError, TypeError):
        version = None
    _apk_cache = (moment, version)
    return version


def _windowed(value: int, hours: float, uptime_seconds: float) -> int | None:
    """`null` until the window has been covered since start. Nothing is
    persisted, so a figure for a window longer than this process has lived
    would be a figure for a window that did not happen."""
    return value if uptime_seconds >= hours * HOUR else None


def body(
    *,
    generated_at: str,
    uptime_seconds: float,
    sockets_open: int,
    events_ingested_since_start: int,
    sources_up: int | None,
    sources_total: int | None,
    sources_down: list[str] | None,
    apk_version_live: str | None,
    api_version: int,
    app_version: str,
    now: float | None = None,
) -> dict[str, Any]:
    """The response. Every key of the contract, in its order, and no other."""
    page_total = counters.page_loads.total
    apk_total = counters.apk_downloads.total
    return {
        "contract_version": CONTRACT_VERSION,
        "generated_at": generated_at,
        "product": PRODUCT,
        # null, not 0, while nothing has been observed: in this deployment
        # nginx serves the shell itself and the API never sees a page load
        "page_loads_24h": (
            _windowed(counters.page_loads.window(24, now), 24, uptime_seconds)
            if page_total
            else None
        ),
        "page_loads_30d": (
            _windowed(counters.page_loads.window(24 * 30, now), 24 * 30, uptime_seconds)
            if page_total
            else None
        ),
        "sockets_open": sockets_open,
        "sockets_peak_24h": (
            _windowed(counters.sockets.peak(24, now) or 0, 24, uptime_seconds)
            if counters.sockets.observed
            else None
        ),
        # nginx serves /download/ straight from the mounted volume, so the
        # API cannot observe a download here either
        "apk_downloads_total": apk_total if apk_total else None,
        "apk_downloads_30d": (
            _windowed(counters.apk_downloads.window(24 * 30, now), 24 * 30, uptime_seconds)
            if apk_total
            else None
        ),
        "apk_version_live": apk_version_live,
        "events_ingested_since_start": events_ingested_since_start,
        "events_last_24h": _windowed(counters.ingested.window(24, now), 24, uptime_seconds),
        "sources_up": sources_up,
        "sources_total": sources_total,
        "sources_down": sources_down,
        "uptime_seconds": round(uptime_seconds, 1),
        "api_version": api_version,
        "app_version": app_version,
    }
