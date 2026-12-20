"""Rules 5 and 6: what counts as news, and what never alarms at all.

The agent had NEITHER. It never read `time`, `expires`, `ongoing` or the
server's `breaking` flag, and `escalated` was consulted only for an `update`:
a `type: "event"` went straight to the verdict. The server deliberately marks
a backfilled event NOT breaking (`backend/app/pipeline.py`, a 900 s window)
precisely so that clients stay quiet, and the web and Android both honour it.

So the first cycle after a source outage, a newly enabled source, or anything
the 3-day horizon carries in arrived as `action: "new"`, `breaking: False` --
a hundred alerts several days old -- and this agent buzzed, up to twelve times
an hour. CLAUDE.md records the matching lesson on the server side: *the first
GDACS cycle would make a hundred alerts several days old flash*. Closed on the
web, open here until now.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sosforge_agent.agent import Agent
from sosforge_agent.config import Config
from sosforge_agent.proximity import is_news, refusal, should_notify

HOME_LAT, HOME_LON = 35.68, 139.77  # Tokyo
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.isoformat()


def ago(seconds: float) -> str:
    return iso(NOW - timedelta(seconds=seconds))


def now_epoch() -> float:
    return NOW.timestamp()


class Spy:
    def __init__(self):
        self.calls: list[tuple[str, str, bool]] = []

    def __call__(self, title, body, urgent=False):
        self.calls.append((title, body, urgent))
        return True


def config(**kw) -> Config:
    base = {"lat": HOME_LAT, "lon": HOME_LON, "label": "home", "url": "wss://x/ws"}
    base.update(kw)
    return Config(**base)


def quake(**kw) -> dict:
    event = {
        "id": "usgs:1",
        "kind": "earthquake",
        "severity": "severe",
        "magnitude": 6.2,
        "depth_km": 20.0,
        "lat": HOME_LAT,
        "lon": HOME_LON,
        "place": "near Tokyo",
        "time": ago(30),
    }
    event.update(kw)
    return event


def live(event: dict, **kw) -> dict:
    """A `type: "event"` message, as the server sends one: `breaking` is the
    server's own verdict on whether this is news."""
    message = {"type": "event", "event": event, "primary": True, "breaking": False}
    message.update(kw)
    message.setdefault("server_time", iso(NOW))
    return message


class TestRule5WhatCountsAsNews:
    def test_a_three_day_old_backfill_announced_as_new_stays_silent(self):
        """The one that mattered: a source comes back after an outage and
        replays three days of alerts as `action: "new"`. Each is a `type:
        "event"` with `breaking: False`, and each used to buzz."""
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        for index in range(40):
            agent.handle(live(quake(id=f"gdacs:{index}", time=ago(3 * 86400))))
        assert spy.calls == []

    def test_the_servers_breaking_flag_is_honoured(self):
        """Same event, same age, one difference: the server calls it
        breaking. The server is the only one that knows its own window."""
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        assert agent.handle(live(quake(time=ago(3 * 86400)), breaking=True)) is True
        assert len(spy.calls) == 1

    def test_a_fresh_event_is_news_even_without_the_flag(self):
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        assert agent.handle(live(quake(time=ago(30)))) is True

    @pytest.mark.parametrize(("age", "expected"), [(0, True), (3599, True), (3601, False)])
    def test_the_cut_is_one_hour(self, age: float, expected: bool):
        assert is_news(quake(time=ago(age)), now_epoch()) is expected

    def test_a_warning_published_before_its_onset_is_news(self):
        """A future `time` is the whole point of a warning: the age clamps to
        0. Reading it as a negative age -- or trusting `breaking`, which the
        server computes as `0 <= age <= 900` and so says False here -- would
        silence exactly the advance notice the feature exists for."""
        tomorrow = quake(kind="storm", severity="severe", time=iso(NOW + timedelta(hours=18)))
        assert is_news(tomorrow, now_epoch()) is True

    def test_a_running_alert_is_news_whatever_its_age(self):
        """Rule 5 keeps `ongoing`, and it is not an oversight: a cyclone
        formed four days ago and bearing down now is the single event this
        product exists for. Its `time` is when it formed."""
        storm = quake(kind="cyclone", severity="severe", time=ago(4 * 86400), ongoing=True)
        assert is_news(storm, now_epoch()) is True

    def test_an_escalation_is_news_however_old_the_event(self):
        old = quake(time=ago(5 * 86400))
        assert is_news(old, now_epoch()) is False
        assert is_news(old, now_epoch(), escalated=True) is True

    def test_an_event_with_no_readable_time_is_news(self):
        """A missing or broken timestamp is a bug in whatever produced it,
        not evidence that the event is old. The failure mode this agent must
        not have is silence."""
        assert is_news({"id": "x"}, now_epoch()) is True
        assert is_news(quake(time="not a date"), now_epoch()) is True

    def test_the_age_is_read_on_the_server_clock(self):
        """A laptop whose clock is a day out must not decide that every alert
        is a day old. The skew comes from every message that carries
        `server_time`."""
        spy = Spy()
        agent = Agent(config(), spy)
        # the machine believes it is a day later than the server does
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        skewed = agent.server_now()
        assert abs(skewed - now_epoch()) < 5
        assert agent.handle(live(quake(time=ago(60)))) is True


class TestRule6WhatNeverAlarms:
    def test_an_expired_warning_is_refused(self):
        over = quake(kind="storm", severity="severe", expires=ago(600))
        assert refusal(over, now_epoch()) == "Ended"
        assert not should_notify(over, HOME_LAT, HOME_LON, now=now_epoch()).notify

    def test_a_warning_that_has_not_expired_yet_is_not(self):
        running = quake(kind="storm", severity="severe", expires=iso(NOW + timedelta(hours=6)))
        assert refusal(running, now_epoch()) is None

    def test_an_allclear_is_refused(self):
        """CAP `responseType: AllClear` means the issuer lifted the warning.
        Meteoalarm publishes the lift as a new message at level 1 green."""
        lifted = quake(kind="flood", severity="severe", response_type="AllClear")
        assert refusal(lifted, now_epoch()) == "Lifted"
        assert not should_notify(lifted, HOME_LAT, HOME_LON, now=now_epoch()).notify

    @pytest.mark.parametrize("status", ["Test", "Exercise", "Draft", "System", "exercise"])
    def test_a_cap_test_message_is_refused(self, status: str):
        assert refusal(quake(status=status), now_epoch()) == "Test"

    @pytest.mark.parametrize("flag", ["is_training", "is_cancel"])
    def test_a_jma_drill_or_cancellation_is_refused(self, flag: str):
        assert refusal(quake(**{flag: True}), now_epoch()) == "Cancelled"

    @pytest.mark.parametrize(
        "marker",
        [
            {"source": "drill"},
            {"id": "drill:05-relocated-out"},
            {"title": "[DRILL] M7.4 near Tokyo"},
        ],
    )
    def test_a_drill_from_a_production_feed_is_refused(self, marker: dict):
        """`tools/drill.py` serves its fire drills on loopback only, by
        construction. A drill-marked event arriving from production is a
        mistake in the topology, which is the one thing a topological
        protection cannot survive."""
        assert refusal(quake(**marker), now_epoch()) == "Drill"

    def test_a_drill_on_a_loopback_feed_is_accepted(self):
        """...and the harness keeps working: `tools/drill.py` is the only
        end-to-end notification test this product has."""
        spy = Spy()
        agent = Agent(config(url="ws://127.0.0.1:8334/ws"), spy)
        assert agent.accept_drills is True
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        assert agent.handle(live(quake(source="drill", id="drill:1"))) is True

    def test_production_refuses_the_same_drill(self):
        spy = Spy()
        agent = Agent(config(url="wss://sosforge.soclose.co/ws"), spy)
        assert agent.accept_drills is False
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        assert agent.handle(live(quake(source="drill", id="drill:1"))) is False
        assert spy.calls == []

    def test_the_owner_can_say_either_way(self):
        assert Agent(config(url="wss://x/ws", accept_drills=True), Spy()).accept_drills is True
        assert (
            Agent(config(url="ws://127.0.0.1:1/ws", accept_drills=False), Spy()).accept_drills
            is False
        )


class TestAnAlertThatEndsIsAnswered:
    """Rule 6 read on a REVISION of something already announced: the agent had
    rung "take cover", and the lift arrived as an ordinary update it judged on
    distance alone, so nothing was said."""

    def test_an_allclear_update_follows_up_what_was_said(self):
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        agent.handle(live(quake(kind="flood", severity="severe", magnitude=None)))
        assert len(spy.calls) == 1

        agent.handle(
            {
                "type": "update",
                "event": quake(
                    kind="flood", severity="severe", magnitude=None, response_type="AllClear"
                ),
                "server_time": iso(NOW),
            }
        )
        assert spy.calls[-1][0].startswith("Lifted")
        assert spy.calls[-1][2] is False, "good news never carries the alarm sound"

    def test_an_expiry_update_follows_up_once(self):
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        agent.handle(live(quake(kind="storm", severity="severe", magnitude=None)))
        over = quake(kind="storm", severity="severe", magnitude=None, expires=ago(10))
        for _ in range(4):
            agent.handle({"type": "update", "event": over, "server_time": iso(NOW)})
        assert [title.split(" -- ")[0] for title, *_ in spy.calls] == ["⛈️ Storm", "Ended"]
        assert spy.calls[-1][0].endswith("⛈️ Storm -- SEVERE"), "the follow-up names what it ends"

    def test_the_ordinary_ageing_of_an_alert_is_not_a_downgrade(self):
        """The trap in splitting the verdict: a revision is judged on WHERE
        it is and HOW BAD it is, never on recency. Judged on recency too, an
        alert whose only change is that it got an hour older would be
        announced as "Downgraded"."""
        spy = Spy()
        agent = Agent(config(), spy)
        agent.handle({"type": "snapshot", "events": [], "server_time": iso(NOW)})
        agent.handle(live(quake()))
        agent.handle(
            {
                "type": "update",
                "event": quake(time=ago(7200)),
                "escalated": False,
                "server_time": iso(NOW),
            }
        )
        assert len(spy.calls) == 1
