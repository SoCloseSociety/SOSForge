"""Rules 11 and 12: what the agent remembers, and what it is allowed to
forget.

`_judged` was a plain dict that nothing ever removed from. A laptop left
running keeps a process alive for months and the feed delivers a few thousand
events a day: that is a leak, and the only bound in the file (`NOTIFIED_MAX`)
covered the other map.

The bound has to evict by **event time**, not by insertion order. A swarm of
two thousand small quakes arriving after a running red warning must not be
what pushes that warning out of memory -- insertion order is exactly what
would have done it, and a still-running alert that falls out of memory rings
again as new.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sosforge_agent.agent import PRUNE_SECONDS, Agent, TimedMemory
from sosforge_agent.alert_rules import (
    MEMORY_ALARMED_MAX,
    MEMORY_RETIRED_MAX,
    MEMORY_SEEN_MAX,
)
from sosforge_agent.config import Config

HOME_LAT, HOME_LON = 35.68, 139.77
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def iso(seconds_ago: float) -> str:
    return (NOW - timedelta(seconds=seconds_ago)).isoformat()


class Spy:
    def __init__(self):
        self.calls: list[tuple[str, str, bool]] = []

    def __call__(self, title, body, urgent=False):
        self.calls.append((title, body, urgent))
        return True


def agent_at_home(**kw) -> tuple[Agent, Spy]:
    spy = Spy()
    agent = Agent(
        Config(lat=HOME_LAT, lon=HOME_LON, url="wss://x/ws", **kw),
        spy,
    )
    agent.handle({"type": "snapshot", "events": [], "server_time": iso(0)})
    return agent, spy


def quake(index: int, *, seconds_ago: float = 30, **kw) -> dict:
    event = {
        "id": f"usgs:{index}",
        "kind": "earthquake",
        "severity": "minor",
        "magnitude": 3.0,
        "lat": HOME_LAT,
        "lon": HOME_LON,
        "place": "near Tokyo",
        "time": iso(seconds_ago),
    }
    event.update(kw)
    return event


class TestTheBoundItself:
    def test_it_evicts_by_event_time_not_insertion_order(self):
        memory = TimedMemory(max_entries=3)
        memory.put("running-warning", "kept", when=1000.0)
        for index in range(10):
            memory.put(f"swarm:{index}", "small", when=100.0 + index)
        assert "running-warning" in memory, "the newest EVENT was evicted by the newest insert"
        assert len(memory) == 3

    def test_the_oldest_event_is_the_first_to_go(self):
        memory = TimedMemory(max_entries=2)
        memory.put("old", 1, when=1.0)
        memory.put("middle", 2, when=2.0)
        memory.put("new", 3, when=3.0)
        assert "old" not in memory
        assert sorted(memory.ids()) == ["middle", "new"]

    def test_the_sweep_drops_what_is_older_than_the_window(self):
        memory = TimedMemory(max_entries=100)
        memory.put("ancient", 1, when=0.0)
        memory.put("recent", 1, when=PRUNE_SECONDS)
        assert memory.sweep(now=PRUNE_SECONDS + 10) == 1
        assert memory.ids() == ["recent"]

    def test_the_sweep_never_forgets_what_was_said(self):
        """A still-running alert must not fall out of memory and ring again.
        Anything the agent spoke about is kept whatever its age."""
        memory = TimedMemory(max_entries=100)
        memory.put("announced", 1, when=0.0)
        memory.put("merely-seen", 1, when=0.0)
        assert memory.sweep(now=PRUNE_SECONDS * 2, keep=["announced"]) == 1
        assert memory.ids() == ["announced"]


class TestTheAgentsMemories:
    def test_judging_thousands_of_events_does_not_grow_without_limit(self):
        agent, spy = agent_at_home()
        for index in range(MEMORY_SEEN_MAX + 500):
            agent.handle({"type": "event", "event": quake(index), "server_time": iso(0)})
        assert len(agent._judged) == MEMORY_SEEN_MAX
        assert spy.calls == [], "none of them was worth saying"

    def test_a_running_alert_survives_a_swarm_that_overflows_the_memory(self):
        """The reason the eviction reads event time. The red warning is the
        OLDEST insertion and the NEWEST event."""
        agent, spy = agent_at_home()
        running = quake(
            0,
            id="gdacs:TC_running",
            kind="cyclone",
            severity="extreme",
            magnitude=None,
            ongoing=True,
            seconds_ago=0,
        )
        agent.handle({"type": "event", "event": running, "server_time": iso(0)})
        assert len(spy.calls) == 1
        for index in range(MEMORY_SEEN_MAX + 200):
            agent.handle(
                {"type": "event", "event": quake(index, seconds_ago=600), "server_time": iso(0)}
            )
        assert "gdacs:TC_running" in agent._judged
        # ...and the next revision of it is still a revision
        agent.handle(
            {"type": "update", "event": running, "escalated": False, "server_time": iso(0)}
        )
        assert len(spy.calls) == 1

    def test_what_was_announced_is_bounded_too(self):
        agent, _spy = agent_at_home(max_per_hour=10**6)
        for index in range(MEMORY_ALARMED_MAX + 50):
            agent.handle(
                {
                    "type": "event",
                    "event": quake(index, severity="severe", magnitude=6.0),
                    "server_time": iso(0),
                }
            )
        assert len(agent._notified) == MEMORY_ALARMED_MAX

    def test_retired_ids_are_bounded(self):
        agent, _ = agent_at_home()
        agent.handle(
            {
                "type": "purge",
                "ids": [f"usgs:{i}" for i in range(MEMORY_RETIRED_MAX + 100)],
                "reason": "stale",
                "server_time": iso(0),
            }
        )
        assert len(agent._retired) == MEMORY_RETIRED_MAX

    def test_the_sweep_runs_on_the_tick(self):
        agent, _ = agent_at_home()
        agent.handle({"type": "event", "event": quake(1, seconds_ago=8 * 86400)})
        agent.handle({"type": "event", "event": quake(2, seconds_ago=60)})
        assert len(agent._judged) == 2
        agent.handle({"type": "tick", "server_time": iso(0)})
        assert agent._judged.ids() == ["usgs:2"]

    def test_it_does_not_run_on_every_tick(self):
        """The feed ticks once a second. Nothing ages meaningfully in a
        minute, and sorting the memory 86 400 times a day for nothing is the
        kind of cost this agent is measured on."""
        agent, _ = agent_at_home()
        agent.handle({"type": "tick", "server_time": iso(0)})
        swept = agent._last_sweep
        agent.handle({"type": "event", "event": quake(1, seconds_ago=8 * 86400)})
        for second in range(1, 30):
            agent.handle({"type": "tick", "server_time": iso(-second)})
        assert agent._last_sweep == swept
        assert len(agent._judged) == 1, "it swept again inside the minute"
        agent.handle({"type": "tick", "server_time": iso(-120)})
        assert len(agent._judged) == 0


class TestRule11APurgeIsNotAnErasure:
    def test_the_jma_tsunami_pattern_rings_once(self):
        """Measured on the real feed (CLAUDE.md): the JMA tsunami list keeps
        an event for weeks, our own 12 h ceiling purges it, and the next poll
        five minutes later puts it back. Every cycle used to produce one
        "Ended" follow-up AND one fresh advisory."""
        agent, spy = agent_at_home()
        advisory = quake(
            0,
            id="jma_tsunami:2026-09-30",
            kind="tsunami",
            severity="severe",
            magnitude=None,
            place="若干の海面変動",
        )
        for _ in range(12):  # an hour of five-minute polls
            agent.handle({"type": "event", "event": advisory, "server_time": iso(0)})
            agent.handle(
                {
                    "type": "purge",
                    "ids": ["jma_tsunami:2026-09-30"],
                    "reason": "stale",
                    "server_time": iso(0),
                }
            )
        assert [title.split(" -- ")[0] for title, *_ in spy.calls] == ["🌊 Tsunami", "Ended"]

    def test_a_purge_of_something_never_announced_still_retires_it(self):
        agent, spy = agent_at_home()
        agent.handle({"type": "purge", "ids": ["nws:x"], "reason": "cancelled"})
        assert spy.calls == []
        agent.handle(
            {
                "type": "event",
                "event": quake(0, id="nws:x", kind="flood", severity="severe", magnitude=None),
                "server_time": iso(0),
            }
        )
        assert spy.calls == [], "a withdrawn alert re-listed by its source is not news"

    def test_a_retired_id_in_a_reconnect_snapshot_is_silent(self):
        agent, spy = agent_at_home()
        warning = quake(0, id="meteoalarm:FR_1", kind="storm", severity="severe", magnitude=None)
        agent.handle({"type": "event", "event": warning, "server_time": iso(0)})
        agent.handle({"type": "purge", "ids": ["meteoalarm:FR_1"], "reason": "lifted"})
        said = len(spy.calls)
        agent.handle({"type": "snapshot", "events": [warning], "server_time": iso(0)})
        assert len(spy.calls) == said
