"""Round 3, lane B2: the alerting table and the server rules it governs.

The table (`app/alert_rules.py`) is the source of truth for four surfaces, so
what is asserted here is the table ITSELF and the server's agreement with it
-- not a second copy of the arithmetic. The clients' own contract tests read
the committed JSON.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app import alert_rules as rules
from app.dedupe import Deduper
from app.models.event import Event, Kind, Severity
from app.pipeline import Pipeline
from app.store.ring import EventStore

JSON_PATH = Path(__file__).resolve().parents[1] / "app" / "data" / "alert-rules.json"


def quake(event_id: str, **kw) -> Event:
    base = {
        "id": event_id,
        "source": event_id.split(":")[0],
        "source_id": event_id.split(":")[-1],
        "kind": Kind.EARTHQUAKE,
        "time": datetime.now(UTC),
        "magnitude": 5.0,
        "place": "somewhere",
    }
    base.update(kw)
    return Event(**base)


# ------------------------------------------------------------------ the table


class TestTheTable:
    def test_the_committed_json_is_what_the_module_generates(self):
        """`make alert-rules` is the only way that file changes. A hand edit
        of the vendored copy would make four surfaces agree with each other
        and disagree with the server."""
        assert JSON_PATH.exists(), "run: cd backend && .venv/bin/python -m app.alert_rules"
        assert JSON_PATH.read_text(encoding="utf-8") == rules.table_json()

    def test_the_ladder_cannot_drift_from_the_severity_enum(self):
        assert list(rules.SEVERITIES) == [s.value for s in Severity]
        assert rules.RANKS == {"info": 0, "minor": 1, "moderate": 2, "severe": 3, "extreme": 4}

    def test_every_published_felt_checkpoint_is_what_the_formula_returns(self):
        """The checkpoints travel in the JSON so a client can verify its own
        port without the matrix: they must not be prose."""
        table = json.loads(rules.table_json())
        for case in table["reach"]["felt_radius"]["checkpoints"]:
            got = rules.felt_radius_km(case["magnitude"], case["depth_km"])
            assert round(got, 1) == case["km"], case

    def test_the_three_divergences_the_spec_names_are_closed(self):
        # a M7.8 at 500 km: the phone's flat 300 km said nothing
        assert rules.reach_km(300.0, "earthquake", 7.8, 10.0) >= 500.0
        # an already EXTREME quake that gains its tsunami flag
        assert rules.escalated("extreme", True, "extreme", False) is True
        # ... and one that does not gain it does not re-alarm
        assert rules.escalated("extreme", False, "extreme", False) is False

    def test_the_owners_radius_is_a_floor_and_only_a_local_hazard_caps_it(self):
        """Amendment 1, as corrected. The owner's radius is a FLOOR the hazard
        may raise, and a ceiling cuts it only where the hazard is genuinely
        local. An intermediate version gave every kind a floor as well (flood
        100, heat 150, ...), which WIDENED what alarms for an owner who asked
        for less -- unmeasured, and the opposite of this round's purpose."""
        # the owner cannot raise a ceiling: the next valley is somewhere else
        assert rules.reach_km(300.0, "avalanche") == 30.0
        assert rules.reach_km(1000.0, "avalanche") == 30.0
        assert rules.reach_km(1000.0, "landslide") == 60.0
        # ... and cannot lower a hazard reach: the wave does not care what
        # they asked for
        assert rules.reach_km(50.0, "tsunami") == 1000.0
        assert rules.reach_km(50.0, "volcano") == 300.0
        assert rules.reach_km(50.0, "cyclone") == 500.0
        # everything else is the owner's radius alone, in BOTH directions:
        # no invented floor may widen what they asked to narrow
        assert rules.reach_km(50.0, "flood") == 50.0
        assert rules.reach_km(50.0, "heat") == 50.0
        assert rules.reach_km(50.0, "storm") == 50.0
        assert rules.reach_km(50.0, "other") == 50.0
        assert rules.reach_km(50.0, "space_weather") == 50.0
        assert rules.reach_km(600.0, "volcano") == 600.0
        assert rules.reach_km(1000.0, "flood") == 1000.0

    def test_only_the_two_local_kinds_have_a_ceiling(self):
        """A ceiling the owner cannot raise is a strong thing to give a kind.
        Exactly two earned one, and a third appearing without a measurement
        behind it is the failure this test exists to catch."""
        assert set(rules.REACH_CEILING_KM) == {"avalanche", "landslide"}
        assert math.isinf(rules.DEFAULT_REACH_CEILING_KM)
        for kind in ("flood", "heat", "volcano", "storm", "cyclone", "other", "wildfire"):
            assert math.isinf(rules.reach_ceiling_km(kind))
            # ... and an absurd radius is honoured rather than clipped
            assert rules.reach_km(9000.0, kind) == 9000.0

    def test_a_quake_takes_the_owner_out_of_the_decision_only_upwards(self):
        """The felt radius is a floor like any other hazard reach: it carries
        an M7 to 1188 km for someone who asked for 50, and it does not shrink
        the 300 km an owner asked for down to an M3's 26 km."""
        assert round(rules.hazard_reach_km("earthquake", 3.0, 10.0), 1) == 26.0
        assert rules.reach_km(300.0, "earthquake", 3.0, 10.0) == 300.0
        assert round(rules.reach_km(50.0, "earthquake", 7.0, 10.0), 1) == 1188.1
        assert round(rules.reach_km(10.0, "earthquake", 5.0), 1) == 175.8

    def test_a_tsunami_flagged_quake_keeps_the_wider_of_the_two_rows(self):
        """The table's rows are not exclusive. An M9 whose tsunami flag cut
        its reach from 2000 km to 1000 km would be the table read
        backwards."""
        assert rules.hazard_reach_km("earthquake", 9.0, 10.0, tsunami=True) == 2000.0
        assert rules.hazard_reach_km("earthquake", 4.0, 10.0, tsunami=True) == 1000.0
        assert rules.reach_km(50.0, "earthquake", 4.0, 10.0, tsunami=True) == 1000.0

    def test_the_tsunami_flag_on_a_big_quake_never_narrows_its_reach(self):
        """Amendment 3. Lane N found the agent returning the 1000 km wave
        figure FIRST, so an M7.8 that gained a tsunami flag shrank from 2000 km
        to 1000 km and stopped reaching people it had already reached. The
        figure is a floor, so the reach only ever grows."""
        plain = rules.reach_km(300.0, "earthquake", 7.8, 10.0)
        flagged = rules.reach_km(300.0, "earthquake", 7.8, 10.0, tsunami=True)
        assert plain == 2000.0
        assert flagged == plain
        # and the owner's radius cannot pull it down either
        assert rules.reach_km(50.0, "earthquake", 7.8, 10.0, tsunami=True) == 2000.0
        # a ceiling must not survive the flag: a submarine landslide that
        # makes a wave is not a 60 km event
        assert rules.reach_km(300.0, "landslide") == 60.0
        assert rules.reach_km(300.0, "landslide", tsunami=True) == 1000.0
        # true of every kind, floor and ceiling alike: the flag may only widen
        for kind in (*rules.HAZARD_REACH_KM, *rules.REACH_CEILING_KM, "flood", "heat"):
            assert rules.hazard_reach_km(kind, tsunami=True) >= rules.hazard_reach_km(kind)
            assert rules.reach_ceiling_km(kind, tsunami=True) >= rules.reach_ceiling_km(kind)
            assert rules.reach_km(50.0, kind, tsunami=True) >= rules.reach_km(50.0, kind)

    def test_the_published_matrix_is_what_the_functions_return(self):
        """The clients test their own port against `reach.matrix` rather than
        re-deriving the rule, so a row that drifts from the function would
        certify a wrong port as correct."""
        matrix = {
            (r["kind"], r["place_radius_km"], r["magnitude"], r["depth_km"], r["tsunami"]): r[
                "reach_km"
            ]
            for r in rules.table()["reach"]["matrix"]
        }
        assert len(matrix) == len(rules.REACH_MATRIX)
        for (kind, radius, mag, depth, tsunami), km in matrix.items():
            assert km == round(rules.reach_km(radius, kind, mag, depth, tsunami), 1)
        # every row that was got wrong once, by value
        assert matrix[("avalanche", 1000.0, None, None, False)] == 30.0
        assert matrix[("landslide", 300.0, None, None, False)] == 60.0
        assert matrix[("flood", 50.0, None, None, False)] == 50.0
        assert matrix[("heat", 50.0, None, None, False)] == 50.0
        assert matrix[("volcano", 600.0, None, None, False)] == 600.0
        assert matrix[("earthquake", 300.0, 7.8, None, True)] == 2000.0
        assert matrix[("earthquake", 50.0, 7.8, None, True)] == 2000.0

    def test_the_table_cannot_publish_an_invented_floor(self):
        """The JSON is what three clients port. `reach_min_km` licensed floors
        nobody measured, so the key is gone and its absence is asserted: a
        client that still reads it fails loudly instead of widening quietly."""
        reach = json.loads(rules.table_json())["reach"]
        assert "reach_min_km" not in reach
        assert "reach_max_km" not in reach
        assert reach["formula"] == ("min(max(place.radius_km, hazard_reach_km), reach_ceiling_km)")
        assert reach["reach_ceiling_km"] == {"avalanche": 30.0, "landslide": 60.0}
        assert reach["reach_ceiling_default_km"] is None
        assert reach["hazard_reach_default_km"] == 0.0
        assert reach["hazard_reach_km"]["earthquake"] is None
        for kind in ("flood", "heat", "storm", "other", "air_quality", "wildfire"):
            assert kind not in reach["hazard_reach_km"]

    def test_an_unsized_quake_leaves_the_decision_to_the_owner(self):
        """The felt radius of an unknown magnitude is 0, and a reach invented
        from nothing would widen every unlabelled quake into a continental
        alarm. Physics has fixed nothing, so the owner's radius decides."""
        assert rules.felt_radius_km(None) == 0.0
        assert rules.hazard_reach_km("earthquake", None) == 0.0
        assert rules.reach_km(200.0, "earthquake", None) == 200.0

    def test_a_deep_quake_is_felt_wider(self):
        assert rules.felt_radius_km(6.0, 600.0) > rules.felt_radius_km(6.0, 10.0)

    def test_the_box_wins_over_the_point_and_wraps_the_antimeridian(self):
        # a box straddling 180: Adak (51.88 N, 176.65 W) is inside it
        bbox = (170.0, 50.0, -170.0, 55.0)
        assert rules.distance_km(51.88, -176.65, lat=0.0, lon=0.0, bbox=bbox) == 0.0
        # and the centre of that same box is nowhere near 0,0 either way
        assert rules.distance_km(51.88, -176.65, lat=0.0, lon=0.0) > 5000.0

    def test_a_positionless_event_has_no_distance(self):
        assert rules.distance_km(48.85, 2.35) is None

    def test_the_per_kind_floors_are_the_spec_table(self):
        assert rules.severity_floor("landslide") == rules.RANKS["moderate"]
        assert rules.severity_floor("drought") == rules.RANKS["extreme"]
        assert rules.severity_floor("flood") == rules.RANKS["severe"]
        # a kind nobody has declared yet never arrives alarming at `info`
        assert rules.severity_floor("meteorite") == rules.DEFAULT_SEVERITY_FLOOR
        assert rules.passes_floor("drought", "moderate") is False
        assert rules.passes_floor("landslide", "moderate") is True

    def test_the_floor_reads_the_issuers_tier_where_there_is_one(self):
        """Amendment 2, and the serious one. An orange Meteoalarm warning
        normalizes to `moderate`; the floor for `storm` is `severe`; so no
        orange European warning could alarm anywhere, and orange is the tier
        most of Europe spends most of its severe weather in."""
        # the Met Office called it a warning, so it clears a severe floor
        assert rules.passes_floor("storm", "moderate", official_tier="severe") is True
        # the NWS called it an advisory, so it does not -- which is the noise
        # the floor was built to stop, and it is still stopped
        assert rules.passes_floor("storm", "moderate", official_tier="minor") is False
        assert rules.passes_floor("flood", "moderate", official_tier="moderate") is False
        # no issuer tier: our normalized severity, exactly as before
        assert rules.passes_floor("storm", "moderate") is False
        assert rules.passes_floor("storm", "severe") is True
        # the colour on screen is not touched by any of this
        table = json.loads(rules.table_json())["severity_floor"]
        assert table["official_tier_never_changes_the_colour_on_screen"] is True
        assert table["official_tier"]["meteoalarm"]["orange"] == "severe"
        assert table["official_tier"]["nws"]["advisory"] == "minor"

    def test_country_wide_ships_off_and_the_table_says_why(self):
        """Measured, not guessed: see the module. A measurement that is not
        written next to the value it decided is a measurement nobody can
        re-run."""
        assert rules.COUNTRY_WIDE_DEFAULT is False
        measured = json.loads(rules.table_json())["country_wide"]["measured"]
        assert "Bering" in measured and "events-2026-10-26.jsonl" in measured
        # off by default, and it is the PLACE that turns it on
        assert rules.country_wide_alarms("FR", ["FR"], "severe", "flood") is False
        assert rules.country_wide_alarms("FR", ["FR"], "severe", "flood", enabled=True) is True
        # ... and the gate still applies when it is on
        assert rules.country_wide_alarms("FR", ["FR"], "moderate", "flood", enabled=True) is False
        assert rules.country_wide_alarms("US", ["FR"], "extreme", "flood", enabled=True) is False

    def test_the_age_clamp_is_a_lower_bound_only(self):
        assert rules.clamp_age_seconds(-7200.0) == 0.0
        assert rules.clamp_age_seconds(259200.0) == 259200.0
        assert rules.clamp_age_seconds(None) is None
        # a warning published before its onset is news
        assert rules.is_news(-7200.0) is True
        # a three-day-old backfilled alert is not, unless it is still running
        assert rules.is_news(259200.0) is False
        assert rules.is_news(259200.0, ongoing=True) is True

    def test_refusals_name_their_reason(self):
        assert rules.refused(expires_in_seconds=-1.0) == "expired"
        assert rules.refused(expires_in_seconds=1.0) is None
        assert rules.refused(response_type="AllClear") == "all_clear"
        assert rules.refused(source="drill") == "drill"
        assert rules.refused(title="[DRILL] tsunami") == "drill"
        assert rules.refused(cap_status="Exercise") == "cap_status"
        assert rules.refused(is_training=True) == "training"
        assert rules.refused(is_cancel=True) == "cancelled"
        assert rules.refused(title="Tsunami advisory") is None

    def test_an_extreme_is_never_coalesced_and_never_held(self):
        assert rules.coalesces(99, "severe") is True
        assert rules.coalesces(99, "extreme") is False
        assert rules.held_by_quiet_hours(True, "severe", enabled=True) is True
        assert rules.held_by_quiet_hours(True, "extreme", enabled=True) is False
        assert rules.held_by_quiet_hours(True, "severe") is False  # opt-in

    def test_a_fall_and_a_climb_back_is_not_news(self):
        assert rules.escalated("severe", False, "extreme", False) is False
        assert rules.escalated("extreme", False, "severe", False) is True


# ---------------------------------------------------- the server's agreement


@pytest.fixture
def sent(monkeypatch):
    messages: list[dict] = []

    async def capture(message, lite=None):
        if message is not None:
            messages.append(message)

    from app import pipeline as pipeline_module

    monkeypatch.setattr(pipeline_module.hub, "broadcast", capture)
    return messages


class TestTheServerFollowsTheTable:
    @pytest.mark.asyncio
    async def test_a_warning_upgraded_before_its_onset_is_escalated(self, sent):
        """pipeline.py rule 1. The raw age of a warning published before it
        starts is NEGATIVE, so `0 <= age` was false and the upgrade was
        flagged as news nowhere -- while advance notice is the whole reason
        the flag exists."""
        pipe = Pipeline(EventStore(persist=False), Deduper())
        onset = datetime.now(UTC) + timedelta(hours=3)
        await pipe.emit(
            quake(
                "meteoalarm:fr-1",
                kind=Kind.STORM,
                time=onset,
                ongoing=True,
                severity=Severity.SEVERE,
                magnitude=None,
            )
        )
        assert sent[-1]["breaking"] is True
        await pipe.emit(
            quake(
                "meteoalarm:fr-1",
                kind=Kind.STORM,
                time=onset,
                ongoing=True,
                severity=Severity.EXTREME,
                magnitude=None,
                place="upgraded",
            )
        )
        assert sent[-1]["type"] == "update"
        assert sent[-1]["escalated"] is True

    @pytest.mark.asyncio
    async def test_a_quake_dated_ahead_is_still_not_breaking(self, sent):
        """The clamp is for an alert that has not started yet, not for a
        source whose clock drifts. A quake either happened or it did not."""
        pipe = Pipeline(EventStore(persist=False), Deduper())
        await pipe.emit(quake("usgs:ahead", time=datetime.now(UTC) + timedelta(seconds=60)))
        assert sent[-1]["breaking"] is False

    @pytest.mark.asyncio
    async def test_a_tsunami_flag_set_an_hour_late_still_sounds(self, sent):
        """pipeline.py rule 2. BMKG routinely sets `Potensi` well past the
        900 s breaking window, and the flag was only counted inside it: the
        one line that says "go to high ground" arrived with no sound."""
        pipe = Pipeline(EventStore(persist=False), Deduper())
        old = datetime.now(UTC) - timedelta(hours=1)
        await pipe.emit(quake("bmkg:1", time=old, magnitude=7.1, severity=Severity.EXTREME))
        assert sent[-1]["escalated"] is False
        await pipe.emit(
            quake(
                "bmkg:1",
                time=old,
                magnitude=7.1,
                severity=Severity.EXTREME,
                tsunami=True,
                place="potensi",
            )
        )
        assert sent[-1]["escalated"] is True

    @pytest.mark.asyncio
    async def test_a_late_severity_correction_still_does_not_ring(self, sent):
        """... and the window that the tsunami flag escapes is still there
        for a plain severity climb: USGS reviewing a two-hour-old quake
        upwards is a correction."""
        pipe = Pipeline(EventStore(persist=False), Deduper())
        old = datetime.now(UTC) - timedelta(hours=2)
        await pipe.emit(quake("usgs:late", time=old, magnitude=5.9, severity=Severity.MODERATE))
        await pipe.emit(
            quake("usgs:late", time=old, magnitude=6.3, severity=Severity.SEVERE, place="revised")
        )
        assert sent[-1]["escalated"] is False

    @pytest.mark.asyncio
    async def test_ingest_and_the_sweep_cut_an_expiry_at_the_same_instant(self):
        """They were `<=` at ingest and `<` in the sweep: a one-tick window
        where the same alert is kept or dropped depending only on which path
        saw it, under a comment saying they were the same rule."""
        store = EventStore(persist=False)
        pipe = Pipeline(store, Deduper())
        now = datetime.now(UTC)
        ends_now = quake("nws:1", kind=Kind.STORM, expires=now, ongoing=True, magnitude=None)
        # the sweep's view of an alert whose end is exactly `now`
        store.upsert(ends_now.model_copy(deep=True))
        assert [e.id for e in store.prune_stale(6.0)] == ["nws:1"]
        # and the pipeline's, on the same event
        await pipe.emit(ends_now)
        assert store.get("nws:1") is None
        assert pipe.dropped == 1
