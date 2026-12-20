"""The first snapshot: the three ways this agent failed before it had said
anything at all.

1. It connected with **no query** (`config.py`), so `chunked` was False on the
   server, so `pin` was False (`backend/app/main.py`, `compose(..., pin=
   chunked)`): its snapshot was the latest 300 events and nothing else. Every
   PINNED event -- running, or a tsunami, or severe and above -- older than
   that cut was absent from its history, so the first `update` such an event
   received was unknown, and a three-day-old red cyclone rang as brand new.
2. The same missing query meant the whole snapshot arrived as ONE frame (381
   KB measured on production) against a 15 s silence watchdog. `recv()`
   returns only a complete frame. `backend/app/scope.py` documents this for
   the web, verbatim: *a client's 15 s silence watchdog runs while it
   downloads: on a slow link a fresh tab closed mid-snapshot and reconnected
   forever*. The browser and Android got `chunks=1`; this did not.
3. No connect timeout at all, and no handling of close 1013.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import urllib.parse

import pytest
import websockets

from sosforge_agent import agent as agent_module
from sosforge_agent.agent import Agent
from sosforge_agent.config import Config

HOME_LAT, HOME_LON = 35.68, 139.77


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test here may touch the network. `run_once` probes `/api/version`
    before it connects, and a test that reached production would be slow,
    flaky and a promise broken."""
    monkeypatch.setattr(
        agent_module,
        "fetch_features",
        lambda base, timeout=agent_module.PROBE_TIMEOUT_S: {"snapshot_chunked", "tick_lite"},
    )


@contextlib.asynccontextmanager
async def serving(handler):
    """A real websocket server on a free loopback port, closed without
    waiting for its handlers: a test must not hang on a handler that is still
    politely sleeping."""
    server = await websockets.serve(handler, "127.0.0.1", 0)
    try:
        yield f"ws://127.0.0.1:{next(iter(server.sockets)).getsockname()[1]}/ws"
    finally:
        server.close()


class Spy:
    def __init__(self):
        self.calls: list[tuple[str, str, bool]] = []

    def __call__(self, title, body, urgent=False):
        self.calls.append((title, body, urgent))
        return True


def config(url: str = "wss://sosforge.soclose.co/ws", **kw) -> Config:
    base = {"lat": HOME_LAT, "lon": HOME_LON, "label": "home", "url": url}
    base.update(kw)
    return Config(**base)


def quake(**kw) -> dict:
    base = {
        "id": "usgs:1",
        "kind": "earthquake",
        "severity": "severe",
        "magnitude": 6.4,
        "lat": HOME_LAT,
        "lon": HOME_LON,
        "place": "near Tokyo",
        "ongoing": True,
    }
    base.update(kw)
    return base


def query_of(url: str) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class TestWhatItAsksTheServerFor:
    def test_it_asks_for_a_chunked_and_therefore_pinned_snapshot(self):
        assert query_of(Agent(config(), Spy()).socket_url()) == {"chunks": "1", "tick": "lite"}

    def test_a_url_that_already_carries_a_query_keeps_it(self):
        agent = Agent(config("wss://x/ws?zones=48,2,300"), Spy())
        assert query_of(agent.socket_url()) == {
            "zones": "48,2,300",
            "chunks": "1",
            "tick": "lite",
        }

    def test_an_option_the_owner_set_by_hand_is_not_overwritten(self):
        agent = Agent(config("ws://x/ws?tick=lite"), Spy())
        assert agent.socket_url().count("tick=lite") == 1

    async def test_a_server_that_does_not_list_the_feature_is_not_asked_for_it(self, monkeypatch):
        monkeypatch.setattr(
            agent_module, "fetch_features", lambda base, timeout=5.0: {"ws_zones", "tick_lite"}
        )
        agent = Agent(config(), Spy())
        await agent.probe_features()
        assert query_of(agent.socket_url()) == {"tick": "lite"}

    async def test_an_unreadable_version_endpoint_leaves_the_options_on(self, monkeypatch):
        """Feature detection is an optimisation. If `/api/version` cannot be
        read, the options go out anyway and the server's own refusal is what
        takes them off -- so a blocked probe costs one connection, never the
        pinned snapshot this agent needs in order to stay quiet."""
        monkeypatch.setattr(agent_module, "fetch_features", lambda base, timeout=5.0: None)
        agent = Agent(config(), Spy())
        await agent.probe_features()
        assert query_of(agent.socket_url()) == {"chunks": "1", "tick": "lite"}
        assert agent._probed is False, "an unread probe must be tried again"

    @pytest.mark.parametrize(
        ("code", "left"),
        [
            ("bad_chunks", {"tick": "lite"}),
            ("bad_tick", {"chunks": "1"}),
            ("unknown_param", {}),
            ("too_long", {}),
        ],
    )
    def test_an_option_the_server_refuses_is_never_sent_again(self, code, left):
        agent = Agent(config(), Spy())
        agent.handle({"type": "error", "code": code, "reason": "..."})
        assert query_of(agent.socket_url()) == left

    def test_a_refusal_it_does_not_understand_changes_nothing(self):
        agent = Agent(config(), Spy())
        agent.handle({"type": "error", "code": "bad_zones", "reason": "..."})
        assert query_of(agent.socket_url()) == {"chunks": "1", "tick": "lite"}


class TestTheSnapshotIsHistoryOnlyWhenItIsComplete:
    def test_a_chunked_snapshot_is_one_snapshot(self):
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle(
            {
                "type": "snapshot",
                "server_time": "2026-12-20T12:00:00Z",
                "events": [quake(id=f"e:{i}", severity="extreme") for i in range(40)],
                "more": 80,
            }
        )
        assert agent._history_loaded is False, "the snapshot is not over"
        agent.handle(
            {
                "type": "snapshot_more",
                "events": [quake(id=f"e:{i}", severity="extreme") for i in range(40, 80)],
                "remaining": 40,
            }
        )
        assert agent._history_loaded is False
        agent.handle(
            {
                "type": "snapshot_more",
                "events": [quake(id=f"e:{i}", severity="extreme") for i in range(80, 120)],
                "remaining": 0,
            }
        )
        assert agent._history_loaded is True
        assert spy.calls == [], "120 events of history rang"
        assert len(agent._judged) == 120

    def test_a_connection_lost_mid_snapshot_does_not_leave_half_a_history(self):
        """If the link dies between two chunks, what arrived is remembered and
        the NEXT snapshot is history again. A half-read backlog treated as
        complete would ring for the half it never saw."""
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [quake(id="e:1")], "more": 40})
        assert agent._history_loaded is False
        agent.handle({"type": "snapshot", "events": [quake(id="e:2")], "more": 0})
        assert agent._history_loaded is True
        assert spy.calls == []

    def test_a_reconnect_chunk_is_judged_like_the_snapshot_it_continues(self):
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": "2026-12-20T12:00:00Z"})
        agent.handle(
            {
                "type": "snapshot",
                "server_time": "2026-12-20T12:00:00Z",
                "events": [],
                "more": 1,
            }
        )
        agent.handle(
            {
                "type": "snapshot_more",
                "server_time": "2026-12-20T12:00:00Z",
                "events": [quake(id="usgs:new", time="2026-12-20T11:59:30Z")],
                "remaining": 0,
            }
        )
        assert len(spy.calls) == 1, "an event that landed during the outage was swallowed"


class TestWhyThePinMatters:
    """`compose(..., pin=chunked)`: without `chunks=1` the snapshot is the
    latest N events, full stop. A running severe alert older than that cut is
    simply absent, and its first revision arrives at a client that has never
    heard of it."""

    def test_an_event_missing_from_the_snapshot_rings_on_its_first_revision(self):
        spy = Spy()
        agent = Agent(config(), spy)
        # the unpinned snapshot: the old red cyclone is NOT in it
        agent.handle(
            {
                "type": "snapshot",
                "server_time": "2026-12-20T12:00:00Z",
                "events": [quake(id=f"filler:{i}") for i in range(5)],
            }
        )
        agent.handle(
            {
                "type": "update",
                "server_time": "2026-12-20T12:00:00Z",
                "event": quake(id="gdacs:TC_old", kind="cyclone", severity="extreme"),
                "escalated": False,
            }
        )
        assert len(spy.calls) == 1, "this is the bug: a three-day-old alert as brand new"

    def test_the_pinned_snapshot_has_it_and_the_revision_is_silent(self):
        spy = Spy()
        agent = Agent(config(), spy)
        old = quake(id="gdacs:TC_old", kind="cyclone", severity="extreme")
        agent.handle(
            {
                "type": "snapshot",
                "server_time": "2026-12-20T12:00:00Z",
                "events": [*[quake(id=f"filler:{i}") for i in range(5)], old],
                "more": 0,
            }
        )
        agent.handle(
            {
                "type": "update",
                "server_time": "2026-12-20T12:00:00Z",
                "event": old,
                "escalated": False,
            }
        )
        assert spy.calls == []


class TestTheWatchdogAgainstARealSocket:
    """The measured failure: `recv()` returns a COMPLETE frame, so the whole
    snapshot is weighed against the silence watchdog in one go. Here the
    watchdog is shortened and the transfer slowed to the same ratio -- the
    agent must survive the chunked delivery and must NOT survive the single
    frame, which is exactly what production does at 381 KB on a slow link."""

    async def test_a_slow_snapshot_in_chunks_arrives(self, monkeypatch):
        monkeypatch.setattr(agent_module, "SILENCE_TIMEOUT_S", 0.3)
        events = [quake(id=f"e:{i}") for i in range(120)]

        async def handler(ws):
            await ws.send(json.dumps({"type": "snapshot", "events": events[:40], "more": 80}))
            for start in (40, 80):
                await asyncio.sleep(0.2)
                await ws.send(
                    json.dumps(
                        {
                            "type": "snapshot_more",
                            "events": events[start : start + 40],
                            "remaining": 80 - start,
                        }
                    )
                )
            await ws.wait_closed()

        async with serving(handler) as url:
            agent = Agent(config(url), Spy())
            task = asyncio.create_task(agent.run_once())
            async with asyncio.timeout(10):
                while not agent._history_loaded and not task.done():
                    await asyncio.sleep(0.02)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert agent._history_loaded, "the agent never finished its first snapshot"
        assert len(agent._judged) == 120

    async def test_the_same_snapshot_in_one_frame_times_out(self, monkeypatch):
        """The control. This is the bug, reproduced: one big frame, a client
        that closes a connection which was working, and a loop that never
        converges -- an agent that protects nobody while announcing
        nothing."""
        monkeypatch.setattr(agent_module, "SILENCE_TIMEOUT_S", 0.3)

        async def handler(ws):
            # the frame is still being written when the watchdog fires
            with contextlib.suppress(websockets.WebSocketException):
                await asyncio.sleep(0.6)
                await ws.send(json.dumps({"type": "snapshot", "events": [quake()]}))

        async with serving(handler) as url:
            agent = Agent(config(url), Spy())
            async with asyncio.timeout(5):
                with pytest.raises(TimeoutError):
                    await agent.run_once()
        assert agent._history_loaded is False


class TestTheConnectionItself:
    async def test_a_handshake_that_never_completes_is_abandoned(self, monkeypatch):
        """A captive portal or a proxy holding the upgrade: the silence
        watchdog only guards a socket believed connected, so this one hung
        with nothing firing at all."""
        monkeypatch.setattr(agent_module, "CONNECT_TIMEOUT_S", 0.3)

        async def swallow(reader, writer):
            # accept the TCP connection, answer nothing, and end when the
            # client gives up -- a proxy holding the upgrade
            with contextlib.suppress(OSError):
                await reader.read()
            writer.close()

        server = await asyncio.start_server(swallow, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        agent = Agent(config(f"ws://127.0.0.1:{port}/ws"), Spy())
        try:
            async with asyncio.timeout(5):
                with pytest.raises((TimeoutError, OSError, websockets.WebSocketException)):
                    await agent.run_once()
        finally:
            server.close()
        assert agent.connected is False

    async def test_a_server_at_its_quota_closes_1013_and_is_given_room(self):
        """1013 is the contract's "try again later". The snapshot arrives
        first, so `delivered` is set, and resetting the backoff to one second
        on that would be hammering a server that just said it is full."""

        async def handler(ws):
            await ws.send(json.dumps({"type": "snapshot", "events": []}))
            await ws.close(code=1013, reason="too_many_connections")

        async with serving(handler) as url:
            agent = Agent(config(url), Spy())
            async with asyncio.timeout(5):
                with pytest.raises(websockets.ConnectionClosed):
                    await agent.run_once()
        assert agent.delivered is True
        assert agent.busy is True

    async def test_the_busy_close_does_not_reset_the_backoff(self, monkeypatch):
        slept: list[float] = []
        agent = Agent(config("ws://x/ws"), Spy())

        async def run_once() -> None:
            agent.delivered = True
            agent.busy = True
            raise websockets.ConnectionClosedError(None, None)

        async def sleep(delay: float) -> None:
            slept.append(delay)
            if len(slept) >= 3:
                raise asyncio.CancelledError

        monkeypatch.setattr(agent, "run_once", run_once)
        monkeypatch.setattr(agent_module.asyncio, "sleep", sleep)
        with pytest.raises(asyncio.CancelledError):
            await agent.run_forever()
        assert slept == [15.0, 15.0, 15.0]
