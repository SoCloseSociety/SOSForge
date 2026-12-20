"""Every source the product actually runs must carry the credit its agency asks for.

Reading these feeds is free. Twelve of them require attribution in return, and
until 2026-12-20 the live feed showed none: `/api/sources` carried health and
nothing else, while the place report and the climate panel each carried a
proper "Attribution and licence" block. The feed is the product.

These tests are the gate that keeps a source from shipping without one, in the
same spirit as `make check-env`: the code is the count, not a human's memory.
The strings themselves are transcribed in `app/sources/licences.py` from
`tasks/spec-licences-sources.md`, which quotes each licence verbatim with the
date it was read. A test here asserts a credit is PRESENT and, for the handful
the audit calls out by name, that it is the RIGHT one -- it cannot and does not
re-derive a licence.
"""

from __future__ import annotations

from app.main import build_sources
from app.sources.base import LABELS
from app.sources.licences import LICENCES, licence_for, licence_payload


class TestEverySourceHasOne:
    def test_every_source_the_app_builds_carries_a_licence(self):
        """The invariant that matters: not "every key in a table" but every
        source actually constructed and polled. `felt` is why this is phrased
        against `build_sources()` -- it is a real supervised source with a
        health row, it shows in `/api/sources`, and it was absent from both
        LABELS and the licence table because it held its own label privately."""
        built = sorted(s.name for s in build_sources())
        missing = [name for name in built if licence_for(name) is None]
        assert missing == [], f"these sources run with no licence recorded: {missing}"

    def test_the_label_map_and_the_licence_table_name_the_same_sources(self):
        assert set(LABELS) == set(LICENCES), (
            "LABELS and LICENCES disagree: "
            f"only in LABELS={sorted(set(LABELS) - set(LICENCES))}, "
            f"only in LICENCES={sorted(set(LICENCES) - set(LABELS))}"
        )

    def test_every_entry_is_filled_in(self):
        for name, lic in LICENCES.items():
            assert lic.licence.strip(), f"{name}: no licence name"
            assert lic.terms_url.startswith("http"), f"{name}: terms_url is not a URL"
            # `credit=None` is allowed, "" is not: the first says "none
            # required", the second says someone left it blank.
            assert lic.credit is None or lic.credit.strip(), f"{name}: blank credit"
            assert lic.commercial in {"yes", "no", "unknown"}, f"{name}: {lic.commercial}"


class TestTheStringsTheAuditCallsOutByName:
    def test_geofon_credits_the_centre_by_its_current_name(self):
        """GFZ renamed. The old "GFZ German Research Centre for Geosciences"
        appears nowhere on the live site, and a credit naming a body that no
        longer exists under that name is a defective attribution, which is a
        licence breach rather than a typo."""
        credit = LICENCES["geofon"].credit or ""
        assert "GFZ Helmholtz Centre for Geosciences" in credit
        assert "German Research Centre" not in credit

    def test_the_environment_agency_string_is_byte_exact(self):
        """OGL publishes the wording. It starts lower-case and ends "(Beta)",
        and tidying either is no longer the attribution that was granted."""
        assert LICENCES["ukea"].credit == (
            "this uses Environment Agency flood and river level data from the "
            "real-time data API (Beta)"
        )

    def test_meteoalarm_keeps_the_en_dash_it_publishes(self):
        """U+2013, not a hyphen, and not the em dash this project bans
        everywhere else. It is published that way, so it is reproduced that
        way."""
        assert LICENCES["meteoalarm"].credit == "EUMETNET \u2013 MeteoAlarm"

    def test_no_credit_smuggles_in_an_em_dash(self):
        """The project rule, checked where a verbatim string could excuse
        breaking it. U+2013 is allowed because an agency published one;
        U+2014 is not."""
        offenders = [n for n, lic in LICENCES.items() if "\u2014" in (lic.credit or "")]
        assert offenders == []

    def test_the_drought_monitor_credit_is_the_current_page(self):
        """The one source whose credit is mandatory, and the one whose stored
        credit was found wrong: it said "the United States Department of
        Agriculture" and "the National Aeronautics and Space Administration",
        and omitted the `via` URL the page requires."""
        credit = LICENCES["usdm"].credit or ""
        assert "U.S. Department of Agriculture" in credit
        assert "and NASA" in credit
        assert "via https://droughtmonitor.unl.edu" in credit
        assert "United States Department of Agriculture" not in credit
        assert "National Aeronautics and Space Administration" not in credit

    def test_the_japanese_credits_are_the_jma_wording(self):
        for name in ("jma", "jma-tsunami", "jma-volcano"):
            assert "出典：気象庁ホームページ" in (LICENCES[name].credit or ""), name


class TestWhatMayBeSold:
    def test_the_split_is_the_one_the_audit_reached(self):
        """CLAUDE.md states 20 of the 33 enabled sources permit commercial
        redistribution and 13 do not. If this drifts, one of the two is wrong
        and a paid tier is being planned on a false count."""
        enabled = {s.name for s in build_sources()}
        # `felt` rides on EMSC's grant and was added after that count was
        # written, so it is excluded to compare like with like.
        enabled.discard("felt")
        yes = [n for n in enabled if LICENCES[n].commercial == "yes"]
        not_yes = [n for n in enabled if LICENCES[n].commercial != "yes"]
        assert len(yes) == 20, sorted(yes)
        assert len(not_yes) == 13, sorted(not_yes)

    def test_nothing_is_sellable_without_a_terms_url_to_point_at(self):
        for name, lic in LICENCES.items():
            if lic.commercial == "yes":
                assert lic.terms_url.startswith("http"), name

    def test_an_unknown_grant_is_never_recorded_as_permission(self):
        """Absence of a prohibition is not a grant. Any source whose licence
        reads "terms not found" must NOT be marked sellable."""
        for name, lic in LICENCES.items():
            if "terms not found" in lic.licence:
                assert lic.commercial != "yes", name


class TestWhatTheApiServes:
    def test_the_payload_carries_what_a_client_needs_to_credit(self):
        payload = licence_payload("geofon")
        assert payload is not None
        assert set(payload) == {
            "licence",
            "credit",
            "terms_url",
            "commercial",
            "modified",
            "note",
        }
        assert payload["modified"] is True

    def test_an_unknown_source_yields_none_not_an_empty_shell(self):
        """A client must be able to tell "no credit required" (credit: null
        inside a real payload) from "we have no idea" (no payload at all).
        Collapsing the two would let a source with unknown terms render as one
        that needs no attribution."""
        assert licence_payload("a_source_from_the_future") is None

    def test_modification_is_disclosed_everywhere(self):
        """GDACS, JMA and Meteoalarm each require that changes be indicated,
        and this product re-derives severity, dedupes across sources and
        withdraws events the agency still lists. There is no source we pass
        through untouched, so a False here would be a claim we cannot make."""
        assert all(lic.modified for lic in LICENCES.values())


class TestTheRouteAClientReads:
    """`/api/licences` exists because the footer's rows come from the
    websocket tick, and a tick happens every second: ~400 bytes a source times
    34 sources is 13 KB/s per connected client on a feed whose whole promise is
    keeping up. The first deploy of this lane put the licence only on
    `/api/sources`, the panel showed nothing on the live site, and every test
    passed -- they all injected the field by hand."""

    def _client(self):
        from starlette.testclient import TestClient

        from app.main import app

        # deliberately NOT `with`: entering the lifespan starts the sources.
        return TestClient(app)

    def test_it_serves_every_source(self):
        body = self._client().get("/api/licences").json()
        assert body["version"] == 1
        assert set(body["licences"]) == set(LICENCES)
        assert body["licences"]["geofon"]["credit"]

    def test_it_is_cacheable_and_revalidates_to_304(self):
        client = self._client()
        first = client.get("/api/licences")
        assert first.status_code == 200
        etag = first.headers["etag"]
        assert "max-age" in first.headers["cache-control"]
        again = client.get("/api/licences", headers={"If-None-Match": etag})
        assert again.status_code == 304

    def test_the_tick_still_carries_no_licence(self):
        """The reason this route exists. If a licence ever appears in the
        health snapshot, every connected client starts paying for it once a
        second."""
        from app.sources.base import SourceHealth

        assert "licence" not in SourceHealth("emsc").snapshot()
