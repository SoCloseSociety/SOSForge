"""Round 3, lane B2: the two new routes, the store, and the privacy of a log.

`TestClient(app)` without a `with` block does NOT run the lifespan, so no
source is started and no network is touched: every route here is answered by
the module-level objects alone.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import alert_rules as rules
from app import stats as internal_stats
from app.core import privacy
from app.core.config import settings
from app.main import FEATURES, app
from app.models.event import Event, Kind, Severity
from app.store.ring import EventStore

client = TestClient(app)


# One alert has ONE issue time, however often it is listed. Stamping each copy
# with now() made a run that crossed a second a real revision (the fingerprint
# is to the second), and the store tests below failed once in a while.
ISSUED = datetime.now(UTC)


def warning(event_id: str, **kw) -> Event:
    base = {
        "id": event_id,
        "source": event_id.split(":")[0],
        "source_id": event_id.split(":")[-1],
        "kind": Kind.STORM,
        "time": ISSUED,
        "severity": Severity.SEVERE,
        "ongoing": True,
        "place": "coast",
    }
    base.update(kw)
    return Event(**base)


class TestAlertRules:
    def test_it_serves_the_very_bytes_the_clients_vendor(self):
        """A client that refreshes from the network and a client reading its
        own copy must not end up with different rules."""
        answer = client.get("/api/alert-rules")
        assert answer.status_code == 200
        assert answer.text == rules.table_json()
        assert answer.json()["version"] == rules.VERSION

    def test_it_carries_an_etag_a_version_and_a_short_cache(self):
        answer = client.get("/api/alert-rules")
        assert answer.headers["etag"]
        assert answer.headers["x-alert-rules-version"] == str(rules.VERSION)
        assert "max-age" in answer.headers["cache-control"]
        again = client.get("/api/alert-rules", headers={"If-None-Match": answer.headers["etag"]})
        assert again.status_code == 304

    def test_the_feature_is_declared(self):
        assert "alert_rules" in FEATURES
        assert "alert_rules" in client.get("/api/version").json()["features"]


class TestInternalStats:
    def test_no_token_configured_means_the_route_does_not_exist(self, monkeypatch):
        """404, not 500 and not an open endpoint: a deployment that never set
        a token publishes nothing."""
        monkeypatch.setattr(settings, "stats_token", "")
        assert client.get("/api/v1/internal/stats").status_code == 404
        assert (
            client.get(
                "/api/v1/internal/stats", headers={"Authorization": "Bearer anything"}
            ).status_code
            == 404
        )

    def test_a_missing_or_wrong_token_is_401(self, monkeypatch):
        monkeypatch.setattr(settings, "stats_token", "s3cret")
        assert client.get("/api/v1/internal/stats").status_code == 401
        bad = client.get("/api/v1/internal/stats", headers={"Authorization": "Bearer nope"})
        assert bad.status_code == 401
        assert (
            client.get(
                "/api/v1/internal/stats", headers={"Authorization": "Basic s3cret"}
            ).status_code
            == 401
        )

    def test_the_contract_shape_exactly(self, monkeypatch):
        monkeypatch.setattr(settings, "stats_token", "s3cret")
        answer = client.get("/api/v1/internal/stats", headers={"Authorization": "Bearer s3cret"})
        assert answer.status_code == 200
        assert answer.headers["cache-control"] == "no-store"
        body = answer.json()
        assert list(body) == [
            "contract_version",
            "generated_at",
            "product",
            "page_loads_24h",
            "page_loads_30d",
            "sockets_open",
            "sockets_peak_24h",
            "apk_downloads_total",
            "apk_downloads_30d",
            "apk_version_live",
            "events_ingested_since_start",
            "events_last_24h",
            "sources_up",
            "sources_total",
            "sources_down",
            "uptime_seconds",
            "api_version",
            "app_version",
        ]
        assert body["contract_version"] == 1
        assert body["product"] == "sosforge"
        assert datetime.fromisoformat(body["generated_at"]).tzinfo is not None
        # under 2 KB, so a poller can read it as often as it likes
        assert len(answer.content) < 2048

    def test_what_is_unknown_is_null_and_never_zero(self, monkeypatch):
        """A zero is a claim ("nobody came"). This product does not make
        claims it cannot support, and a restart must not read as a
        collapse."""
        monkeypatch.setattr(settings, "stats_token", "s3cret")
        # a fresh process, whatever the rest of the suite has already poked
        from app import main as main_module

        monkeypatch.setattr(internal_stats, "counters", internal_stats.Counters())
        monkeypatch.setattr(main_module, "sources", [])
        body = client.get(
            "/api/v1/internal/stats", headers={"Authorization": "Bearer s3cret"}
        ).json()
        # nginx serves the shell and /download/ itself, so the API observes
        # neither; and nothing here has been up for 24 h or 30 d
        assert body["page_loads_24h"] is None
        assert body["page_loads_30d"] is None
        assert body["apk_downloads_total"] is None
        assert body["apk_downloads_30d"] is None
        assert body["events_last_24h"] is None
        # before the lifespan has built them, "0 of 0 up" would be a claim
        # about a tracker that has not started reading anything yet
        assert body["sources_up"] is None and body["sources_down"] is None
        assert body["sources_total"] is None

    def test_sources_down_is_codes_never_a_sentence(self, monkeypatch):
        monkeypatch.setattr(settings, "stats_token", "s3cret")

        class Fake:
            def __init__(self, name, up):
                self.name = name
                self.health = type("H", (), {"connected": up})()

        from app import main as main_module

        monkeypatch.setattr(
            main_module, "sources", [Fake("usgs", True), Fake("jma-tsunami", False)]
        )
        body = client.get(
            "/api/v1/internal/stats", headers={"Authorization": "Bearer s3cret"}
        ).json()
        assert body["sources_total"] == 2 and body["sources_up"] == 1
        assert body["sources_down"] == ["jma-tsunami"]
        assert all(code == code.lower() and " " not in code for code in body["sources_down"])

    def test_a_windowed_counter_is_null_until_its_window_is_covered(self):
        counters = internal_stats.Counters()
        now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC).timestamp()
        counters.page_loads.hit(now)
        assert counters.page_loads.window(24, now) == 1
        # one hour of uptime says nothing about twenty-four
        assert internal_stats._windowed(1, 24, uptime_seconds=3600) is None
        assert internal_stats._windowed(1, 24, uptime_seconds=86400) == 1

    def test_the_hourly_buckets_forget_the_oldest(self):
        counter = internal_stats.HourlyCounter(keep_hours=3)
        base = datetime(2026, 12, 20, 0, 0, tzinfo=UTC).timestamp()
        for hour in range(10):
            counter.hit(base + hour * 3600)
        assert counter.total == 10
        assert counter.window(3, base + 9 * 3600) == 3
        assert len(counter._buckets) <= 4

    def test_the_socket_peak_is_a_peak_not_a_sample(self):
        peaks = internal_stats.PeakCounter()
        now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC).timestamp()
        for value in (3, 41, 2):
            peaks.sample(value, now)
        assert peaks.peak(24, now) == 41

    def test_no_identifier_of_any_kind_is_kept(self):
        """SOSForge sets no cookie and does no tracking, and both nginx
        layers log without an IP on purpose. A counter is not where that
        stops being true."""
        counters = internal_stats.Counters()
        counters.page_loads.hit()
        counters.apk_downloads.hit()
        counters.sample_sockets(7)
        blob = json.dumps(
            {
                "page": counters.page_loads.__dict__,
                "apk": counters.apk_downloads.__dict__,
                "sockets": counters.sockets.__dict__,
            },
            default=str,
        )
        # every stored key is an hour bucket or a plain integer
        assert "." not in blob.replace("keep_hours", "").replace("_buckets", "")


class TestTheStoreStopsRewritingWhatItAlreadyHolds:
    """The WMO aggregate lists one CAP alert ONCE PER LANGUAGE (measured on
    the live feed, 2026-12-20: 11 of 47 top-tier ids listed twice, 384 of
    3006 across the whole aggregate). Both copies were emitted every cycle,
    so the store journaled two revisions per cycle for ever and told every
    open tab twice."""

    def _cycle(self, store: EventStore) -> None:
        store.upsert(warning("wmo:es-1", title="Extreme coastalevent warning"))
        store.upsert(warning("wmo:es-1", title="Aviso de costeros de nivel rojo"))

    def test_a_version_already_held_is_not_a_revision(self):
        store = EventStore(persist=False)
        self._cycle(store)  # first cycle: one insert and one real revision
        before = store.version
        for _ in range(5):
            self._cycle(store)
        assert store.version == before
        # one of the two copies each cycle is the one currently stored (the
        # plain fingerprint noop); the other is the version held before it
        assert store.relisted == 5
        assert store.get("wmo:es-1").revision == 1

    def test_but_an_upgrade_is_never_swallowed(self):
        """Narrow on purpose: the four fields that decide whether an alert is
        in force and how loudly are checked before anything is refused."""
        store = EventStore(persist=False)
        self._cycle(store)
        _, action = store.upsert(
            warning("wmo:es-1", title="Extreme coastalevent warning", severity=Severity.EXTREME)
        )
        assert action == "update"
        # ... and so is a change of end, or of the tsunami flag
        store2 = EventStore(persist=False)
        self._cycle(store2)
        later = datetime.now(UTC) + timedelta(hours=6)
        _, action = store2.upsert(
            warning("wmo:es-1", title="Extreme coastalevent warning", expires=later)
        )
        assert action == "update"

    def test_the_journal_stops_growing(self, tmp_path):
        store = EventStore(data_dir=tmp_path, persist=True)
        self._cycle(store)
        journal = next(tmp_path.glob("events-*.jsonl"))
        after_first = len(journal.read_text().splitlines())
        for _ in range(10):
            self._cycle(store)
        assert len(journal.read_text().splitlines()) == after_first

    def test_the_memory_leaves_with_the_event(self):
        store = EventStore(persist=False)
        self._cycle(store)
        assert "wmo:es-1" in store._held
        store.remove(["wmo:es-1"], "cancelled")
        assert "wmo:es-1" not in store._held


class TestJournalHygiene:
    def test_a_copy_of_a_journal_is_a_journal(self, tmp_path):
        """The glob was `events-*.jsonl`, so eight `.jsonl.bak` copies on
        production -- 46 MB, 37% of the volume -- were never purged."""
        old = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%d")
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        for name in (
            f"events-{old}.jsonl",
            f"events-{old}.jsonl.bak",
            f"events-{old}.jsonl.gz",
            f"events-{today}.jsonl",
            f"events-{today}.jsonl.bak",
        ):
            (tmp_path / name).write_text("{}\n")
        store = EventStore(data_dir=tmp_path, persist=True)
        gone = sorted(p.name for p in store.purge_journals(7))
        assert gone == [f"events-{old}.jsonl", f"events-{old}.jsonl.bak", f"events-{old}.jsonl.gz"]

    def test_nothing_else_in_the_data_directory_is_ever_touched(self, tmp_path):
        """A source memory, the zone cache and the CAP cache live here too."""
        for name in (
            "nws-zones.json",
            "wmo-cap.json",
            "memory-phivolcs.json",
            "events-backup.jsonl",
            "events-2026-13-99.jsonl",
        ):
            (tmp_path / name).write_text("{}")
        store = EventStore(data_dir=tmp_path, persist=True)
        assert store.purge_journals(0) == []
        assert len(list(tmp_path.iterdir())) == 5


class TestThePrivacyOfALog:
    def test_the_per_address_cap_no_longer_names_a_person(self, caplog):
        """It was the one line in the whole backend writing an identifier of
        a person to a log, on the `sosforge` logger that `RedactPlaces` does
        not cover."""
        name = privacy.pseudonym("203.0.113.47")
        assert "203.0.113" not in name and name.startswith("client#")
        assert privacy.pseudonym("203.0.113.47") == name  # stable in-process
        assert privacy.pseudonym("203.0.113.48") != name  # and tells two apart
        assert privacy.pseudonym(None) == "unknown"
        with caplog.at_level(logging.WARNING, logger="sosforge"):
            logging.getLogger("sosforge").warning(
                "websocket refused: %s is already at the per-address cap",
                privacy.pseudonym("203.0.113.47"),
            )
        assert "203.0.113.47" not in caplog.text

    def test_the_salt_is_not_the_empty_string(self):
        """An unsalted digest of an IPv4 is the address in another alphabet:
        the whole space is 4.3 billion hashes."""
        assert len(privacy._SALT) >= 16


class TestTheWebsocketAndTheRestReadAlike:
    def test_an_unzoned_socket_reports_unplaced_as_null(self):
        """`send_snapshot` set it whenever a scope existed, while the REST
        full read guards it with `scope.zoned`: a `kinds=`-only socket got
        `{"dropped": 0, "delivered": 0}` where REST gives `null`."""
        with client.websocket_connect("/ws?kinds=earthquake") as socket:
            snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["scope"] is not None
        assert snapshot["unplaced"] is None
        rest = client.get("/api/events?kinds=earthquake").json()
        assert rest["unplaced"] is None

    def test_a_zoned_socket_still_reports_the_count(self):
        url = "/ws?zones=48.85,2.35,100"
        with client.websocket_connect(url) as socket:
            snapshot = socket.receive_json()
        assert snapshot["unplaced"] == {"dropped": 0, "delivered": 0}
        rest = client.get("/api/events?lat=48.85&lon=2.35&radius_km=100").json()
        assert set(rest["unplaced"]) == set(snapshot["unplaced"])


class TestFeltReportsAreSupervised:
    def test_it_is_a_source_with_a_health_row(self):
        """It had none, so despite its own enable flag it appeared in neither
        `/api/sources` nor `/readyz`: an enrichment dead for a week looked
        exactly like one that was working."""
        from app.felt_watch import FeltReportSource
        from app.sources.base import Source

        source = FeltReportSource(lambda _id: None)
        assert isinstance(source, Source)
        assert source.name == "felt"
        snapshot = source.health.snapshot()
        assert snapshot["name"] == "felt" and snapshot["label"] == "EMSC felt reports"
        assert snapshot["connected"] is False

    @pytest.mark.asyncio
    async def test_a_failed_cycle_is_counted_and_retried_not_fatal(self, monkeypatch):
        from app.felt_watch import FeltReportSource

        source = FeltReportSource(lambda _id: None)
        calls = {"n": 0}

        async def boom(_client):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("seismicportal is down")
            raise KeyboardInterrupt  # end the loop from inside the test

        monkeypatch.setattr(source.cache, "poll", boom)
        monkeypatch.setattr(source.cache, "poll_seconds", 0.0)
        with pytest.raises(KeyboardInterrupt):
            await source.run(lambda _event: None)
        assert calls["n"] == 2
        assert source.health.errors == 1
        assert "seismicportal is down" in (source.health.last_error or "")

    def test_the_source_list_carries_it(self):
        from app.main import build_sources

        assert settings.enable_felt_reports
        assert "felt" in {s.name for s in build_sources()}
