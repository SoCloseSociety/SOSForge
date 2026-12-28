"""`/ws?tick=idle`: the socket of a phone in a pocket.

Measured on the owner's phone, 2026-12-28: 13 516 packets in, 13 506 out in
3 h 49, about one a second, the mobile radio active 73 % of the time. The
light tick was small, but it was still a tick every second, and any packet
keeps a radio awake for several seconds. An idle client is sent alerts at once
and a rare beat, nothing else.
"""

from __future__ import annotations

import asyncio
import json
import socket
from collections import Counter

import pytest
import uvicorn
import websockets
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import main
from app.hub import DEFERRABLE_FIELDS, Client, Hub
from app.models.event import Event, Severity
from app.scope import Scope, Zone
from app.ws_protocol import IdleAwareProtocol, is_idle
from tests.conftest import SAPPORO, TOKYO, make_event

HOME = Scope(zones=(Zone(*TOKYO, 300),))


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def drain(client: Client) -> list[dict]:
    out = []
    while not client.queue.empty():
        out.append(json.loads(client.queue.get_nowait()))
    return out


def message(event: Event, kind: str = "event", **flags) -> dict:
    return {
        "type": kind,
        "event": event.public(),
        "primary": True,
        "breaking": False,
        "escalated": False,
        **flags,
    }


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def hub(clock) -> Hub:
    return Hub(clock=clock)


async def seconds(hub: Hub, clock: Clock, n: int) -> None:
    """What `heartbeat` does, once a simulated second."""
    for _ in range(n):
        clock.now += 1
        tick = {**main.tick_message(), "sources": []}
        light = main.lite_tick(tick)
        await hub.broadcast(tick, lite=light)
        await hub.beat(light)


class TestAnHourInAPocket:
    async def test_messages_received_in_sixty_simulated_minutes(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        lite = Client("lite", HOME, lite=True)
        await hub.register(idle)
        await hub.register(lite)
        got_idle: list[dict] = []
        got_lite: list[dict] = []
        for _ in range(60):
            await seconds(hub, clock, 60)
            got_idle += drain(idle)
            got_lite += drain(lite)
        assert Counter(m["type"] for m in got_lite) == {"tick": 3600}
        assert Counter(m["type"] for m in got_idle) == {"tick": 30}
        assert {m["beat_s"] for m in got_idle} == {120}
        # the beat is the light tick, plus the promise
        assert list(got_idle[0]) == ["type", "server_time", "stats", "clients", "beat_s"]

    async def test_the_heartbeat_task_itself_beats_and_never_sends_sources(self, monkeypatch, v2):
        hub = Hub()
        monkeypatch.setattr(main, "hub", hub)
        monkeypatch.setattr(main.settings, "heartbeat_seconds", 0.02)
        idle, lite = Client("idle", HOME, idle_beat=0.2), Client("lite", HOME, lite=True)
        await hub.register(idle)
        await hub.register(lite)
        task = asyncio.create_task(main.heartbeat())
        await asyncio.sleep(0.7)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        got = drain(idle)
        assert {m["type"] for m in got} == {"tick"} and 2 <= len(got) <= 4
        assert len(drain(lite)) > 4 * len(got)


class TestAnAlertDoesNotWait:
    async def test_an_event_leaves_in_the_same_second(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        await seconds(hub, clock, 100)
        await hub.broadcast(message(make_event("a", *TOKYO), breaking=True))
        assert [m["type"] for m in drain(idle)] == ["event"]

    async def test_a_message_is_a_proof_of_life_so_the_beat_moves(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        await seconds(hub, clock, 100)
        await hub.broadcast(message(make_event("a", *TOKYO)))
        drain(idle)
        await seconds(hub, clock, 119)
        assert drain(idle) == []
        await seconds(hub, clock, 1)
        assert [m["type"] for m in drain(idle)] == ["tick"]

    async def test_out_of_scope_wakes_nobody(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        await hub.broadcast(message(make_event("far", *SAPPORO), breaking=True))
        assert drain(idle) == []

    @pytest.mark.parametrize(
        "change",
        [
            {"severity": Severity.EXTREME},
            {"tsunami": True},
            {"official_tier": "severe"},
            {"magnitude": 7.9},
            {"depth_km": 3.0},
            {"lat": TOKYO[0] + 0.1},
            {"ongoing": True},
            {"instruction": "Go to high ground"},
            {"place": "elsewhere"},
        ],
    )
    async def test_a_revision_that_can_change_the_decision_leaves_at_once(self, hub, clock, change):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        event = make_event("a", *TOKYO)
        await hub.broadcast(message(event))
        drain(idle)
        await hub.broadcast(message(event.model_copy(update=change), "update"))
        assert [m["type"] for m in drain(idle)] == ["update"]

    async def test_the_servers_own_escalation_is_never_deferred(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        event = make_event("a", *TOKYO)
        await hub.broadcast(message(event))
        drain(idle)
        await hub.broadcast(message(event, "update", escalated=True))
        assert [m["type"] for m in drain(idle)] == ["update"]

    async def test_a_withdrawal_leaves_at_once(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        event = make_event("a", *TOKYO)
        await hub.broadcast(message(event))
        drain(idle)
        await hub.broadcast({"type": "purge", "ids": [event.id], "reason": "cancelled"})
        assert [m["type"] for m in drain(idle)] == ["purge"]


class TestWhatCanWait:
    async def test_a_new_wording_waits_for_the_beat_and_only_the_last_one_is_sent(self, hub, clock):
        idle, lite = (
            Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS),
            Client("lite", HOME, lite=True),
        )
        await hub.register(idle)
        await hub.register(lite)
        event = make_event("a", *TOKYO)
        await hub.broadcast(message(event))
        drain(idle), drain(lite)
        for n in range(5):
            edit = event.model_copy(update={"title": f"wording {n}", "felt_reports": n})
            await hub.broadcast(message(edit, "update"))
        assert drain(idle) == []
        assert len(drain(lite)) == 5, "every other client is unchanged"
        await seconds(hub, clock, 120)
        got = drain(idle)
        assert [m["type"] for m in got] == ["update", "tick"]
        assert got[0]["event"]["title"] == "wording 4"

    async def test_it_leaves_with_the_next_alert_first(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        a, b = make_event("a", *TOKYO), make_event("b", *TOKYO)
        await hub.broadcast(message(a))
        drain(idle)
        await hub.broadcast(message(a.model_copy(update={"title": "new"}), "update"))
        await hub.broadcast(message(b))
        assert [m["event"]["id"] for m in drain(idle)] == [a.id, b.id]

    async def test_a_waiting_copy_never_overtakes_or_outlives_the_news(self, hub, clock):
        idle = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)
        await hub.register(idle)
        a = make_event("a", *TOKYO)
        await hub.broadcast(message(a))
        drain(idle)
        await hub.broadcast(message(a.model_copy(update={"title": "old"}), "update"))
        await hub.broadcast(
            message(a.model_copy(update={"severity": Severity.EXTREME, "title": "x"}), "update")
        )
        assert [m["event"]["title"] for m in drain(idle)] == ["x"]
        await hub.broadcast(
            message(a.model_copy(update={"severity": Severity.EXTREME, "title": "y"}), "update")
        )
        await hub.broadcast({"type": "purge", "ids": [a.id], "reason": "cancelled"})
        assert [m["type"] for m in drain(idle)] == ["purge"]
        await seconds(hub, clock, 120)
        assert [m["type"] for m in drain(idle)] == ["tick"], "a withdrawn event came back"

    def test_only_known_fields_may_wait(self):
        """A typo in the list would silently make nothing deferrable; an
        alerting field in it would delay an alert."""
        assert set(Event.model_fields) >= DEFERRABLE_FIELDS
        assert not DEFERRABLE_FIELDS & {
            *("severity", "official_tier", "tsunami", "kind", "lat", "lon", "bbox", "magnitude"),
            *("depth_km", "ongoing", "expires", "time", "country_code", "cluster_id"),
            *("response_type", "instruction", "place", "alert"),
        }


class TestTheParameter:
    @pytest.fixture
    def client(self, v2):
        return TestClient(v2.main.app)

    def test_the_feature_is_announced(self, client):
        assert "tick_idle" in client.get("/api/version").json()["features"]

    @pytest.mark.parametrize(("extra", "beat"), [("", 120), ("&beat=50", 50), ("&beat=600", 600)])
    def test_the_snapshot_states_the_beat(self, client, extra, beat):
        url = f"/ws?zones=35.6,139.6,300&chunks=1&tick=idle{extra}"
        with client.websocket_connect(url) as ws:
            first = ws.receive_json()
        assert first["type"] == "snapshot" and first["beat_s"] == beat

    def test_other_sockets_are_promised_nothing(self, client):
        for query in ("", "?tick=lite"):
            with client.websocket_connect(f"/ws{query}") as ws:
                assert "beat_s" not in ws.receive_json()

    @pytest.mark.parametrize(
        "query",
        ["tick=idle&beat=29", "tick=idle&beat=601", "tick=idle&beat=x", "tick=idle&beat=%C2%B2"]
        + ["tick=idle&beat=", "tick=idle&beat=-60", "tick=lite&beat=60", "beat=60"],
    )
    def test_a_bad_beat_is_refused(self, client, query):
        with client.websocket_connect(f"/ws?{query}") as ws:
            assert ws.receive_json()["code"] == "bad_beat"
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
        assert closed.value.code == 1008

    async def test_a_snapshot_event_counts_as_already_sent(self, v2):
        event = make_event("a", *TOKYO)
        await v2.pipeline.emit(event)
        client = Client("idle", HOME, idle_beat=main.IDLE_BEAT_SECONDS)

        class Sink:
            async def send_text(self, text: str) -> None: ...

        await main.send_snapshot(Sink(), client, HOME, True)
        edit = event.model_copy(update={"title": "reworded"})
        assert client.idle_batch(message(edit, "update")) == []


class TestNoPingOnAnIdleSocket:
    def test_only_the_idle_query_counts(self):
        assert is_idle("/ws?zones=1,2,3&tick=idle&beat=60")
        for path in ("/ws", "/ws?tick=lite", "/ws?x=tick=idle", "/tick=idle"):
            assert not is_idle(path)

    async def test_uvicorn_pings_the_others_and_not_the_idle_one(self, v2):
        """A real server and real sockets: the ping is under the app, where
        no other test can see it, and alone it kept the radio awake."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        config = uvicorn.Config(
            v2.main.app,
            host="127.0.0.1",
            port=port,
            lifespan="off",
            log_config=None,
            ws="app.ws_protocol:IdleAwareProtocol",
            ws_ping_interval=0.1,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.02)
        assert config.ws_protocol_class is IdleAwareProtocol
        pings: Counter[str] = Counter()

        async def listen(name: str) -> None:
            class Counting(websockets.ClientConnection):
                def process_event(self, event) -> None:
                    if getattr(event, "opcode", None) == websockets.frames.Opcode.PING:
                        pings[name] += 1
                    super().process_event(event)

            async with websockets.connect(
                f"ws://127.0.0.1:{port}/ws?tick={name}",
                create_connection=Counting,
                ping_interval=None,
            ):
                await asyncio.sleep(1.0)

        try:
            await asyncio.gather(listen("idle"), listen("lite"))
        finally:
            server.should_exit = True
            await task
        assert pings["lite"] >= 5
        assert pings["idle"] == 0

    def test_the_image_serves_with_it(self):
        from tests.test_audit6_deploy import DOCKERFILE

        assert '"--ws", "app.ws_protocol:IdleAwareProtocol"' in DOCKERFILE.read_text()
