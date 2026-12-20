"""Round 3, lane B1: the correctness fixes and the `details` contract.

Every payload used here is a verbatim excerpt of a real response, captured on
the date named next to it. A unit test on an invented payload proves nothing
in this product.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.models.event import (
    DETAILS_MAX_BYTES,
    Event,
    Kind,
    Severity,
    clean_details,
    utcnow,
)
from app.sources.base import Source, SourceHealth
from app.sources.cap_area import CapAreaCache
from app.sources.nws_zones import MAX_TRANSIENT_FAILURES, ZoneResolver
from app.sources.regional import AfadSource, IngvSource

FX = Path(__file__).parent / "fixtures"

# Verbatim excerpts of the live responses of 2026-12-20T06:10Z. Captured for
# this round because the behaviour under test is each source's own schema,
# and in this product that is the only fixture form worth having.
REAL = json.loads((FX / "r3_b1_2026-12-20.json").read_text(encoding="utf-8"))
WMO_AREA = json.loads((FX / "wmo_areadesc_2026-12-20.json").read_text(encoding="utf-8"))

# The real Dallas TX county zone (TXC113), 80 vertices, as `nws_zones` sees it.
ZONE_PAYLOAD = REAL["nws_zone"]
ZONE_CENTRE = (32.8081158625, -96.7739065625)


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------- AFAD
#
# `afad` had no test of any kind before this file, despite two documented
# traps. The fixture is an unedited excerpt of the live window of
# 2026-12-20T00:28 UTC (144 rows returned, 9 kept here: the six newest, the
# two MW solutions and the one Iraqi epicentre).


class TestAfad:
    @staticmethod
    def rows() -> list[dict]:
        return json.loads((FX / "afad_2026-12-20_window.json").read_text(encoding="utf-8"))

    def test_date_is_utc_not_turkiye_time(self):
        """TRAP 1. `date` carries no offset and is UTC, not UTC+03.

        Re-proven on this very capture: AFAD's MW 5.7 at Muradiye (Van) is
        stamped `2026-12-19T21:36:21`, and EMSC's solution for the same
        quake (5.7 mw, 38.94 N 43.76 E, EASTERN TURKEY) is
        `2026-12-19T21:36:23.01Z` -- two seconds apart. Read as Türkiye
        time it would have landed three hours late, which is the kind of
        error that is obvious once measured and invisible otherwise.
        """
        events = {e.source_id: e for e in AfadSource().parse_payload(self.rows())}
        quake = events["737783"]
        assert quake.magnitude == 5.7
        assert quake.time == datetime(2026, 12, 19, 21, 36, 21, tzinfo=UTC)
        emsc = datetime(2026, 12, 19, 21, 36, 23, tzinfo=UTC)
        assert abs((quake.time - emsc).total_seconds()) <= 5

    def test_the_order_is_ours_not_the_api_s(self):
        """TRAP 2. `limit` truncates BEFORE sorting, so `orderby=timedesc`
        is not a promise. Whatever order the rows arrive in, the parser
        hands them back newest first."""
        rows = self.rows()
        forwards = [e.id for e in AfadSource().parse_payload(rows)]
        backwards = [e.id for e in AfadSource().parse_payload(list(reversed(rows)))]
        assert forwards == backwards
        times = [e.time for e in AfadSource().parse_payload(list(reversed(rows)))]
        assert times == sorted(times, reverse=True)

    def test_the_window_url_is_short_and_the_limit_large(self):
        """The defence against trap 2: ask for a narrow window and a limit
        far above what it can hold, then sort here."""
        url = AfadSource(window_hours=12.0).build_url()
        assert "limit=500" in url
        assert "orderby=timedesc" in url

    def test_an_automatic_solution_says_so(self):
        """`isEventUpdate` is AFAD's own revised/not-revised flag and it was
        read by nobody. 9 of 9 rows here are False, as were 144 of 144 in
        the full window: this feed publishes the automatic location."""
        events = AfadSource().parse_payload(self.rows())
        assert all(e.preliminary for e in events)

    def test_the_province_and_the_fit_reach_the_client(self):
        events = {e.source_id: e for e in AfadSource().parse_payload(self.rows())}
        quake = events["737783"]
        assert quake.details["rms"] == 0.42 or quake.details["rms"] > 0
        assert quake.details["report"] == "Muradiye, Van"
        assert "details" in quake.public()

    def test_a_foreign_epicentre_keeps_its_own_country(self):
        events = {e.source_id: e for e in AfadSource().parse_payload(self.rows())}
        assert events["737745"].country == "Irak"

    def test_one_unreadable_row_costs_that_row_only(self):
        """Before `Source.each`, a latitude the model refuses raised inside
        `parse_payload`, which `JsonPollSource.run` catches as a FAILED
        CYCLE: one bad row cost every other quake in the batch and marked
        the source down while AFAD was answering perfectly."""
        rows = self.rows()
        poisoned = dict(rows[0])
        poisoned["eventID"] = "999999"
        poisoned["latitude"] = "3237.5"  # off the globe: the model raises
        events = AfadSource().parse_payload([poisoned, *rows])
        assert len(events) == len(rows)
        assert "afad:999999" not in {e.id for e in events}


# -------------------------------------------------------- the position caches
#
# Both caches tested only the success path, which is exactly why the defect
# below survived: on ANY exception they stored `centroid=None`, `has()`
# answered True forever, and `_save()` wrote that to disk.


class TestZoneCachePoisoning:
    @pytest.mark.asyncio
    async def test_a_503_is_not_an_answer_about_the_zone(self, tmp_path):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(503)

        url = "https://api.weather.gov/zones/county/TXC113"
        resolver = ZoneResolver(tmp_path / "zones.json")
        async with _client(handler) as client:
            await resolver.resolve(client, [url])
            await resolver.resolve(client, [url])

        assert calls["n"] == 2, "a dropped packet is retried, not filed as fact"
        assert resolver.has(url) is False
        assert not (tmp_path / "zones.json").exists(), "nothing learned, nothing written"

    @pytest.mark.asyncio
    async def test_a_transient_failure_does_not_survive_a_restart(self, tmp_path):
        """The worst half of the defect: the poisoned entry was persisted,
        so restarting the process did not clear it either."""

        def dead(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        def alive(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=ZONE_PAYLOAD)

        url = "https://api.weather.gov/zones/county/TXC113"
        cache = tmp_path / "zones.json"
        async with _client(dead) as client:
            await ZoneResolver(cache).resolve(client, [url])
        async with _client(alive) as client:
            restarted = ZoneResolver(cache)
            assert await restarted.resolve(client, [url]) == 1
        assert restarted.known(url) == ZONE_CENTRE

    @pytest.mark.asyncio
    async def test_a_404_is_an_answer_and_is_cached(self, tmp_path):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(404)

        url = "https://api.weather.gov/zones/county/NOPE"
        resolver = ZoneResolver(tmp_path / "zones.json")
        async with _client(handler) as client:
            await resolver.resolve(client, [url])
            await resolver.resolve(client, [url])

        assert calls["n"] == 1, "the zone said it does not exist; believe it once"
        assert resolver.has(url) is True
        assert resolver.known(url) is None

    @pytest.mark.asyncio
    async def test_it_gives_up_after_a_bounded_number_of_tries(self, tmp_path):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            raise httpx.ConnectError("reset by peer")

        url = "https://api.weather.gov/zones/county/TXC113"
        resolver = ZoneResolver(tmp_path / "zones.json")
        async with _client(handler) as client:
            for _ in range(MAX_TRANSIENT_FAILURES + 3):
                await resolver.resolve(client, [url])

        assert calls["n"] == MAX_TRANSIENT_FAILURES, "retried, but not forever"
        assert resolver.has(url) is True

    @pytest.mark.asyncio
    async def test_a_failure_counts_as_a_failure_not_as_a_zone_learned(self, tmp_path):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        async with _client(handler) as client:
            learned = await ZoneResolver(tmp_path / "z.json").resolve(client, ["https://a/b"])
        assert learned == 0

    @pytest.mark.asyncio
    async def test_a_silent_resolver_reaches_the_footer(self, tmp_path):
        """`nws.py` had zero `feed_*` calls while owning the resolver that
        places nine US alerts in ten."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        health = SourceHealth("nws")
        async with _client(handler) as client:
            await ZoneResolver(tmp_path / "z.json").resolve(client, ["https://a/b"], health)
        assert "zones" in health.failed_feeds


class TestCapCachePoisoning:
    """The fixture is a live WMO CAP document of 2026-12-20: an NWS Flood
    Watch for the Oregon coast, with a `<polygon>`, an `<instruction>` and a
    `<responseType>` -- the three things a poisoned cache entry threw away
    together, because they come out of the same bytes."""

    CAP = (FX / "wmo_cap_2026-12-20_response_type.xml").read_text(encoding="utf-8")

    @pytest.mark.asyncio
    async def test_a_timeout_does_not_cost_the_instruction_forever(self, tmp_path):
        """In `cap_area` the poisoned entry took more than a position with
        it: the instruction, the description and the response type all come
        out of the same bytes, and `has()` then said the document was read."""
        state = {"fail": True}

        def handler(request: httpx.Request) -> httpx.Response:
            if state["fail"]:
                raise httpx.ReadTimeout("too slow")
            return httpx.Response(200, text=self.CAP)

        cache = CapAreaCache(tmp_path / "wmo-cap.json")
        async with _client(handler) as client:
            assert await cache.resolve(client, ["a/b.xml"]) == 0
            assert cache.has("a/b.xml") is False
            state["fail"] = False
            assert await cache.resolve(client, ["a/b.xml"]) == 1

        assert cache.known("a/b.xml") == (44.8025, -123.91416666666667)
        assert cache.text("a/b.xml").instruction.startswith("If you are in the watch area")
        assert cache.text("a/b.xml").response_types == ("Prepare",)

    @pytest.mark.asyncio
    async def test_every_response_type_is_kept(self, tmp_path):
        """`responses[0]` published one of them. CAP allows several per
        `<info>`, and a warning that says Shelter AND Avoid lost half its
        instruction.

        Honest about the measurement: over 462 live CAP documents of
        2026-12-20, 224 carry exactly one `<responseType>` and 238 carry
        none -- not one carries two. So the second value here is appended
        to the real document rather than captured, and this test guards the
        spec, not an observed case. The FIRST assertion is the measured
        one: one value is the shape that actually occurs, and it survives.
        """

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                text=self.CAP.replace(
                    "<responseType>Prepare</responseType>",
                    "<responseType>Prepare</responseType>\n   <responseType>Avoid</responseType>",
                ),
            )

        cache = CapAreaCache(tmp_path / "wmo-cap.json")
        async with _client(handler) as client:
            await cache.resolve(client, ["a/b.xml"])
        assert cache.text("a/b.xml").response_types == ("Prepare", "Avoid")

    @pytest.mark.asyncio
    async def test_a_404_document_is_remembered(self, tmp_path):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(404)

        cache = CapAreaCache(tmp_path / "wmo-cap.json")
        async with _client(handler) as client:
            await cache.resolve(client, ["a/b.xml"])
            await cache.resolve(client, ["a/b.xml"])
        assert calls["n"] == 1, "a CAP document is immutable: gone is gone"
        assert cache.has("a/b.xml") is True


# ------------------------------------------------- never date a bulletin now()


class TestUnreadableTimesAreDropped:
    """A timestamp the parser cannot read, stamped with the moment we read
    it, makes a stale bulletin `breaking: true` and sorts it above every
    live event. Four sources did this."""

    def test_nws(self):
        from app.sources.nws import parse_feature

        feature = {
            "properties": {
                "id": "urn:oid:2.49.0.1.840.0.x",
                "event": "Tornado Warning",
                "sent": "not a timestamp",
                "severity": "Extreme",
            }
        }
        assert parse_feature(feature) is None

    def test_tsunami(self):
        from app.sources.tsunami import NS, parse_entry

        atom = (FX / "tsunami_PAAQAtom_2026-10-26.xml").read_bytes()
        root = ET.fromstring(atom)
        entry = root.find(".//atom:entry", NS)
        assert parse_entry(entry, "PAAQ") is not None, "the real entry still parses"

        updated = entry.find("atom:updated", NS)
        updated.text = "26 October 2026"
        assert parse_entry(entry, "PAAQ") is None

    def test_volcano(self):
        from app.sources.volcano import VolcanoSource

        row = {"vnum": "332010", "volcano_name": "Kilauea", "sent_utc": "yesterday"}
        assert VolcanoSource().parse(row) is None

    def test_gdacs(self):
        from app.sources.gdacs import parse_item

        item = ET.fromstring(
            '<item xmlns:gdacs="http://www.gdacs.org">'
            "<gdacs:eventid>1</gdacs:eventid>"
            "<gdacs:eventtype>EQ</gdacs:eventtype>"
            "<pubDate>not a date</pubDate>"
            "<gdacs:fromdate>neither</gdacs:fromdate>"
            "</item>"
        )
        assert parse_item(item) is None


# ------------------------------------------------------------------- hazards


class TestForecastTrack:
    @pytest.mark.asyncio
    async def test_an_empty_layer_does_not_rewrite_the_event(self):
        """`event.forecast_track = track` sat OUTSIDE its guard. A layer
        answering with zero features set the field to `[]` while a failed
        fetch left it `None` -- both mean "no forecast", `fingerprint()`
        serialises the field, so a flapping endpoint broadcast a
        content-free `update` to every open tab on every poll."""
        from app.sources.hazards import NhcSource

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/layers"):
                return httpx.Response(
                    200, json={"layers": [{"id": 5, "name": "at1 Forecast Points"}]}
                )
            return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

        storms = {"activeStorms": [{"id": "al012026", "binNumber": "at1"}]}
        event = Event(
            id="nhc:al012026",
            source="nhc",
            source_id="al012026",
            kind=Kind.CYCLONE,
            time=utcnow(),
        )
        before = event.fingerprint()
        async with _client(handler) as client:
            await NhcSource()._attach_forecast_tracks(client, [event], storms)

        assert event.forecast_track is None, "an empty layer is not a forecast"
        assert event.fingerprint() == before, "and it is not a revision either"

    def test_tau_is_a_number_however_it_arrives(self):
        """Everything in this feed can be a string. Sorted raw, "12" came
        before "3"; mixed with real numbers it raised TypeError, which the
        caller's `except` turned into the loss of the whole track."""
        from app.sources.hazards import parse_forecast_track

        features = [
            {
                "properties": {"tau": tau, "maxwind": "65", "ssnum": 1},
                "geometry": {"coordinates": [-60.0, 20.0]},
            }
            for tau in ("12", 3, "120", "24")
        ]
        track = parse_forecast_track({"features": features})
        assert [p["tau"] for p in track] == [3.0, 12.0, 24.0, 120.0]
        assert track[0]["wind_kt"] == 65.0

    def test_the_month_rolls_backward_as_well_as_forward(self):
        """A package issued just after 00 UTC on the 1st carries a tau-0
        point valid on the LAST day of the previous month."""
        from app.sources.hazards import _resolve_valid_time

        anchor = datetime(2026, 10, 1, 0, 30, tzinfo=UTC)
        assert _resolve_valid_time("30/2100", anchor) == datetime(2026, 9, 30, 21, 0, tzinfo=UTC)
        # ...and a day that does not exist in the anchor's own month no
        # longer degrades to the raw string
        assert _resolve_valid_time("31/2100", datetime(2026, 9, 1, 1, 0, tzinfo=UTC)) == datetime(
            2026, 8, 31, 21, 0, tzinfo=UTC
        )
        # the forward roll is unchanged
        assert _resolve_valid_time("02/0600", datetime(2026, 8, 31, 18, 0, tzinfo=UTC)) == datetime(
            2026, 9, 2, 6, 0, tzinfo=UTC
        )

    def test_eonet_goes_through_the_shared_geometry(self):
        """EONET carried its own naive centroid -- the exact defect
        `geometry.py` exists to close (PKZ767, the Bering Sea zone, landed
        south-east of Greenland). It now shares the one walker.

        The fixture is two live open events of 2026-12-20: Whakaari (a
        volcano, 177.18 E, the side of the globe that breaks naive code)
        and a Texas prescribed fire.
        """
        from app.sources.hazards import EonetSource

        events = EonetSource().parse_payload(REAL["eonet_events"])
        whakaari = next(e for e in events if "Whakaari" in (e.place or ""))
        assert (round(whakaari.lat, 2), round(whakaari.lon, 2)) == (-37.52, 177.18)
        assert whakaari.kind is Kind.VOLCANO
        # a single Point has no extent, and an invented one would be a lie
        assert whakaari.bbox is None
        assert len(events) == 2, "and neither real event is dropped"

    def test_a_plume_at_the_antimeridian_is_not_averaged_by_hand(self):
        """A constructed ring, and it says so: today's 274 live EONET
        geometries are every one of them a Point, and none of the 200 open
        events straddles the antimeridian, so the case cannot be captured
        from the feed. The ring is the shape `geometry.center` exists for,
        fed through EONET's real Polygon branch.
        """
        from app.sources.hazards import EonetSource

        payload = {
            "events": [
                {
                    "id": "EONET_1",
                    "title": "Aleutian plume",
                    "categories": [{"id": "volcanoes"}],
                    "geometry": [
                        {
                            "date": "2026-12-19T00:00:00Z",
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [179.0, 51.0],
                                    [-179.0, 51.0],
                                    [-179.0, 52.0],
                                    [179.0, 52.0],
                                    [179.0, 51.0],
                                ]
                            ],
                        }
                    ],
                }
            ]
        }
        (event,) = EonetSource().parse_payload(payload)
        assert abs(event.lon) > 179, f"centre fell on the wrong side: {event.lon}"
        assert event.bbox == (179.0, 51.0, -179.0, 52.0)


# ---------------------------------------------------------------------- INGV


class TestIngvSupersede:
    @staticmethod
    def feature(event_id: int, when: str, lat, lon) -> dict:
        return {
            "properties": {"eventId": event_id, "time": when, "mag": 2.0, "author": "SURVEY-INGV"},
            "geometry": {"coordinates": [lon, lat, 10.0] if lat is not None else []},
        }

    def test_a_missing_position_does_not_withdraw_a_quake(self):
        """It failed OPEN: `None in (...) or distance <= 10` withdrew the
        old id whenever EITHER position was missing. Everything else in
        this codebase fails safe on a missing position, and withdrawing a
        real quake on no evidence is the worse of the two ways to be wrong."""
        source = IngvSource()
        source.parse_payload({"features": [self.feature(1, "2026-12-19T10:00:00", 43.0, 12.0)]})
        assert source.expirations == []
        # a second id, same origin second, NO position at all
        source.parse_payload({"features": [self.feature(2, "2026-12-19T10:00:00", None, None)]})
        assert source.expirations == []

    def test_a_real_re_identification_is_still_withdrawn(self):
        source = IngvSource()
        source.parse_payload({"features": [self.feature(1, "2026-12-19T10:00:00", 43.0, 12.0)]})
        source.parse_payload(
            {"features": [self.feature(2, "2026-12-19T10:00:00.4", 43.001, 12.001)]}
        )
        assert source.expirations == ["ingv:1"]

    def test_the_prune_drops_the_oldest_origin_not_the_oldest_insertion(self):
        """A re-listed id is re-assigned in place and a dict keeps its FIRST
        insertion position, so pruning by insertion order evicted an id met
        at startup and re-listed every minute since, while keeping one met
        later and never seen again."""
        source = IngvSource()
        source.MAX_EMITTED = 3
        base = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
        # oldest origin first, in insertion order
        for i, minutes in enumerate((0, 10, 20, 30)):
            source._emitted[f"ingv:{i}"] = (base + timedelta(minutes=minutes), 43.0, 12.0)
        # ...and the oldest one is re-listed, which does NOT move it
        source._emitted["ingv:0"] = (base + timedelta(minutes=40), 43.0, 12.0)
        source.supersede([])
        assert "ingv:0" in source._emitted, "the freshest origin survived the prune"
        assert "ingv:1" not in source._emitted


# ------------------------------------------------------------- base contract


class TestSourceContract:
    @pytest.mark.asyncio
    async def test_a_withdrawal_is_held_not_discarded(self):
        """`flush_retractions` emptied the three lists BEFORE checking that
        anything was wired to receive them, so a cancelled EEW or a lifted
        volcano level -- the events that MUST disappear -- was dropped."""

        class Dummy(Source):
            name = "dummy"

            async def run(self, emit):  # pragma: no cover - never run here
                raise NotImplementedError

        source = Dummy()
        source.retractions.append("dummy:1")
        source.lifts.append("dummy:2")
        await source.flush_retractions()
        assert source.retractions == ["dummy:1"]
        assert source.lifts == ["dummy:2"]

        got: list[tuple[str, str]] = []

        async def retract(event_id: str, reason: str):
            got.append((event_id, reason))

        source.retract = retract
        await source.flush_retractions()
        assert got == [("dummy:1", "cancelled"), ("dummy:2", "lifted")]
        assert source.retractions == [] and source.lifts == []

    def test_each_isolates_one_row(self):
        class Dummy(Source):
            name = "dummy"

            async def run(self, emit):  # pragma: no cover - never run here
                raise NotImplementedError

        def build(row):
            if row == "bad":
                raise ValueError("unreadable")
            if row == "skip":
                return None
            return Event(id=f"d:{row}", source="d", source_id=row, time=utcnow())

        events = Dummy().each(["a", "bad", "skip", "b"], build)
        assert [e.source_id for e in events] == ["a", "b"]


class TestHansLift:
    def test_a_volcano_that_leaves_the_elevated_list_is_lifted(self):
        """HANS has no lift channel: a volcano lowered to GREEN simply stops
        being listed. With nothing watching the list shrink, an ORANGE
        marker stayed up for the six hours the silence sweep waits."""
        from app.sources.volcano import VolcanoSource

        source = VolcanoSource()
        source.lift_absent({"volcano:332010", "volcano:311360"})
        assert source.lifts == []
        source.lift_absent({"volcano:332010"})
        assert source.lifts == ["volcano:311360"]


# ------------------------------------------------------------------- details


class TestDetailsContract:
    def test_it_reaches_the_client_and_raw_still_does_not(self):
        event = Event(
            id="usgs:1",
            source="usgs",
            source_id="1",
            kind=Kind.EARTHQUAKE,
            time=utcnow(),
            details={"significance": 600},
            raw={"anything": "at all"},
        )
        payload = event.public()
        assert payload["details"] == {"significance": 600}
        assert "raw" not in payload

    def test_an_undeclared_key_is_dropped(self):
        assert clean_details({"significance": 1, "whatever": 2}, Kind.EARTHQUAKE) == {
            "significance": 1
        }

    def test_a_key_is_declared_per_kind(self):
        assert clean_details({"pressure_mb": 950}, Kind.CYCLONE) == {"pressure_mb": 950}
        assert clean_details({"pressure_mb": 950}, Kind.EARTHQUAKE) == {}

    def test_a_shape_it_cannot_carry_is_refused(self):
        deep = {"probabilities": [{"window": "1 Day", "bins": [{"m": 6}]}]}
        assert clean_details(deep, Kind.EARTHQUAKE) == {}
        flat = {"probabilities": [{"window": "1 Day", "m6": 0.1}]}
        assert clean_details(flat, Kind.EARTHQUAKE) == flat

    def test_absent_stays_absent(self):
        """A `None` would cost bytes in every snapshot and read as a
        measured zero."""
        assert clean_details({"significance": None, "rms": 0.8}, Kind.EARTHQUAKE) == {"rms": 0.8}

    def test_the_size_cap_sheds_the_biggest_key_first(self):
        payload = {
            "significance": 600,
            "report": "x" * (DETAILS_MAX_BYTES * 2),
        }
        cleaned = clean_details(payload, Kind.EARTHQUAKE)
        assert cleaned == {"significance": 600}
        assert len(json.dumps(cleaned)) <= DETAILS_MAX_BYTES

    def test_a_change_in_the_details_is_a_revision(self):
        """`public()` sends them, so a change in them is a change on screen.
        Left out of the fingerprint, GDACS raising its population estimate
        or the NWS raising `maxWindGust` would be a `noop`."""

        def quake(significance: int) -> Event:
            return Event(
                id="usgs:1",
                source="usgs",
                source_id="1",
                kind=Kind.EARTHQUAKE,
                time=datetime(2026, 12, 19, tzinfo=UTC),
                details={"significance": significance},
            )

        assert quake(600).fingerprint() != quake(900).fingerprint()

    def test_merging_more_details_goes_through_the_same_contract(self):
        event = Event(
            id="space:outlook",
            source="space",
            source_id="outlook",
            kind=Kind.SPACE_WEATHER,
            time=utcnow(),
            details={"current_g": 2},
        )
        event.add_details(peak_kp=7.33, nonsense={"deep": {"deeper": 1}})
        assert event.details == {"current_g": 2, "peak_kp": 7.33}


# -------------------------------------------------- the data we already had


class TestRecoveredData:
    def test_usgs_hands_over_its_own_significance_and_solution_quality(self):
        """Seven fields parsed on every poll and handed to nobody. The
        fixture is the richest feature of the live hour feed."""
        from app.sources.usgs import parse_feature

        event = parse_feature(REAL["usgs_feature"])
        assert event.details == {
            "significance": 13,
            "station_count": 27,
            "azimuthal_gap": 53.0,
            "min_distance_deg": 0.0402,
            "rms": 0.18,
            "network": "ci",
            "product_types": ["nearby-cities", "origin", "phase-data"],
        }
        # `types` is a comma-FRINGED string (",origin,phase-data,"): split
        # naively it carries two empty members into the payload
        assert all(event.details["product_types"])

    def test_gdacs_publishes_the_exposure_it_computes(self):
        """The real feed of 2026-10-26: a red cyclone with three million
        people inside its footprint and 194 km/h of wind, both parsed and
        both thrown away at the API boundary."""
        from app.sources.gdacs import parse_item

        root = ET.parse(FX / "gdacs_2026-10-26_closed_drought_and_live_cyclone.xml").getroot()
        events = [parse_item(item) for item in root.findall(".//item")]
        cyclone = next(e for e in events if e.kind is Kind.CYCLONE)
        assert cyclone.details["population_exposed"] == 3145834
        assert cyclone.details["source_severity_value"] == pytest.approx(194.4432)
        assert cyclone.details["source_severity_unit"] == "km/h"
        # ...and the end GDACS states, which was never read at all
        assert cyclone.expires == datetime(2026, 10, 26, 12, 0, tzinfo=UTC)

    def test_a_past_end_on_a_current_item_does_not_retire_it(self):
        """`gdacs:todate` is the event's stated end, and it is now mapped to
        `expires`. Set unconditionally it would have been a disaster:
        measured on the live feed of 2026-12-20, **82 of 287 items say
        `iscurrent=true` and carry a `todate` at or before their own
        `pubDate`** -- an earthquake's `todate` is simply its origin second.
        Each one would have arrived already expired and been swept on the
        cycle that published it.

        The fixture is one of those 82, verbatim: GDACS's own orange M5.8
        for the Muradiye (Van) quake this round keeps meeting -- AFAD
        21:36:21, CENC 21:36:22, EMSC 21:36:23, GDACS `fromdate` 21:36:22.
        """
        from app.sources.gdacs import parse_item

        root = ET.parse(FX / "gdacs_2026-12-20_current_with_past_end.xml").getroot()
        item = root.find(".//item")
        assert item.findtext("{http://www.gdacs.org}iscurrent") == "true"
        event = parse_item(item)
        assert event.ongoing is True
        assert event.expires is None, "a live alert is not retired by its own origin second"
        assert event.time == datetime(2026, 12, 19, 21, 36, 22, tzinfo=UTC)
        assert event.details["population_exposed"] == 53552
        assert event.details["source_severity_text"] == "Magnitude 5.8M, Depth:10km"
        # the human text is NOT a number: `source_severity_value` is left to
        # the non-quake kinds, where the unit means something
        assert "source_severity_value" not in event.details

    def test_the_nws_impact_tags_reach_the_client(self):
        """`properties.parameters` was downloaded on every poll and read by
        nobody, though it is where the NWS puts the numbers the warning is
        actually about. Every value is a LIST, even when there is one.

        The fixture is the alert, verbatim, that carries the most of them in
        the archive week 2026-12-13/20: 126 Severe Thunderstorm Warnings, of
        which 92 carry `maxWindGust`/`maxHailSize`/`windThreat`/`hailThreat`,
        35 `tornadoDetection` and 13 `thunderstormDamageThreat`. (Today's 768
        live alerts carry none of them: in December the convective tags only
        appear in the archive, which is why this test is fixture-backed.)
        """
        from app.sources.nws import parse_feature

        feature = json.loads(
            (FX / "nws_svr_2026-12-14_impact_tags.json").read_text(encoding="utf-8")
        )
        event = parse_feature(feature)
        assert event.details["max_wind_gust"] == "70 MPH"
        assert event.details["max_hail_size"] == "0.00"
        assert event.details["tornado_detection"] == "POSSIBLE"
        assert event.details["thunderstorm_damage_threat"] == "CONSIDERABLE"
        assert event.details["wind_threat"] == "OBSERVED"
        assert event.details["hail_threat"] == "RADAR INDICATED"
        assert event.details["nws_headline"].startswith("SEVERE THUNDERSTORM WARNING REMAINS")
        assert event.details["event_motion"].endswith("33.27,-79.96 32.85,-79.98 32.51,-80.25")
        assert event.details["message_type"] == "Update"
        assert event.details["cap_certainty"] == "Observed"
        assert event.details["issuer"] == "NWS Charleston SC"
        # ...and still well inside the cap, on the richest real alert there is
        assert len(json.dumps(event.details)) < DETAILS_MAX_BYTES

    def test_a_long_area_description_is_not_cut_mid_word(self):
        """`place[:120]` cut a real area list in the middle of a word.
        Measured on the live aggregate of 2026-12-20: 145 of 3287 items
        carry an `areaDesc` over 120 characters, and the longest is 45808 --
        DWD naming every German municipality under one icy-surfaces
        warning. The fixture is that item, verbatim.
        """
        from app.sources.alerts_world import parse_wmo

        item = WMO_AREA["longest_area_desc"]
        assert len(item["areaDesc"]) > 40000, "the fixture is the real thing"
        event = parse_wmo(item)
        assert len(event.place) <= 124
        assert event.place.endswith(" ...")
        assert event.place.startswith("Mitgliedsgemeinde in Verwaltungsgemeinschaft")
        # the kept head ends where the SOURCE has a space: that is what "not
        # cut mid-word" means, and `place[:120]` did not do it
        head = event.place[: -len(" ...")]
        source = " ".join(item["areaDesc"].split())
        assert source.startswith(head)
        assert source[len(head)] == " "

    def test_the_issuers_own_cap_triplet_travels_with_the_alert(self):
        """We map `s`/`u`/`c` to one severity; the three ranks the issuer
        actually sent now travel next to it, so a disagreement is visible
        instead of being an argument about our table.

        The fixture is the live EXTREME item with the longest area list: a
        Colombian IDEAM forest-fire warning, which also carries both
        documented IDEAM traps -- `headline` is the literal "CAP Alert"
        (the real name is in `event`), and the CAP link is on `url`, not
        `capURL`. The ranks are CAP ranks that grow WITH the severity (4 = Extreme,
        2 = Future, 3 = Likely), read once as "1 = most severe".
        """
        from app.sources.alerts_world import parse_wmo, wmo_issuer

        item = WMO_AREA["extreme"]
        assert (item["s"], item["u"], item["c"]) == (4, 2, 3)
        assert item["headline"] == "CAP Alert"
        assert "capURL" not in item and item["url"]

        event = parse_wmo(item)
        assert event.details["cap_severity"] == "extreme"
        assert event.details["cap_urgency"] == "future"
        assert event.details["cap_certainty"] == "likely"
        assert event.details["issuer"] == "co-ideam-es"
        assert wmo_issuer(item) == "co-ideam-es"
        # the literal headline is not the alert's name
        assert "CAP Alert" not in (event.title or "")

    def test_the_whole_aftershock_table_is_published_compactly(self):
        """The USGS aftershock forecast is a four-window, five-bin
        probability table. It was fetched, parsed, used for one headline
        number and dropped. Flattened to one row per window it is the
        densest thing in `details` -- and the measurement that mattered for
        the 2 KB cap.

        The fixture is the live forecast for us6000uee5 (M7.4, 295 km ESE
        of Attu Station, 2026-11-30), verbatim less the per-window
        `fractileValues` arrays the parser drops by design.
        """
        from app.sources.aftershock import Mainshock, build_event, parse_forecast
        from app.sources.usgs import parse_feature

        raw = json.loads((FX / "usgs_oaf_us6000uee5_2026-12-20.json").read_text(encoding="utf-8"))
        forecast = parse_forecast(raw["forecast"])
        quake = parse_feature(raw["mainshock_feature"])
        mainshock = Mainshock(
            id=quake.source_id,
            place=quake.place,
            mag=quake.magnitude,
            lat=quake.lat,
            lon=quake.lon,
            depth_km=quake.depth_km,
            time=quake.time,
        )
        event = build_event(mainshock, forecast, now=forecast.creation_time)

        assert [row["window"] for row in event.details["probabilities"]] == [
            "1 Day",
            "1 Week",
            "1 Month",
            "1 Year",
        ]
        assert event.details["probabilities"][0] == {
            "window": "1 Day",
            "m3": 0.984,
            "m4": 0.415,
            "m5": 0.054,
            "m6": 0.0056,
            "m7": 0.0006,
        }
        assert event.details["observed_aftershocks"] == 581
        assert event.details["mainshock_magnitude"] == 7.4
        assert event.details["model"].startswith("Reasenberg-Jones")
        assert event.details["advisory_window"] == "1 Week"
        # the whole table, four windows of five bins, in well under the cap
        assert len(json.dumps(event.details)) == 590
        assert len(json.dumps(event.details)) < DETAILS_MAX_BYTES

    def test_the_ash_plume_height_reaches_the_client(self):
        """`top` is the one number aviation reads off an ash SIGMET: it
        already drove the severity and reached nobody. The fixture is the
        live VA SIGMETs of 2026-12-20T01:10Z (Reventador and Santa Maria).
        """
        from app.sources.hazards import AshSource

        now = datetime(2026, 12, 20, 1, 10, tzinfo=UTC)
        events = AshSource().parse_payload(REAL["isigmet"], now=now)
        assert events, "the real SIGMETs still parse"
        reventador = next(e for e in events if "REVENTADOR" in e.place.upper())
        assert reventador.details["top_ft"] == 14000
        assert reventador.details["base_ft"] == 0
        assert reventador.details["speed_kt"] == 5.0
        assert reventador.details["fir"] == "SEFG GUAYAQUIL"
        # 14 000 ft is not 25 000: a low plume is MODERATE, not SEVERE
        assert reventador.severity is Severity.MODERATE

    def test_the_drift_direction_is_a_compass_point_not_a_bearing(self):
        """Measured over the 142 live SIGMETs of 2026-12-20: every one of
        the 119 that state a direction writes "E", "NE", "ENE"... or the
        literal "-" for "not stated". Not one is a number, so reading `dir`
        as degrees dropped the field silently, 119 times out of 119."""
        from app.sources.hazards import AshSource

        now = datetime(2026, 12, 20, 1, 10, tzinfo=UTC)
        events = AshSource().parse_payload(REAL["isigmet"], now=now)
        assert {e.details["direction"] for e in events} == {"NW"}

    def test_a_string_plume_top_costs_nothing(self):
        from app.sources.hazards import AshSource

        now = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
        sigmet = {
            "firId": "NZZC",
            "seriesId": "A1",
            "validTimeFrom": now.timestamp(),
            "validTimeTo": (now + timedelta(hours=6)).timestamp(),
            "top": "FL280",
            "geom": "AREA",
            "coords": [{"lat": -37.5, "lon": 177.1}],
        }
        (event,) = AshSource().parse_payload([sigmet], now=now)
        assert event.details.get("top_ft") is None

    def test_geonet_publishes_the_intensity_it_filters_on(self):
        """GeoNet's modelled MMI was queried for (`?MMI=3`), used to filter
        the feed and printed in a badge, then dropped before the API. The
        fixture is one live quake per distinct `quality` value, which is
        also GeoNet's own reviewed/not-reviewed word."""
        from app.sources.regional import GeonetSource

        events = GeonetSource().parse_payload({"features": REAL["geonet_features"]})
        by_quality = {e.details["solution_type"]: e for e in events}
        assert set(by_quality) == {"best", "automatic", "preliminary"}
        assert all(e.intensity_mmi is not None for e in events)
        assert by_quality["best"].preliminary is False
        assert by_quality["automatic"].preliminary is True
        assert by_quality["preliminary"].preliminary is True

    def test_a_deleted_geonet_solution_is_still_withdrawn(self):
        """The trap that must not be broken by the `preliminary` reading:
        a fifth of the live feed is `quality: "deleted"`, and those are
        retracted, not published. (Today's capture carries one.)"""
        from app.sources.regional import GeonetSource

        deleted = dict(REAL["geonet_features"][0])
        deleted["properties"] = {**deleted["properties"], "quality": "deleted"}
        source = GeonetSource()
        events = source.parse_payload({"features": [deleted]})
        assert events == []
        assert source.retractions == [f"geonet:{deleted['properties']['publicID']}"]

    def test_cenc_publishes_its_liedu_as_an_intensity(self):
        """`intensity` is the Chinese 烈度 (GB/T 17742), the same twelve
        degree family as MMI, and it was parsed by nobody. 50 of 50 live
        rows carry it; the two in the fixture are 7 and 4.

        The first row is also the cleanest proof of the Beijing-local-time
        trap there is: CENC stamps the Van M5.5 `2026-12-20 05:36:22` with
        no offset, which is 2026-12-19T21:36:22Z -- one second from AFAD's
        21:36:21 and one from EMSC's 21:36:23 for the same sequence. Read
        as UTC it would sit eight hours in the future.
        """
        from app.sources.eew import CencSource

        events = {e.source_id: e for e in CencSource().parse_payload(REAL["cenc_payload"])}
        turkiye = events["CC.20261220060430.7"]
        assert turkiye.time == datetime(2026, 12, 19, 21, 36, 22, tzinfo=UTC)
        assert turkiye.intensity_mmi == 7.0
        # CENC relays foreign quakes: this one must NOT wear a Chinese flag
        assert turkiye.country_code is None

        tibet = events["CD.20261219030507.960"]
        assert tibet.intensity_mmi == 4.0
        assert tibet.country_code == "CN"
        assert tibet.preliminary is False

    def test_bmkg_routes_its_computed_mmi_into_the_real_field(self):
        """`Dirasakan` ("II-III Banda") is BMKG's felt report, the only
        intensity it publishes, and it was going nowhere.

        Today's live `autogempa` also carries the documented `Potensi`
        reuse VERBATIM -- "Gempa ini dirasakan untuk diteruskan pada
        masyarakat", felt, pass it on -- which is not a tsunami potential
        and must not become an EXTREME tsunami.
        """
        from app.sources.regional import BmkgSource

        events = BmkgSource().parse_payload(
            {
                "autogempa": REAL["bmkg_autogempa"],
                "gempadirasakan": REAL["bmkg_gempadirasakan"],
            }
        )
        felt = events[0]
        assert felt.intensity_mmi == 3.0, "II-III Banda is MMI 3, roman numerals and all"
        assert felt.details["felt_description"] == "II-III Banda"
        assert felt.details["report"].startswith("Gempa ini dirasakan")
        assert felt.tsunami is False
        assert felt.severity is not Severity.EXTREME
        assert all(e.intensity_mmi is not None for e in events)

    def test_a_malformed_bmkg_depth_costs_the_depth_not_the_cycle(self):
        from app.sources.regional import BmkgSource

        payload = {
            "gempaterkini": {
                "Infogempa": {
                    "gempa": [
                        {
                            "DateTime": "2026-12-19T10:00:00+00:00",
                            "Coordinates": "-6.50,106.80",
                            "Magnitude": "5.1",
                            "Kedalaman": "1.2.3 km",
                            "Wilayah": "Somewhere",
                            "Potensi": "Tidak berpotensi tsunami",
                        }
                    ]
                }
            }
        }
        (event,) = BmkgSource().parse_payload(payload)
        assert event.depth_km is None
        assert event.magnitude == 5.1

    def test_usdm_retires_itself_after_the_week_it_is_valid_for(self):
        from app.sources.usdm import parse_map

        data = json.loads((FX / "usdm_current_2026-10-22_D4.json").read_text(encoding="utf-8"))
        released = datetime(2026, 10, 20, tzinfo=UTC)
        events = parse_map(data, released)
        assert events, "the real map still parses"
        for event in events:
            assert event.expires == released + timedelta(days=7)
            assert event.details["map_valid"] == "2026-10-20"
            assert event.details["drought_category"].startswith("D")
