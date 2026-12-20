"""In-memory store: ring buffer + index by id, with optional JSONL append.

No database in v1: a live tracker needs the last hour, not a warehouse. The
JSONL persistence is enough to replay/audit, and Postgres can be plugged in
behind the same interface if history becomes a need.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import deque
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from app.models.event import Event, Kind, Severity, utcnow

log = logging.getLogger(__name__)

_LADDER = list(Severity)

# `events-<YYYY-MM-DD>.jsonl`, plus whatever an operator appended to it
# (`.bak`, `.gz`, `.1`). Anchored at both ends: nothing else in the data
# directory may ever match.
_JOURNAL_NAME = re.compile(r"^events-(\d{4}-\d{2}-\d{2})\.jsonl(?:\.[A-Za-z0-9_-]{1,16})?$")

# How many past versions of one event are remembered, to tell a re-listing
# from a revision. Two is enough for the measured case (one alert listed once
# per language); four leaves room for a third and a fourth translation
# without pretending to hold an event's whole history.
FLAP_MEMORY = 4


def severity_rank(severity: Severity) -> int:
    """0 for info up to 4 for extreme: the enum is declared in that order."""
    return _LADDER.index(severity)


@dataclass(frozen=True)
class Removal:
    """A journal line saying an event LEFT the store, and why.

    The journal used to record only what arrived. A cancelled early warning,
    a lifted tsunami advisory, an alert the sweep retired: none of them wrote
    anything, so the next restart replayed the event back onto the map --
    after every single deploy, the withdrawn warning was live again.
    """

    id: str
    reason: str


class EventStore:
    def __init__(self, maxlen: int = 5000, data_dir: Path | None = None, persist: bool = True):
        self._ring: deque[Event] = deque(maxlen=maxlen)
        self._by_id: dict[str, Event] = {}
        self._lock = threading.RLock()
        self._persist = persist
        self._replaying = False
        self._data_dir = data_dir
        self.counters: dict[str, int] = {}
        # Events whose cluster lost its representative and that were promoted
        # in its place. The store is synchronous and the hub is not, so the
        # promotion is recorded here and drained by whoever can await.
        self._promotions: list[Event] = []
        # The highest (severity rank, tsunami) each stored event has EVER
        # held. An escalation is measured against this, not against the
        # previous version: measured over seven days of production, The
        # Geysers swarm crossed the 30-quake line, fell back and crossed it
        # again: nine alarms for one swarm against the previous version, two
        # against the peak (its entry was purged and re-created in between).
        self._peaks: dict[str, tuple[int, bool]] = {}
        # The content fingerprints each stored event has ALREADY HELD, newest
        # last, bounded by FLAP_MEMORY. A source that hands us a version this
        # event has already been is re-listing, not revising -- see `upsert`.
        self._held: dict[str, deque[str]] = {}
        # How many such re-listings were refused. Observability only (it is
        # not in `stats()`: that dict is the per-second tick, and this is a
        # diagnostic), but it is what makes the saving measurable.
        self.relisted = 0
        # Bumped on every change a client could see: an insert, a revision, a
        # removal, a promotion. Whoever caches something derived from the
        # store (the shared websocket snapshot) compares it to know the cache
        # is still exact. A `last_seen` refresh is not a change: nothing is
        # broadcast for it either.
        self.version = 0

        if self._persist and self._data_dir:
            self._data_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------- writing

    def upsert(self, event: Event) -> tuple[Event, str]:
        """Inserts or updates. Returns (event, action) where action = new|update|noop."""
        with self._lock:
            existing = self._by_id.get(event.id)
            if existing is None:
                # A full ring evicts exactly ONE event on append: the head. We
                # look at it BEFORE appending, because afterwards it is gone
                # and the only way left to find out is to rescan everything --
                # which is what this used to do, on every single insert, for
                # the entire life of the process.
                evicted = self._ring[0] if len(self._ring) == self._ring.maxlen else None
                self._by_id[event.id] = event
                self._ring.append(event)
                if evicted is not None:
                    self._forget(evicted)
                # NOT during a replay. This counter is what /api/sources shows
                # as "ingested", meaning what this source delivered in THIS
                # session; crediting it with journal-restored events made every
                # source overstate itself after each restart -- the misleading
                # observability the events_seen/ingested split exists to avoid.
                if not self._replaying:
                    self.counters[event.source] = self.counters.get(event.source, 0) + 1
                self._peaks[event.id] = (severity_rank(event.severity), event.tsunami)
                self._held[event.id] = deque(maxlen=FLAP_MEMORY)
                self.version += 1
                self._write_jsonl(event, "new")
                return event, "new"

            # Each fingerprint once per upsert: this runs for every event of
            # every cycle of every source, and the WMO aggregate alone is
            # 2200 of them at a time.
            was, now_print = existing.fingerprint(), event.fingerprint()
            if was == now_print:
                # nothing new, but the source just mentioned it again: this is
                # exactly what `last_seen` must record
                # during a replay, `last_seen` must stay the journal's value:
                # refreshing it gave every dead alert six more hours of grace
                # at each restart, and masked the purge entirely
                if not self._replaying:
                    existing.last_seen = utcnow()
                return existing, "noop"

            # A version this event has ALREADY HELD is the source re-listing
            # itself, not revising. Measured on the live WMO aggregate
            # (2026-12-20, 3392 items): the feed lists one CAP alert ONCE PER
            # LANGUAGE -- `2.49.0.0.724.0.ES...` arrives as "Extreme
            # coastalevent warning" and again as "Aviso de costeros de nivel
            # rojo", same id, same area, same tier, same expiry. Both are
            # emitted every cycle, so the store wrote two journaled revisions
            # per cycle, for ever: one Spanish alert rewritten 316 times in a
            # day on production, 8590 records for 74 ids, 22.7 MB of journal
            # against 2.3. Every open tab was told twice a cycle too.
            #
            # Narrow on purpose. It only refuses a version already seen, and
            # only while the four fields that decide whether an alert is in
            # force and how loudly -- severity, the tsunami flag, `expires`
            # and `ongoing` -- are unchanged. An upgrade, a downgrade, an
            # extension or a lift is never swallowed by it, whatever else the
            # feed does with the text.
            if self._relisting(existing, event, now_print):
                if not self._replaying:
                    existing.last_seen = utcnow()
                self.relisted += 1
                return existing, "noop"

            # revision: keep the object in place (thus in the ring) and update it
            self._held.setdefault(event.id, deque(maxlen=FLAP_MEMORY)).append(was)
            event.received_at = existing.received_at
            event.cluster_id = existing.cluster_id or event.cluster_id
            event.revision = existing.revision + 1
            event.updated_at = utcnow()
            event.last_seen = existing.last_seen if self._replaying else utcnow()
            self._by_id[event.id] = event
            for i, e in enumerate(self._ring):
                if e.id == event.id:
                    self._ring[i] = event
                    break
            rank, tsunami = self._peaks.get(event.id, (0, False))
            self._peaks[event.id] = (
                max(rank, severity_rank(event.severity)),
                tsunami or event.tsunami,
            )
            self.version += 1
            self._write_jsonl(event, "update")
            return event, "update"

    def _relisting(self, existing: Event, event: Event, fingerprint: str) -> bool:
        """Is this incoming version one the event has already held, with
        nothing that decides an alarm moved?"""
        if (
            existing.severity is not event.severity
            or existing.tsunami != event.tsunami
            or existing.expires != event.expires
            or existing.ongoing != event.ongoing
        ):
            return False
        return fingerprint in self._held.get(event.id, ())

    def peak(self, event_id: str) -> tuple[int, bool] | None:
        """The highest (severity rank, tsunami) this event has held so far, or
        None if it is not stored. Read it BEFORE the upsert that may raise it."""
        with self._lock:
            return self._peaks.get(event_id)

    def _forget(self, evicted: Event) -> None:
        """One event just left the ring. Drop it from the index, and PROMOTE a
        survivor if it was representing a cluster.

        Without that promotion a whole quake dropped out of the feed:
        `primary_only` hides any event whose `cluster_id` is not its own, so
        when EMSC (arrived first, thus evicted first) left while the USGS
        solution stayed, nobody displayed that quake anymore.

        The full-ring pass only runs in that case -- an evicted event that was
        its own cluster's primary -- instead of on every insert.
        """
        # Guard against an id reused by a live entry: a revision replaces the
        # object in place, so the evicted instance may be a stale copy of an
        # id that is still current.
        if self._by_id.get(evicted.id) is evicted:
            self._by_id.pop(evicted.id, None)
            self._peaks.pop(evicted.id, None)
            self._held.pop(evicted.id, None)
        if evicted.cluster_id == evicted.id:
            self._promote_orphans(evicted.id)

    def _promote_orphans(self, dead_cluster: str) -> None:
        """The oldest survivor of the orphaned cluster becomes its primary."""
        new_primary: str | None = None
        for event in self._ring:
            if event.cluster_id != dead_cluster:
                continue
            if new_primary is None:
                new_primary = event.id
            event.cluster_id = new_primary
            self.version += 1
            if event.id == new_primary:
                self._promotions.append(event)

    def drain_promotions(self) -> list[Event]:
        """Takes the pending promotions. Whoever drains them must broadcast
        them: a promotion that stays server-side is invisible to every tab
        already told the survivor was a duplicate."""
        with self._lock:
            out, self._promotions = self._promotions, []
        return out

    def remove(self, event_ids: Iterable[str], reason: str = "removed") -> list[Event]:
        """Explicit removal. Returns what was really removed, so the caller
        never announces the disappearance of something that was not there."""
        wanted = set(event_ids)
        with self._lock:
            gone = [e for e in self._ring if e.id in wanted]
            if not gone:
                return []
            self._drop(gone, {e.id: reason for e in gone})
        return gone

    def _drop(self, events: list[Event], reasons: dict[str, str]) -> None:
        """Removes a batch from the ring and the index, and journals why.
        Caller holds the lock."""
        dead = {e.id for e in events}
        kept = [e for e in self._ring if e.id not in dead]
        self._ring.clear()
        self._ring.extend(kept)
        self.version += 1
        at = utcnow().isoformat()
        for event in events:
            self._by_id.pop(event.id, None)
            self._peaks.pop(event.id, None)
            self._held.pop(event.id, None)
            self._write_line(
                {"action": "remove", "id": event.id, "reason": reasons[event.id], "at": at}
            )
        for orphaned in {e.cluster_id for e in events if e.cluster_id == e.id}:
            if orphaned:
                self._promote_orphans(orphaned)

    def _write_jsonl(self, event: Event, action: str) -> None:
        # Without `raw`, the verbatim upstream payload: 19.4 % of the live
        # journal's bytes (2026-10-27), and nothing reads it back from a
        # restored event -- sources read `raw` only on what they just parsed.
        self._write_line({"action": action, **event.model_dump(mode="json", exclude={"raw"})})

    def _write_line(self, record: dict) -> None:
        # `_replaying` avoids duplicating the journal on every restart: without
        # this guard, re-reading 400 events immediately rewrote them.
        if self._replaying or not (self._persist and self._data_dir):
            return
        day = utcnow().strftime("%Y-%m-%d")
        path = self._data_dir / f"events-{day}.jsonl"
        try:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, default=str) + "\n")
        except OSError as exc:  # the disk must never kill the live feed
            log.warning("jsonl persistence failed: %s", exc)

    # ------------------------------------------------------------------- reading

    def get(self, event_id: str) -> Event | None:
        with self._lock:
            return self._by_id.get(event_id)

    def recent(
        self,
        limit: int = 300,
        kind: str | None = None,
        min_magnitude: float | None = None,
        since: datetime | None = None,
        primary_only: bool = False,
    ) -> list[Event]:
        with self._lock:
            items: Iterable[Event] = self._ring
            out: list[Event] = []
            for e in items:
                if kind and e.kind.value != kind:
                    continue
                if min_magnitude is not None and (e.magnitude or 0) < min_magnitude:
                    continue
                if since and e.time < since:
                    continue
                # a cluster is only represented by its primary (cluster_id == id)
                if primary_only and e.cluster_id and e.cluster_id != e.id:
                    continue
                out.append(e)
        # sort by event date, descending: the feed shows what just happened,
        # not what was just polled (a 3-day-old bulletin comes back every
        # polling cycle and would squat the top of the list)
        out.sort(key=lambda e: e.time, reverse=True)
        return out[:limit]

    def prune_stale(self, max_silence_hours: float) -> list[Event]:
        """Removes events that no source has mentioned again for a long time.

        Two ways out. An explicit `expires` in the past is the source telling
        us the alert is over -- that is exact, and it wins. Silence is the
        fallback for the sources that publish no expiry: the ingestion horizon
        exempts alerts that are severe AND ongoing, because a red cyclone does
        not expire in three days, but nothing ever made them leave. A source
        that stops mentioning an alert has implicitly said it is finished.
        """
        now = utcnow()
        cutoff = now - timedelta(hours=max_silence_hours)
        with self._lock:
            # What decides is the NATURE of the event, not the flag. An
            # earthquake is a point in time: its source stops listing it the
            # moment it leaves the publication window, which says nothing
            # about the quake -- purging on silence would cut the history to a
            # few hours while the UI offers 24. Everything else here is an
            # interval (a warning, an eruption, a fire, a geomagnetic storm),
            # and a source that stops publishing an interval has said it ended.
            #
            # Keying on `ongoing` alone was measurably not enough: the running
            # instance held 210 severe thunderstorm warnings, none of them
            # still in `/alerts/active`, all of them ingested before that flag
            # was set on NWS -- over for hours, displayed as current.
            #
            # `ongoing` earthquakes stay in scope: swarm and aftershock entries
            # are quakes by kind and intervals by nature, and they say so.
            #
            # `<=`, the same instant as the pipeline's ingest guard. They were
            # `<` here and `<=` there, so an alert whose end is exactly now was
            # kept by the sweep and cut at ingest -- one rule, two answers,
            # depending only on which path happened to see it.
            stale = [
                e
                for e in self._ring
                if (e.expires is not None and e.expires <= now)
                or (e.last_seen < cutoff and (e.ongoing or e.kind is not Kind.EARTHQUAKE))
            ]
            if not stale:
                return []
            self._drop(
                stale,
                {
                    e.id: "expired" if e.expires is not None and e.expires <= now else "stale"
                    for e in stale
                },
            )
        return stale

    def stats(self) -> dict:
        now = utcnow()
        with self._lock:
            events = list(self._ring)
        last_hour = [e for e in events if e.time > now - timedelta(hours=1)]
        quakes = [e for e in last_hour if e.kind.value == "earthquake"]
        mags = [e.magnitude for e in quakes if e.magnitude is not None]
        # A tsunami is active while it is IN FORCE, not while it is recent. A
        # JMA advisory is dated when it is issued and stays in force for
        # hours: counting only the last hour showed 0 through the rest of the
        # warning, next to a map still showing it. An ongoing alert counts
        # until it expires or is lifted (which removes it); a point-in-time
        # statement riding on a quake (BMKG "berpotensi tsunami") keeps the
        # one-hour reading it always had.
        tsunamis = [
            e
            for e in events
            if e.tsunami
            and (e.expires is None or e.expires > now)
            and (e.ongoing or e.time > now - timedelta(hours=1))
        ]
        return {
            "total_buffered": len(events),
            "last_hour": len(last_hour),
            "earthquakes_last_hour": len(quakes),
            "max_magnitude_last_hour": max(mags) if mags else None,
            "tsunami_active": len(tsunamis),
            "by_source": dict(self.counters),
            "server_time": now.isoformat(),
        }

    def purge_journals(self, keep_days: int) -> list[Path]:
        """Deletes journals older than `keep_days`.

        The journal grows by about 5 MB per day and was never purged: on a
        service that runs continuously, the volume ends up saturating the
        host's disk -- shared with the other products of the suite.

        A COPY of a journal is a journal. The glob was `events-*.jsonl`, so
        the eight `events-2026-08-*.jsonl.bak` files on production -- 46 MB,
        37% of the whole volume -- were never purged, three months after the
        day they hold. Nothing in this repository writes a `.bak`: they come
        from an operator or a tool outside it, so "stop producing them" is
        not a fix available here, while "a day's journal is a day's journal
        whatever got appended to its name" is. The day is read from the name
        with a pattern rather than from `Path.stem`, which stops at the LAST
        dot (`events-2026-08-01.jsonl.bak` -> `events-2026-08-01.jsonl`) and
        is what hid them. Only a name of that exact shape is touched: a
        source memory, the zone cache and the CAP cache live in the same
        directory and must never match.
        """
        if not self._data_dir or not self._data_dir.exists():
            return []
        cutoff = (utcnow() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        removed = []
        for journal in sorted(self._data_dir.glob("events-*.jsonl*")):
            match = _JOURNAL_NAME.match(journal.name)
            # string comparison: the filename's ISO format sorts correctly
            if match and match.group(1) < cutoff:
                try:
                    journal.unlink()
                    removed.append(journal)
                except OSError as exc:
                    log.warning("could not purge journal %s: %s", journal.name, exc)
        return removed

    @staticmethod
    def read_journal(path: Path) -> list[Event | Removal]:
        """Reads a JSONL back, IN ORDER: events and the removals between them.
        Reads only -- writing them is the pipeline's job, so that a restored
        event goes through dedup like any other. It used to store them
        directly, and the deduper therefore woke up blind at every restart.

        Order is the whole point of a removal: it cancels what came before it
        and nothing after, so an advisory lifted and then re-issued is back.
        A journal written before removals were journaled simply has none.

        No age filter here. It used to skip every event dated more than 24 h
        ago, a second and stricter rule than the pipeline's own horizon
        (three days, ongoing alerts exempt), so a restart restored 679 of the
        1347 events the store held (journal of 2026-10-26): 362 of 499 alerts
        gone until their next poll, quakes between 24 h and 3 days old gone
        for good. The pipeline the replay goes through is the one rule.

        Read line by line: a day of journal is never copied whole into
        memory at startup, and a line cut by a crash costs that line only.
        """
        if not path.exists():
            return []
        entries: list[Event | Removal] = []
        with path.open(encoding="utf-8") as journal:
            for line in journal:
                try:
                    data = json.loads(line)
                    action = data.pop("action", None)
                    if action == "remove":
                        reason = str(data.get("reason") or "removed")
                        entries.append(Removal(str(data["id"]), reason))
                        continue
                    entries.append(Event.model_validate(data))
                except Exception:
                    continue
        return entries

    @contextmanager
    def replaying(self) -> Iterator[None]:
        """During a replay the store must not rewrite its own journal, and must
        not refresh `last_seen`: doing so granted every dead alert a fresh six
        hours of grace at each restart and hid the sweep completely."""
        self._replaying = True
        try:
            yield
        finally:
            self._replaying = False
