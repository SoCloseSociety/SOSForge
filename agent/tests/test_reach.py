"""Rules 1 and 3: how far each hazard reaches, and how bad it must be.

The agent had one global `min_severity` for every kind and used
`WIDE_HAZARDS`/`LOCAL_HAZARDS` only to pick a RADIUS, so:

* a **moderate drought 200 km away woke the laptop** -- silent on the web,
  which needs `extreme` for a drought, and absent from the phone entirely;
* `landslide`, `avalanche`, `space_weather` and `other` were in no list at
  all, so they fell through to the default radius.

The reach table and the floor table below are the ones all four surfaces now
share (`sosforge_agent/alert_rules.py`, `tasks/spec-alert-rules-round3.md`).
"""

from __future__ import annotations

import pytest

from sosforge_agent.proximity import (
    concerns,
    felt_radius_km,
    hazard_reach_km,
    min_severity_for,
    should_notify,
)

TOKYO = (35.68, 139.77)


def event(**kw) -> dict:
    base = {"id": "x:1", "kind": "other", "severity": "severe", "place": "somewhere"}
    base.update(kw)
    return base


def at_km(north_km: float, **kw) -> dict:
    """An event roughly `north_km` north of Tokyo (1 degree ~ 111 km)."""
    return event(lat=TOKYO[0] + north_km / 111.0, lon=TOKYO[1], **kw)


class TestRule1Reach:
    @pytest.mark.parametrize(
        ("magnitude", "expected"),
        [(4.0, 68), (4.5, 109), (5.0, 176), (6.0, 457), (7.0, 1188), (7.5, 1916)],
    )
    def test_the_felt_radius_is_the_curve_the_spec_adopted(self, magnitude, expected):
        """The agent's own formula, kept exactly: it is continuous (no M<4
        special case) and it carries the depth term the web lacks.

        These are the values the spec's table publishes, with one correction:
        it prints 1904 km for M7.5 where `10 * 2.6 ** 5.5` is 1915.8. The
        formula is what every surface implements, so the formula is what is
        asserted -- and the arithmetic slip is reported, because a contract
        matrix generated from the printed VALUES rather than the formula
        would disagree with all four of them.
        """
        assert round(felt_radius_km(magnitude)) == expected

    def test_a_great_quake_is_capped_at_two_thousand(self):
        assert felt_radius_km(8.0) == 2000.0
        assert felt_radius_km(9.5) == 2000.0

    def test_a_deep_quake_is_felt_wider(self):
        assert felt_radius_km(6.0, depth_km=300) == pytest.approx(felt_radius_km(6.0) * 1.4)
        assert felt_radius_km(6.0, depth_km=70) == felt_radius_km(6.0)

    def test_a_quake_with_no_magnitude_reaches_nothing_of_its_own(self):
        """And is NOT silenced by that: the owner's radius is the floor."""
        assert felt_radius_km(None) == 0.0
        assert concerns(at_km(200, kind="earthquake", severity="moderate"), *TOKYO).notify

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            ("tsunami", 1000.0),
            ("volcano", 300.0),
            ("cyclone", 500.0),
            ("avalanche", 30.0),
            ("flood", 0.0),
            ("storm", 0.0),
            ("drought", 0.0),
            ("space_weather", 0.0),
            ("landslide", 0.0),
            ("other", 0.0),
            ("a_kind_from_a_future_server", 0.0),
        ],
    )
    def test_each_hazard_has_its_own_reach(self, kind, expected):
        assert hazard_reach_km(event(kind=kind)) == expected

    def test_the_tsunami_flag_reaches_a_thousand_kilometres_whatever_the_kind(self):
        """A tsunami crosses oceans. 600 km was the conservative guess of a
        surface that could not see the others."""
        assert hazard_reach_km(event(kind="earthquake", magnitude=6.0, tsunami=True)) == 1000.0
        assert concerns(
            at_km(900, kind="earthquake", severity="extreme", magnitude=6.0, tsunami=True), *TOKYO
        ).notify

    def test_a_m78_at_five_hundred_kilometres_rings(self):
        """One of the spec's three measured divergences: this rang the
        laptop, rang the browser, and said NOTHING on the phone."""
        decision = concerns(
            at_km(500, kind="earthquake", severity="extreme", magnitude=7.8), *TOKYO
        )
        assert decision.notify, decision.reason

    def test_the_owners_radius_is_a_floor_not_a_ceiling(self):
        """A M4.5 reaches 109 km of its own. Someone who asked to hear about
        things within 300 km asked to hear about this one."""
        near = at_km(250, kind="earthquake", severity="moderate", magnitude=4.5)
        assert concerns(near, *TOKYO, max_distance_km=300.0).notify
        assert not concerns(near, *TOKYO, max_distance_km=100.0).notify

    def test_a_hazard_that_reaches_further_than_asked_for_still_concerns_you(self):
        """...and the floor cuts both ways: a cyclone reaches 500 km even for
        someone who asked for 50."""
        storm = at_km(400, kind="cyclone", severity="severe")
        assert concerns(storm, *TOKYO, max_distance_km=50.0).notify

    def test_a_small_quake_far_away_is_still_silent(self):
        assert not concerns(
            at_km(2000, kind="earthquake", severity="moderate", magnitude=4.6), *TOKYO
        ).notify


class TestRule3TheFloorPerKind:
    @pytest.mark.parametrize(
        ("kind", "floor"),
        [
            ("earthquake", "moderate"),
            ("tsunami", "moderate"),
            ("landslide", "moderate"),
            ("avalanche", "moderate"),
            ("volcano", "severe"),
            ("cyclone", "severe"),
            ("flood", "severe"),
            ("storm", "severe"),
            ("wildfire", "severe"),
            ("other", "severe"),
            ("heat", "extreme"),
            ("cold", "extreme"),
            ("drought", "extreme"),
            ("space_weather", "extreme"),
            ("air_quality", "extreme"),
            ("a_kind_from_a_future_server", "severe"),
        ],
    )
    def test_the_table(self, kind, floor):
        assert min_severity_for(kind) == floor

    def test_a_moderate_drought_two_hundred_kilometres_away_no_longer_wakes_the_laptop(self):
        """The example in the audit: silent on the web, which needs `extreme`
        for a drought, absent on the phone, and here it rang."""
        decision = concerns(at_km(200, kind="drought", severity="moderate"), *TOKYO)
        assert not decision.notify
        assert "drought" in decision.reason

    def test_an_extreme_drought_in_reach_still_speaks(self):
        assert concerns(at_km(200, kind="drought", severity="extreme"), *TOKYO).notify

    def test_a_moderate_landslide_next_door_is_worth_saying(self):
        """Both a landslide and an avalanche are issued when a real threshold
        has been crossed, and both kill people a few hundred metres from
        safety."""
        assert concerns(at_km(20, kind="landslide", severity="moderate"), *TOKYO).notify

    def test_the_owner_can_raise_a_floor_but_never_lower_one(self):
        quake = at_km(10, kind="earthquake", severity="moderate", magnitude=5.0)
        assert concerns(quake, *TOKYO, min_severity="moderate").notify
        assert not concerns(quake, *TOKYO, min_severity="severe").notify
        # and asking for `info` does not open the drought gate below `extreme`
        assert not concerns(
            at_km(10, kind="drought", severity="minor"), *TOKYO, min_severity="info"
        ).notify

    def test_the_floor_is_checked_before_the_distance(self):
        """An event below its floor never alarms, whatever the distance --
        including one directly underfoot."""
        decision = concerns(
            event(kind="heat", severity="severe", lat=TOKYO[0], lon=TOKYO[1]), *TOKYO
        )
        assert not decision.notify
        assert decision.distance_km is None


class TestTheTwoRulesTogether:
    def test_an_avalanche_bulletin_two_hundred_fifty_kilometres_away_is_silent(self):
        """This test was written the other way round, and it was right to be.

        Lane A implemented rule 1 as the spec then read it -- `max(place
        radius, hazard reach)` -- and asserted the absurd consequence out loud
        rather than hiding it: `avalanche: 30 km` could never bind for anyone
        on the 300 km default, so a bulletin in the next country rang at
        03:00. That was a defect in the SPEC, not in the code, and naming it
        here is what got it fixed (amendment 1, corrected: the hazard reach is
        a floor, and the two genuinely local hazards also get a ceiling).

        Being in the next valley is being somewhere else.
        """
        assert not concerns(at_km(250, kind="avalanche", severity="moderate"), *TOKYO).notify
        # the ceiling is not a blanket silence: inside 30 km it still rings,
        # and no radius the owner sets can widen or narrow that
        assert concerns(at_km(20, kind="avalanche", severity="moderate"), *TOKYO).notify
        assert concerns(
            at_km(20, kind="avalanche", severity="moderate"), *TOKYO, max_distance_km=5.0
        ).notify
        # a landslide keeps its own, wider ceiling
        assert concerns(at_km(50, kind="landslide", severity="moderate"), *TOKYO).notify
        assert not concerns(at_km(250, kind="landslide", severity="moderate"), *TOKYO).notify

    def test_a_positionless_severe_alert_needs_a_country_and_the_flag(self):
        unplaced = event(kind="flood", severity="severe", country_code="JP", place="Kanto")
        assert not concerns(unplaced, *TOKYO).notify
        assert concerns(unplaced, *TOKYO, home_country="JP").notify
        assert not concerns(unplaced, *TOKYO, home_country="FR").notify

    def test_a_positionless_alert_below_severe_never_counts(self):
        unplaced = event(kind="earthquake", severity="moderate", country_code="JP", magnitude=5.0)
        assert not concerns(unplaced, *TOKYO, home_country="JP").notify

    def test_an_area_wins_over_its_centre(self):
        """The box is the warned area; the point is only its middle."""
        far_centre = event(
            kind="flood",
            severity="severe",
            lat=TOKYO[0] + 8,
            lon=TOKYO[1],
            bbox=[TOKYO[1] - 1, TOKYO[0] - 1, TOKYO[1] + 1, TOKYO[0] + 1],
        )
        decision = concerns(far_centre, *TOKYO)
        assert decision.notify and decision.area and decision.distance_km == 0.0

    def test_the_whole_verdict_runs_refusals_then_recency_then_reach(self):
        """`should_notify` is the three in order, and the first one that says
        no is the reason the owner is given."""
        assert should_notify(
            at_km(10, kind="flood", severity="severe", time="2026-12-20T11:59:00Z"),
            *TOKYO,
            now=1766232000.0,
        ).notify
