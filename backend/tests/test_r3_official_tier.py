"""`official_tier` is the issuer's OWN rung, and it must actually be set.

Amendment 2 of `tasks/spec-alert-rules-round3.md` exists because our normalized
`severity` conflates two different things at `moderate`: an ADVISORY, which the
issuer itself placed below its warning tier, and a WARNING our CAP rule demoted
for being a forecast. The alert floor was silencing the second kind -- every
Meteoalarm orange warning and every English flood warning, on every surface.

Measured on the live feed 2026-12-20: of 150 events the flat floor silenced,
138 were their issuer's own warning tier (96 Meteoalarm orange, 42 NWS
Warnings) and only 12 were genuinely below it.

These tests run the REAL parsers over REAL captured payloads, because a field
that is declared but never populated fixes nothing, and the suite passing says
only that nothing broke.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.models.event import Severity
from app.sources.alerts_world import parse_meteoalarm, parse_wmo
from app.sources.nws import official_tier as nws_official_tier

FIXTURES = Path(__file__).parent / "fixtures"


class TestMeteoalarmPublishesItsColour:
    def test_a_real_warning_carries_the_issuers_own_rung(self) -> None:
        entries = json.loads((FIXTURES / "meteoalarm_gr_hr_2026-10-27.json").read_text())
        blocks = entries if isinstance(entries, list) else list(entries.values())
        seen: list[tuple[str | None, Severity]] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            warning = block.get("warning", block)
            country = block.get("country", "greece")
            try:
                event = parse_meteoalarm(warning, country)
            except Exception:  # a capture block that is not a warning
                continue
            if event is not None:
                seen.append((event.official_tier, event.severity))
        assert seen, "the fixture yielded no Meteoalarm event at all"
        assert any(tier is not None for tier, _ in seen), (
            "not one real Meteoalarm warning carried an official_tier: the field "
            "is declared but never set, and amendment 2 does nothing"
        )

    def test_an_orange_warning_is_severe_to_its_issuer_whatever_we_call_it(self) -> None:
        """Orange is the tier most of Europe spends its severe weather in.

        Our own reading may be MODERATE (the CAP rule demotes a forecast one
        rung). The issuer's rung must still say `severe`, or the storm/flood
        alarm floor silences it.
        """
        from app.sources.alerts_world import AWARENESS_LEVEL_RANK

        assert AWARENESS_LEVEL_RANK["3"] == "severe", "orange is the issuer's warning tier"
        assert AWARENESS_LEVEL_RANK["4"] == "extreme"
        assert AWARENESS_LEVEL_RANK["2"] == "moderate"
        assert AWARENESS_LEVEL_RANK["1"] == "minor"


class TestTheNwsNamesItsTierInTheProductName:
    def test_the_real_product_names_from_the_live_feed(self) -> None:
        # verbatim titles served by /api/events on 2026-12-20
        assert nws_official_tier("High Wind Warning issued December 19 at 1:35AM PST") == "severe"
        assert nws_official_tier("Winter Storm Warning issued December 19") == "severe"
        assert nws_official_tier("Heavy Freezing Spray Warning issued December 19") == "severe"
        assert nws_official_tier("Red Flag Warning issued December 19") == "severe"
        assert nws_official_tier("Coastal Flood Warning issued December 19") == "severe"
        assert nws_official_tier("Flash flood probability watch") == "moderate"

    def test_an_advisory_is_not_promoted(self) -> None:
        """The tier rule must not re-open the noise the floor was built for."""
        assert nws_official_tier("Coastal Flood Advisory") == "minor"
        assert nws_official_tier("Wind Advisory") == "minor"
        assert nws_official_tier("Special Weather Statement") == "minor"

    def test_the_product_tier_wins_over_the_hazard_word(self) -> None:
        """ "Severe Thunderstorm Warning" contains both words; the product is a warning."""
        assert nws_official_tier("Severe Thunderstorm Warning") == "severe"
        assert nws_official_tier("Tornado Emergency") == "extreme"

    def test_a_product_that_names_no_tier_says_so(self) -> None:
        """None, never a guess: the caller then falls back to our own severity."""
        assert nws_official_tier("Earthquake") is None
        assert nws_official_tier("") is None


class TestTheUkEnvironmentAgencyLadder:
    def test_level_two_is_the_agencys_own_warning_tier(self) -> None:
        """Level 2 is literally "Flood Warning": flooding is expected, act now.

        Read as our MODERATE it sat below the flood floor, so every English
        flood warning was silent on every surface.
        """
        from app.sources.ukea import LEVELS, OFFICIAL_TIER

        assert OFFICIAL_TIER[2] == "severe"
        assert LEVELS[2][0] == "flood warning"
        assert OFFICIAL_TIER[1] == "extreme"
        assert OFFICIAL_TIER[3] == "minor", "a flood ALERT is below the warning tier"


class TestTheWmoAggregateReadsBothPopulations:
    def test_a_real_item_carries_a_tier(self) -> None:
        raw = json.loads((FIXTURES / "wmo_issuer_country_2026-10-27.json").read_text())
        items = raw if isinstance(raw, list) else [v for v in raw.values() if isinstance(v, dict)]
        tiers = []
        for item in items:
            try:
                event = parse_wmo(item)
            except Exception:
                continue
            if event is not None:
                tiers.append(event.official_tier)
        assert tiers, "the fixture yielded no WMO event"
        assert any(t is not None for t in tiers), (
            "no WMO item carried an official_tier: the aggregate publishes a CAP "
            "rank for every item, so this cannot legitimately be empty"
        )
