"""The agent itself: one websocket, one process, no polling.

Resource behaviour is the point here, so it is worth saying what makes it
cheap. There is no browser, no renderer, no timer loop, no local database.
The process sleeps inside `recv()` and the kernel wakes it when a frame
arrives -- about one small JSON object per second from the server's heartbeat,
which we drop unless it says something changed. What that costs is MEASURED in
the README, not asserted here.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from typing import Any

import websockets

from .alert_rules import (
    MEMORY_ALARMED_MAX,
    MEMORY_PRUNE_DAYS,
    MEMORY_RETIRED_MAX,
    MEMORY_SEEN_MAX,
    SEVERITY_RANK,
    TSUNAMI_PROMOTION,
)
from .config import Config
from .notify import notify as desktop_notify
from .proximity import Decision, concerns, epoch, refusal, should_notify

log = logging.getLogger("sosforge.agent")

KIND_ICON = {
    "earthquake": "🌍",
    "tsunami": "🌊",
    "volcano": "🌋",
    "cyclone": "🌀",
    "flood": "💧",
    "wildfire": "🔥",
    "storm": "⛈️",
    "heat": "🌡️",
    "space_weather": "☀️",
}

# The feed emits a tick every second. Fifteen seconds of silence is not a slow
# network, it is a dead connection -- and an agent that believes it is
# connected is an agent that is silently protecting nobody.
#
# It is also why `chunks=1` is not optional (see `socket_url`): `recv()`
# returns a COMPLETE frame, and an unchunked snapshot is 381 KB measured on
# production. On a slow link that frame does not finish inside the watchdog,
# the agent closes a connection that was working, and the loop never
# converges -- it protects nobody while announcing nothing.
SILENCE_TIMEOUT_S = 15.0
# How long the handshake itself may take. The silence watchdog only guards a
# socket believed connected: one stuck in CONNECTING (a captive portal, a
# proxy holding the upgrade) fired nothing at all and the agent hung there.
CONNECT_TIMEOUT_S = 10.0
# The backoff ceiling. 60 s meant this agent was deaf four times longer than
# the browser after the same blip, and the alert it exists to say early is the
# one it would then say a minute late.
MAX_BACKOFF_S = 15.0
# close 1013 is the server saying "try again later" (its per-address quota).
# Reconnecting at 1 s would be hammering a server that just told us not to.
BUSY_CLOSE_CODE = 1013
BUSY_DELAY_S = 15.0
# The largest frame we will accept. With `chunks=1` the snapshot arrives in
# pieces of a few KB; this only bounds the fallback path on a server too old
# to chunk, whose single snapshot frame was 381 KB measured.
MAX_FRAME_BYTES = 4 * 1024 * 1024
# How long `GET /api/version` may take before the agent connects anyway, with
# the options it would have asked for. Feature detection is an optimisation --
# the refusal path below is what makes it safe -- so it must never be the
# thing that delays the first connection.
PROBE_TIMEOUT_S = 5.0

# What the agent asks the socket for, and the feature each option needs.
# Never sent again once the server has refused it (`_refused`).
FEATURE_OPTIONS: tuple[tuple[str, str, str], ...] = (
    # a PINNED snapshot, delivered in small frames. Both halves matter: the
    # pinning is what puts every running severe alert into history (without it
    # the snapshot is the latest 300 events only, and a three-day-old red
    # cyclone's first revision arrives unknown and rings as brand new), and
    # the chunking is what lets it arrive at all on a slow link.
    ("snapshot_chunked", "chunks", "1"),
    # the tick without every source's health: 267 B against 13 451 B measured
    # on production, a 50x reduction, and the agent was downloading the health
    # of the whole planet every second to decide nothing with it.
    ("tick_lite", "tick", "lite"),
)
# The server's own words for a parameter it will not take, and what to stop
# sending when it says one. `unknown_param` and `too_long` are about the query
# as a whole, so everything negotiated goes.
REFUSAL_CODES: dict[str, tuple[str, ...]] = {
    "unknown_param": ("chunks", "tick"),
    "too_long": ("chunks", "tick"),
    "bad_chunks": ("chunks",),
    "bad_tick": ("tick",),
}

# How recent a rise in severity must be to count as news when it is only seen
# through a reconnect snapshot, which carries no `escalated` flag. Mirrors the
# server's breaking window (`breaking_seconds`, 900 s by default): live, the
# server decides; across an outage, this is the same rule applied here.
ESCALATION_WINDOW_S = 900.0

# What a purge reason means to the person who was told about the event. The
# reasons are the server's (`pipeline.retract`, the sweep, a scoped socket):
# `stale` is the sweep's word for an alert that ran its course.
WITHDRAWN = {
    "cancelled": ("Cancelled", "The source cancelled this alert."),
    "lifted": ("Lifted", "The alert has been lifted."),
    "expired": ("Ended", "This alert is over."),
    "stale": ("Ended", "This alert is over."),
    "out_of_scope": ("No longer near you", "It no longer concerns your area."),
}
WITHDRAWN_OTHER = ("Withdrawn", "The source withdrew this alert.")

PRUNE_SECONDS = MEMORY_PRUNE_DAYS * 86400.0
# How often the memories are swept. Every tick would be once a second for
# nothing: nothing ages meaningfully in a minute.
PRUNE_EVERY_S = 60.0


def _rank(event: dict) -> float:
    """Rule 7: the severity rank, PROMOTED by half a rung when the event
    carries the tsunami flag.

    Without it, an already-EXTREME quake that gains its flag is a rank that
    did not change, so the one line that says "go to high ground" arrives as a
    silent correction. The server counts the flag only inside its 900 s
    breaking window, and BMKG routinely sets `Potensi` later than that.
    """
    rank = float(SEVERITY_RANK.get(str(event.get("severity") or "info"), 0))
    return rank + TSUNAMI_PROMOTION if event.get("tsunami") else rank


def _severity_rank(event: dict) -> int:
    return SEVERITY_RANK.get(str(event.get("severity") or "info"), 0)


def _event_time(event: dict, fallback: float) -> float:
    when = epoch(event.get("time"))
    return fallback if when is None else when


class TimedMemory:
    """Ids with the time of the EVENT they carry, bounded.

    Two things decide what leaves. The bound evicts by **event time**, not by
    insertion order: a swarm of two thousand small quakes arriving after a
    running red warning must not be what pushes that warning out of memory,
    and insertion order is exactly what would have done it. The age sweep is
    for a laptop left running for a year, and it never touches an id the agent
    actually spoke about (`keep`), so nothing we announced can be forgotten
    and announced again.
    """

    def __init__(self, max_entries: int) -> None:
        self.max_entries = max_entries
        self._values: dict[str, Any] = {}
        self._when: dict[str, float] = {}

    def put(self, key: str, value: Any, when: float) -> None:
        self._values[key] = value
        self._when[key] = when
        if len(self._values) > self.max_entries:
            self._evict(len(self._values) - self.max_entries)

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def pop(self, key: str, default: Any = None) -> Any:
        self._when.pop(key, None)
        return self._values.pop(key, default)

    def when(self, key: str) -> float | None:
        return self._when.get(key)

    def ids(self) -> list[str]:
        return list(self._values)

    def __contains__(self, key: object) -> bool:
        return key in self._values

    def __len__(self) -> int:
        return len(self._values)

    def _evict(self, count: int) -> None:
        for key in sorted(self._when, key=lambda k: self._when[k])[:count]:
            self.pop(key)

    def sweep(self, now: float, keep: Iterable[str] = ()) -> int:
        """Drops what is older than the prune window, except the ids named."""
        kept = set(keep)
        stale = [k for k, w in self._when.items() if w < now - PRUNE_SECONDS and k not in kept]
        for key in stale:
            self.pop(key)
        return len(stale)


class RateLimiter:
    """A hard ceiling on notifications per hour.

    Not politeness: survival. A seismic swarm or a storm outbreak produces
    dozens of qualifying events in minutes, and a machine that buzzes forty
    times gets its notifications switched off by the person using it -- the
    one outcome this agent must never cause.
    """

    def __init__(self, max_per_hour: int):
        self.max_per_hour = max_per_hour
        self._stamps: list[float] = []

    def allow(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        self._stamps = [s for s in self._stamps if now - s <= 3600]
        if len(self._stamps) >= self.max_per_hour:
            return False
        self._stamps.append(now)
        return True


def format_event(event: dict, decision: Decision) -> tuple[str, str]:
    kind = str(event.get("kind") or "other")
    icon = KIND_ICON.get(kind, "⚠️")
    magnitude = event.get("magnitude")
    severity = str(event.get("severity") or "info").upper()

    if kind == "earthquake" and magnitude is not None:
        head = f"{icon} M{magnitude} earthquake"
    elif kind == "earthquake":
        head = f"{icon} Earthquake -- {severity}"
    else:
        head = f"{icon} {kind.replace('_', ' ').title()} -- {severity}"

    where = str(event.get("place") or "unknown location")
    if decision.area and decision.distance_km is not None and decision.distance_km < 1:
        where = f"{where} -- you are inside the warning area"
    elif decision.area and decision.distance_km is not None:
        where = f"{where} -- its area is {decision.distance_km:.0f} km from you"
    elif decision.distance_km is not None:
        where = f"{where} -- {decision.distance_km:.0f} km from you"

    detail = [where]
    if event.get("preliminary"):
        # Say it. The first automatic solution of a large quake is routinely
        # off by up to a magnitude unit, and a screenshot of the wrong number
        # travels further than the correction ever does.
        detail.append("preliminary, may be revised")
    depth = event.get("depth_km")
    if isinstance(depth, (int, float)):
        detail.append(f"depth {depth:.0f} km")
    return head, " · ".join(detail)


def api_base_of(ws_url: str) -> str:
    return ws_url.replace("wss://", "https://").replace("ws://", "http://").removesuffix("/ws")


def fetch_features(api_base: str, timeout: float = PROBE_TIMEOUT_S) -> set[str] | None:
    """`GET /api/version` -> the feature names, or None when it cannot be
    read. Blocking: called through `asyncio.to_thread`, never on the loop."""
    try:
        with urllib.request.urlopen(f"{api_base}/api/version", timeout=timeout) as response:
            payload = json.load(response)
        return {str(f) for f in payload.get("features") or ()}
    except Exception as exc:  # noqa: BLE001 -- offline, DNS, a proxy, a 404
        log.debug("could not read the server's features (%s)", exc)
        return None


def is_loopback(ws_url: str) -> bool:
    """Whether this URL points at this machine.

    `tools/drill.py` serves a fire drill on loopback ONLY, by construction (it
    refuses any other host), and every event it publishes is marked as a
    drill. So loopback is exactly where a drill-marked event is expected, and
    anywhere else it is a mistake to refuse (rule 6).
    """
    host = (urllib.parse.urlsplit(ws_url).hostname or "").casefold()
    return host in ("127.0.0.1", "::1", "localhost") or host.startswith("127.")


class Agent:
    def __init__(self, config: Config, notifier: Callable[..., bool] = desktop_notify):
        self.config = config
        self.notifier = notifier
        self.limiter = RateLimiter(config.max_per_hour)
        # Each id already judged, with the highest severity rank it was judged
        # at. Revisions arrive constantly -- an early warning is re-issued
        # every second or two, USGS revises magnitudes for hours -- and not
        # one of them may ring again at a rank already judged. A HIGHER rank
        # is judged afresh: this used to be a plain set, so the Bonin Islands
        # warning of 2026-10-25 (moderate -> severe -> extreme in 131 s, one
        # EventID) could never ring past its first, moderate, verdict.
        self._judged = TimedMemory(MEMORY_SEEN_MAX)
        # What was SAID, by id: the title of the notification delivered. A
        # cancelled early warning used to be dropped in silence, and the
        # "take cover" it had rung stood on the screen with no follow-up
        # (lane N's drill, 2026-10-27). An id leaves this map the moment its
        # follow-up is posted, so it is said once.
        self._notified = TimedMemory(MEMORY_ALARMED_MAX)
        # Ids the server has purged. A retired id NEVER alarms again (rule
        # 11): the JMA tsunami list purges and re-adds the same forecast every
        # five minutes, and each cycle used to produce one "Ended" follow-up
        # AND one fresh "take cover" for an advisory that had not changed.
        self._retired = TimedMemory(MEMORY_RETIRED_MAX)
        self.followed_up = 0
        # Only the FIRST snapshot is history. The server sends one on every
        # reconnect, and treating each as history swallowed whatever landed
        # during the drop -- a nearby M6.6 inside a 30 s outage was never said.
        self._history_loaded = False
        # A chunked snapshot is several frames (`snapshot` then `snapshot_more`
        # until `remaining` is 0). It is one snapshot: history only if the
        # FIRST frame was the first one.
        self._loading_history = False
        self._snapshot_remaining = 0
        self.connected = False
        # Whether the current connection delivered at least one frame: what
        # tells a working session that dropped from a server that never
        # answered, and so whether the backoff starts over.
        self.delivered = False
        # Whether the last close was the server's "try again later" (1013).
        self.busy = False
        self.notified = 0
        self.considered = 0
        # The server's clock minus ours, from every message that carries
        # `server_time`. Ages are computed on the SERVER's clock (the product
        # rule): a laptop whose clock is a day out must not decide that every
        # alert is a day old, nor that a day-old one just happened.
        self._skew = 0.0
        self._last_sweep = 0.0
        # Query options the server has refused: never sent again.
        self._refused: set[str] = set()
        self._probed = False
        # A drill is refused everywhere but on a loopback feed, which is the
        # only place `tools/drill.py` can serve one. `None` means that rule;
        # True or False in the config overrides it.
        self.accept_drills = (
            is_loopback(config.url) if config.accept_drills is None else config.accept_drills
        )

    # ------------------------------------------------------------ the clock

    def server_now(self) -> float:
        """Now, on the server's clock, as a POSIX second."""
        return time.time() + self._skew

    def _read_clock(self, message: dict) -> None:
        stamp = epoch(message.get("server_time"))
        if stamp is not None:
            self._skew = stamp - time.time()

    # ------------------------------------------------------------- the wire

    def socket_url(self) -> str:
        """The configured URL plus the options this server accepts.

        Appended rather than replaced: a URL that already carries a scope or a
        filter keeps it.
        """
        wanted = {key: value for _, key, value in FEATURE_OPTIONS if key not in self._refused}
        if not wanted:
            return self.config.url
        parts = urllib.parse.urlsplit(self.config.url)
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        have = {k for k, _ in query}
        query += [(k, v) for k, v in wanted.items() if k not in have]
        return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))

    async def probe_features(self) -> None:
        """Ask the server what it supports, once, and stop asking for what it
        does not.

        Optimistic when it cannot be read: the options are sent anyway and the
        server's own refusal (`error`, then close 1008) is what takes them off
        -- so a slow or blocked `/api/version` costs one connection, never the
        pinned snapshot this agent needs to keep quiet.
        """
        if self._probed:
            return
        features = await asyncio.to_thread(fetch_features, api_base_of(self.config.url))
        if features is None:
            return
        self._probed = True
        for feature, key, _ in FEATURE_OPTIONS:
            if feature not in features:
                self._refused.add(key)
                log.info("the server does not offer %s: dropping %s", feature, key)

    # ---------------------------------------------------------- the verdict

    def handle(self, message: dict) -> bool:
        """One server message. Returns whether it produced a notification."""
        kind = message.get("type")
        self._read_clock(message)
        now = self.server_now()

        if kind == "tick":
            self._sweep(now)
            return False

        if kind == "error":
            self._refuse_options(str(message.get("code") or ""))
            return False

        if kind in ("snapshot", "snapshot_more"):
            if kind == "snapshot":
                self._loading_history = not self._history_loaded
                self._snapshot_remaining = int(message.get("more") or 0)
            else:
                self._snapshot_remaining = int(message.get("remaining") or 0)
            notified = self._ingest(message.get("events") or [], now)
            if self._snapshot_remaining <= 0:
                if self._loading_history:
                    log.info("connected -- %d events already known", len(self._judged))
                self._history_loaded = True
                self._loading_history = False
            return notified

        if kind == "purge":
            word, body = WITHDRAWN.get(str(message.get("reason") or ""), WITHDRAWN_OTHER)
            notified = False
            for raw_id in message.get("ids") or []:
                event_id = str(raw_id)
                said = self._notified.pop(event_id, None)
                # Rule 11: retired, not forgotten. Forgetting it is what made
                # a purge-and-re-add ring again five minutes later.
                self._retired.put(event_id, True, self._judged.when(event_id) or now)
                if said is not None:
                    notified = self._follow_up(f"{word} -- {said}", body) or notified
            return notified

        if kind not in ("event", "update"):
            return False

        event = message.get("event") or {}
        # A revision of something we SAID that no longer concerns this
        # machine: relocated out of reach, revised below the threshold, or
        # lifted by its issuer. The socket is unscoped, so no `out_of_scope`
        # purge will ever come for it; this is the same news, read off the
        # revision itself.
        if (
            kind == "update"
            and str(event.get("id")) in self._notified
            and self._no_longer_applies(event, now)
        ):
            return True
        known = self._judged.get(str(event.get("id")))
        # An update only rings when the server calls it an escalation: it
        # alone knows whether the rise is inside its breaking window, so a
        # two-hour-old quake reviewed upwards stays a silent correction. An
        # older server that sends no flag keeps the old silence.
        if known is not None and kind == "update" and not message.get("escalated"):
            self._remember(event, now)
            return False
        return self._consider(
            event,
            now,
            breaking=bool(message.get("breaking")),
            escalated=bool(message.get("escalated")),
        )

    def _ingest(self, events: list[dict], now: float) -> bool:
        """A snapshot frame: history on the first snapshot, caught up on a
        reconnect exactly as it would have been judged live."""
        if self._loading_history:
            # The backlog is history, not news. Remembering it is exactly
            # what stops the agent from firing three hundred notifications
            # the second it starts.
            for event in events:
                self._remember(event, now)
            return False

        notified = False
        for event in events:
            if str(event.get("id")) in self._notified and self._no_longer_applies(event, now):
                notified = True
                continue
            known = self._judged.get(str(event.get("id")))
            if known is not None and _rank(event) > known:
                age = now - _event_time(event, now)
                if not 0 <= age <= ESCALATION_WINDOW_S:
                    self._remember(event, now)
                    continue
            notified = self._consider(event, now) or notified
        return notified

    def _refuse_options(self, code: str) -> None:
        dropped = REFUSAL_CODES.get(code, ())
        if not dropped:
            log.warning("the server refused the socket (%s)", code)
            return
        self._refused.update(dropped)
        self._probed = True
        log.warning("the server refused %s (%s): not asking again", ", ".join(dropped), code)

    def _decide(self, event: dict, now: float, *, breaking: bool, escalated: bool) -> Decision:
        return should_notify(
            event,
            self.config.lat,
            self.config.lon,
            min_severity=self.config.min_severity,
            max_distance_km=self.config.max_distance_km,
            home_country=self.config.country_code if self.config.zone_alerts else None,
            now=now,
            breaking=breaking,
            escalated=escalated,
            accept_drills=self.accept_drills,
        )

    def _concerns(self, event: dict) -> Decision:
        """Where it is and how bad it is, with no recency rule: what a
        revision of something already announced is judged on. Judging it on
        recency too would post "Downgraded" for an alert whose only change is
        that it got an hour older."""
        return concerns(
            event,
            self.config.lat,
            self.config.lon,
            min_severity=self.config.min_severity,
            max_distance_km=self.config.max_distance_km,
            home_country=self.config.country_code if self.config.zone_alerts else None,
        )

    def _no_longer_applies(self, event: dict, now: float) -> bool:
        """For a notified event: posts the follow-up and returns True when
        this version would not have been notified at all."""
        event_id = str(event.get("id"))
        # Lifted by its issuer, or past its own expiry: the strongest form of
        # "no longer applies", and the agent read neither of them.
        refused = refusal(event, now, accept_drills=self.accept_drills)
        if refused in ("Lifted", "Ended", "Cancelled"):
            said = self._notified.pop(event_id)
            self._remember(event, now)
            self._retired.put(event_id, True, _event_time(event, now))
            body = {
                "Lifted": "The issuer lifted this alert.",
                "Ended": "This alert is over.",
                "Cancelled": "The source cancelled this alert.",
            }[refused]
            return self._follow_up(f"{refused} -- {said}", body)

        decision = self._concerns(event)
        if decision.notify:
            return False
        said = self._notified.pop(event_id)
        self._remember(event, now)
        rank_ok = _severity_rank(event) >= SEVERITY_RANK.get(self.config.min_severity, 2)
        word = "No longer near you" if rank_ok else "Downgraded"
        return self._follow_up(f"{word} -- {said}", f"Revised: {decision.reason}.")

    def _follow_up(self, title: str, body: str) -> bool:
        """The correction to a notification already delivered. Never with
        the alarm sound, and not held by the hourly ceiling: it can only
        follow a notification that ceiling already let through, so it can
        never outnumber them. `osascript` gives no handle on a delivered
        notification, so it cannot be withdrawn; it is answered instead."""
        self.notifier(title, body, urgent=False)
        self.followed_up += 1
        log.info("FOLLOW-UP %s -- %s", title, body)
        return True

    def _remember(self, event: dict, now: float) -> None:
        event_id = str(event.get("id"))
        known = self._judged.get(event_id)
        rank = _rank(event)
        self._judged.put(
            event_id,
            rank if known is None else max(known, rank),
            _event_time(event, now),
        )

    def _sweep(self, now: float) -> None:
        if now - self._last_sweep < PRUNE_EVERY_S:
            return
        self._last_sweep = now
        # Never an id we spoke about: a still-running alert must not fall out
        # of memory and ring again.
        gone = self._judged.sweep(now, keep=(*self._notified.ids(), *self._retired.ids()))
        if gone:
            log.debug("forgot %d events older than %d days", gone, MEMORY_PRUNE_DAYS)

    def _consider(
        self, event: dict, now: float, *, breaking: bool = False, escalated: bool = False
    ) -> bool:
        event_id = str(event.get("id"))
        if event_id in self._retired:
            # Rule 11. The source re-listing a withdrawn alert is not news.
            log.debug("retired, staying silent: %s", event.get("place"))
            self._remember(event, now)
            return False
        known = self._judged.get(event_id)
        if known is not None and _rank(event) <= known:
            return False

        self.considered += 1
        decision = self._decide(event, now, breaking=breaking, escalated=escalated)
        self._remember(event, now)

        if not decision.notify:
            log.debug("silent: %s (%s)", event.get("place"), decision.reason)
            return False

        if not self.limiter.allow():
            log.warning("rate limit reached, holding back: %s", event.get("place"))
            return False

        title, body = format_event(event, decision)
        urgent = str(event.get("severity")) in ("severe", "extreme") and self.config.sound
        self.notifier(title, body, urgent=urgent)
        self.notified += 1
        self._notified.put(event_id, title, _event_time(event, now))
        log.info("NOTIFIED %s -- %s (%s)", title, body, decision.reason)
        return True

    # ----------------------------------------------------------- the socket

    async def run_once(self) -> None:
        """One connection, until it dies."""
        await self.probe_features()
        self._snapshot_remaining = 0
        self._loading_history = False
        self.busy = False
        url = self.socket_url()
        async with websockets.connect(
            url,
            ping_interval=20,
            open_timeout=CONNECT_TIMEOUT_S,
            max_size=MAX_FRAME_BYTES,
        ) as socket:
            self.connected = True
            log.info("listening to %s", url)
            try:
                while True:
                    raw = await asyncio.wait_for(socket.recv(), timeout=SILENCE_TIMEOUT_S)
                    self.delivered = True
                    try:
                        self.handle(json.loads(raw))
                    except (ValueError, TypeError) as exc:
                        # One malformed frame must not take the connection with
                        # it; the next one is a second away.
                        log.warning("unreadable message: %s", exc)
            except websockets.ConnectionClosed as closed:
                self.busy = closed.rcvd is not None and closed.rcvd.code == BUSY_CLOSE_CODE
                raise
            finally:
                self.connected = False

    async def run_forever(self) -> None:
        delay = 1.0
        while True:
            self.delivered = False
            reason: object = "closed"
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 -- ANY failure means retry
                # Deliberately blind: DNS, TLS, a proxy, a closed laptop lid.
                # There is no failure mode where giving up is better than
                # reconnecting, and an agent that exits is one that protects
                # nobody until someone notices.
                reason = exc
            # `run_once` only ever leaves by an exception, so a reset placed
            # after it never ran: a backoff grown to 60 s during one bad night
            # stayed at 60 s for the life of the process. A session that
            # delivered frames was a working connection, and its drop starts
            # the backoff over.
            if self.delivered and not self.busy:
                delay = 1.0
            if self.busy:
                # 1013 is "try again later", not a failure to retry through:
                # the snapshot arrived, so `delivered` is set, and resetting
                # to one second would hammer a server already at its cap.
                delay = max(delay, BUSY_DELAY_S)
            log.warning("disconnected (%s), retrying in %.0f s", reason, delay)
            await asyncio.sleep(delay)
            # Capped backoff: a laptop waking with no network must not spin,
            # and one whose network just came back must not wait a minute
            # before it starts protecting again.
            delay = min(delay * 2, MAX_BACKOFF_S)


async def main_async(config: Config, notifier: Callable[..., bool] = desktop_notify) -> None:
    agent = Agent(config, notifier)
    with contextlib.suppress(asyncio.CancelledError):
        await agent.run_forever()
