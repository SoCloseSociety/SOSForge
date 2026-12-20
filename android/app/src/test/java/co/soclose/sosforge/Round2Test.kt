package co.soclose.sosforge

import android.location.LocationManager
import co.soclose.sosforge.core.Here
import co.soclose.sosforge.core.alert.AlertRules
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.map.MapStyles
import co.soclose.sosforge.core.map.PackPlan
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosJson
import co.soclose.sosforge.core.sys.Fix
import co.soclose.sosforge.core.sys.LocateRules
import co.soclose.sosforge.core.update.LatestRelease
import co.soclose.sosforge.core.update.UpdateRules
import co.soclose.sosforge.core.update.UpdateState
import co.soclose.sosforge.feature.common.NearMe
import co.soclose.sosforge.feature.places.LocateFlow
import co.soclose.sosforge.feature.places.LocateStep
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LocateRulesTest {
    @Test fun every_outcome_of_use_my_location_has_its_own_state() {
        assertEquals(LocateStep.IDLE, LocateFlow.afterFix(Fix.Ok(1.0, 2.0, 0)))
        assertEquals(LocateStep.DENIED, LocateFlow.afterFix(Fix.Denied))
        assertEquals(LocateStep.LOCATION_OFF, LocateFlow.afterFix(Fix.LocationOff))
        assertEquals(LocateStep.FAILED, LocateFlow.afterFix(Fix.NoFix))
    }

    @Test fun a_refusal_is_for_good_only_once_android_stops_asking() {
        // first refusal: Android will ask again -> plain "refused"
        assertEquals(LocateStep.DENIED, LocateFlow.afterRefusal(askedBefore = false, systemWillAskAgain = false))
        assertEquals(LocateStep.DENIED, LocateFlow.afterRefusal(askedBefore = true, systemWillAskAgain = true))
        // asked before and no rationale any more: the system dialog will not show -> point to the settings
        assertEquals(LocateStep.DENIED_FOREVER, LocateFlow.afterRefusal(askedBefore = true, systemWillAskAgain = false))
    }

    @Test fun a_last_known_fix_is_used_at_once_when_recent_and_refused_when_old() {
        // a coarse fix half an hour old is the same town for a 50 km radius at least (Fold, 2026-10-27)
        assertTrue(LocateRules.recentEnough(60_000))
        assertTrue(LocateRules.recentEnough(29 * 60_000))
        assertFalse(LocateRules.recentEnough(31 * 60_000))
        assertTrue(LocateRules.usableFallback(29 * 60_000))
        assertFalse("an hour old fix may be another city", LocateRules.usableFallback(60 * 60_000))
        assertFalse(LocateRules.usableFallback(null))
        assertFalse("a fix from the future (clock change) is not trusted", LocateRules.usableFallback(-5))
    }

    @Test fun the_providers_are_asked_fused_first_and_only_when_enabled() {
        assertEquals(listOf(LocationManager.FUSED_PROVIDER, LocationManager.GPS_PROVIDER), LocateRules.providers(34) { it != LocationManager.NETWORK_PROVIDER })
        assertEquals(listOf(LocationManager.NETWORK_PROVIDER, LocationManager.GPS_PROVIDER), LocateRules.providers(29) { true })
        assertTrue(LocateRules.providers(34) { false }.isEmpty())
        // coarse grants are throttled to LOW_POWER: one 30 s wait for every provider together
        assertEquals(30_000L, LocateRules.TIMEOUT_MS)
    }
}

/**
 * The latest.json contract (tasks/todo.md, Round 2): NOT captured, lane G has not deployed it yet
 * (https://sosforge.soclose.co/download/latest.json answers 404); built from the contract's own example.
 */
class UpdateRulesTest {
    private val pinned = UpdateRules.PINNED_CERT_SHA256
    private fun rel(code: Int = 8, cert: String = pinned, url: String = "/download/sosforge-v0.1.3.apk", app: String = "co.soclose.sosforge", minSdk: Int = 26) =
        SosJson.decodeFromString(
            LatestRelease.serializer(),
            """{"app": "$app", "version": "0.1.3", "version_code": $code, "url": "$url", "size": 40000000, "sha256": "ab", "cert_sha256": "$cert", "min_sdk": $minSdk, "released": "2026-10-28", "notes": {"en": "x", "fr": "y"}}""",
        )

    private val origin = "https://sosforge.soclose.co"

    @Test fun a_newer_release_signed_by_the_same_key_is_offered_with_an_absolute_link() {
        val s = UpdateRules.decide(rel(), origin, myCode = 7, sdk = 34)
        assertTrue(s is UpdateState.Available)
        assertEquals("https://sosforge.soclose.co/download/sosforge-v0.1.3.apk", (s as UpdateState.Available).downloadUrl)
    }

    @Test fun the_same_or_an_older_version_is_up_to_date() {
        assertEquals(UpdateState.UpToDate, UpdateRules.decide(rel(code = 7), origin, 7, 34))
        assertEquals(UpdateState.UpToDate, UpdateRules.decide(rel(code = 6), origin, 7, 34))
    }

    @Test fun another_signer_is_never_offered_whatever_its_version() {
        val s = UpdateRules.decide(rel(code = 99, cert = "00".repeat(32)), origin, 7, 34)
        assertEquals(UpdateState.Refused(UpdateState.Why.OTHER_SIGNER), s)
        // the same digest written with colons and capitals is the same key
        val colons = pinned.uppercase().chunked(2).joinToString(":")
        assertTrue(UpdateRules.decide(rel(cert = colons), origin, 7, 34) is UpdateState.Available)
    }

    @Test fun another_app_an_android_too_old_or_a_cleartext_link_are_refused() {
        assertEquals(UpdateState.Refused(UpdateState.Why.OTHER_APP), UpdateRules.decide(rel(app = "co.soclose.other"), origin, 7, 34))
        assertEquals(UpdateState.Refused(UpdateState.Why.NEEDS_NEWER_ANDROID), UpdateRules.decide(rel(minSdk = 36), origin, 7, 34))
        assertEquals(UpdateState.Refused(UpdateState.Why.BAD_URL), UpdateRules.decide(rel(url = "http://evil.example/x.apk"), origin, 7, 34))
        // the emulator's host alias is a cleartext host in a DEBUG build only; a release refuses it
        val dev = UpdateRules.decide(rel(url = "/download/x.apk"), "http://10.0.2.2:8361", 7, 34)
        if (co.soclose.sosforge.core.net.DevHosts.OVERRIDE) assertTrue(dev is UpdateState.Available)
        else assertEquals(UpdateState.Refused(UpdateState.Why.BAD_URL), dev)
    }

    @Test fun production_answering_its_web_page_means_nothing_published_not_unreachable() {
        // captured from https://sosforge.soclose.co/download/latest.json on 2026-10-27: HTTP 200, text/html
        val html = Fixtures.text("latest-json-spa-fallback.html")
        assertEquals(UpdateState.NonePublished, UpdateRules.answer(200, "text/html", html).first)
        assertEquals(UpdateState.NonePublished, UpdateRules.answer(200, null, html).first)
        assertEquals(UpdateState.NonePublished, UpdateRules.answer(404, "text/html", "").first)
        assertEquals(UpdateState.Unreachable, UpdateRules.answer(502, "text/html", "").first)
        val (s, r) = UpdateRules.answer(200, "application/json", """{"app": "co.soclose.sosforge", "version": "0.1.3", "version_code": 8, "url": "/download/x.apk", "cert_sha256": "$pinned"}""")
        assertEquals(UpdateState.NotChecked, s)
        assertEquals(8, r!!.versionCode)
    }

    @Test fun a_dismissed_card_stays_hidden_for_that_version_only() {
        val s = UpdateRules.decide(rel(code = 8), origin, 7, 34)
        assertTrue(UpdateRules.showCard(s, dismissedCode = 0))
        assertFalse(UpdateRules.showCard(s, dismissedCode = 8))
        assertTrue(UpdateRules.showCard(UpdateRules.decide(rel(code = 9), origin, 7, 34), dismissedCode = 8))
        assertFalse(UpdateRules.showCard(UpdateState.UpToDate, 0))
    }
}

class PackPlanTest {
    private val athens = Place("ath", "Athens", 37.98, 23.73, 300)

    @Test fun the_world_is_zooms_0_to_3_and_a_300_km_place_stops_where_the_budget_says() {
        val specs = PackPlan.wanted(listOf(athens), listOf(MapStyles.DARK))
        val world = specs.first { it.placeId == null }
        // measured in the emulator's MapLibre database (2026-10-27): 0..4 was 133 MB with the unused relief
        // raster, 0..3 is about 47 MB of tiles
        assertEquals(0 to 3, world.minZoom to world.maxZoom)
        assertEquals(85L, PackPlan.tiles(PackPlan.WORLD, 0, 3))
        val place = specs.first { it.placeId == "ath" }
        // measured: Tokyo at 300 km, zooms 5..9 = 171 vector tiles, 8.1 MB
        assertEquals(9, place.maxZoom)
        assertTrue(PackPlan.tiles(place.bounds, 5, place.maxZoom) <= PackPlan.PLACE_TILE_BUDGET)
        assertTrue(PackPlan.tiles(place.bounds, 5, place.maxZoom + 1) > PackPlan.PLACE_TILE_BUDGET)
    }

    @Test fun a_small_radius_goes_deeper_a_large_one_shallower_never_past_12() {
        val small = PackPlan.placeMaxZoom(PackPlan.bounds(athens.copy(radiusKm = 50)))
        val large = PackPlan.placeMaxZoom(PackPlan.bounds(athens.copy(radiusKm = 1000)))
        assertTrue(small > 9)
        assertTrue(large < 9)
        assertTrue(small <= PackPlan.PLACE_MAX_ZOOM && large >= PackPlan.PLACE_MIN_ZOOM)
    }

    @Test fun a_removed_place_or_a_new_radius_drops_its_pack() {
        val before = PackPlan.wanted(listOf(athens)).map { it.key }.toSet()
        val (drop, create) = PackPlan.diff(before, PackPlan.wanted(emptyList()))
        assertEquals(setOf("place:ath:300|dark", "place:ath:300|light"), drop)
        assertTrue(create.isEmpty())
        val (drop2, create2) = PackPlan.diff(before, PackPlan.wanted(listOf(athens.copy(radiusKm = 100))))
        assertEquals(2, drop2.size)
        assertEquals(setOf("place:ath:100|dark", "place:ath:100|light"), create2.map { it.key }.toSet())
    }

    @Test fun a_pack_downloaded_with_another_definition_is_replaced_not_kept() {
        val wanted = PackPlan.wanted(listOf(athens))
        val keys = wanted.map { it.key }.toSet()
        // the 0.1.2 test build downloaded the world at 0..4: same key, other zooms -> dropped AND created again
        val old = mapOf("world|dark" to PackPlan.defOf(MapStyles.DARK, 0, 4))
        val (drop, create) = PackPlan.diff(keys, wanted, old)
        assertEquals(setOf("world|dark"), drop)
        assertEquals(listOf("world|dark"), create.map { it.key })
        // the same definition is left alone
        val same = wanted.associate { it.key to PackPlan.defOf(it) }
        assertEquals(emptySet<String>() to emptyList<PackPlan.Spec>(), PackPlan.diff(keys, wanted, same))
    }

    @Test fun with_our_style_copy_the_world_goes_to_zoom_4_and_the_remote_style_stays_pinned() {
        val specs = PackPlan.wanted(listOf(athens), listOf(MapStyles.DARK), stripped = setOf(MapStyles.DARK))
        val world = specs.first { it.key == "world|dark" }
        assertEquals(MapStyles.local(MapStyles.DARK), world.style)
        assertEquals(0 to 4, world.minZoom to world.maxZoom)
        assertEquals(MapStyles.local(MapStyles.DARK), specs.first { it.placeId == "ath" }.style)
        val pin = specs.first { it.key == "style|dark" }
        assertEquals(MapStyles.DARK, pin.style)
        assertEquals(0 to 0, pin.minZoom to pin.maxZoom)
        // the copy arriving changes the world pack's definition: it is replaced, not kept
        val before = PackPlan.wanted(listOf(athens), listOf(MapStyles.DARK)).associate { it.key to PackPlan.defOf(it) }
        val (drop, create) = PackPlan.diff(before.keys, specs, before)
        assertTrue("world|dark" in drop && create.any { it.key == "world|dark" } && create.any { it.key == "style|dark" })
        assertTrue(".invalid: no network ever answers for the copy", MapStyles.local(MapStyles.LIGHT).startsWith("https://sosforge-offline.invalid/"))
    }

    @Test fun bounds_stay_inside_the_mercator_band_and_the_antimeridian() {
        val b = PackPlan.bounds(Place("f", "Fiji", -17.7, 179.9, 600))
        assertTrue(b.east <= 180.0 && b.west >= -180.0)
        val n = PackPlan.bounds(Place("s", "Svalbard", 84.0, 15.0, 600))
        assertTrue(n.north <= 85.0)
    }
}

/** The two OpenFreeMap styles as served on 2026-10-27 (fixtures style-dark.json, style-positron.json, verbatim). */
class StyleStripTest {
    @Test fun the_unused_relief_raster_goes_and_every_layer_keeps_its_source() {
        for (name in listOf("style-dark.json", "style-positron.json")) {
            val raw = Fixtures.text(name)
            val before = SosJson.parseToJsonElement(raw) as kotlinx.serialization.json.JsonObject
            assertTrue("ne2_shaded" in (before["sources"] as kotlinx.serialization.json.JsonObject).keys)
            val after = SosJson.parseToJsonElement(co.soclose.sosforge.core.map.StyleStrip.strip(raw)!!) as kotlinx.serialization.json.JsonObject
            assertEquals(setOf("openmaptiles"), (after["sources"] as kotlinx.serialization.json.JsonObject).keys)
            // nothing else touched: same layers, sprite and glyphs
            assertEquals(before["layers"], after["layers"])
            assertEquals(before["sprite"], after["sprite"])
            assertEquals(before["glyphs"], after["glyphs"])
        }
    }

    @Test fun anything_that_is_not_a_style_is_refused() {
        assertNull(co.soclose.sosforge.core.map.StyleStrip.strip(Fixtures.text("latest-json-spa-fallback.html")))
        assertNull(co.soclose.sosforge.core.map.StyleStrip.strip("""{"version": 8, "sources": {}, "layers": [{"id": "x", "source": "missing"}]}"""))
    }
}

class NearMeTest {
    private val now = Fixtures.snapshotTime
    private val events = Fixtures.snapshot.events
    private val athens = Place("ath", "Athens", 37.98, 23.73, 300, countryCode = "GR")

    @Test fun no_position_and_no_place_means_the_world_by_default() {
        assertFalse(NearMe.defaultNear(NearMe.points(emptyList(), null)))
        assertTrue(NearMe.defaultNear(NearMe.points(emptyList(), Here(37.98, 23.73, now))))
        assertTrue(NearMe.defaultNear(NearMe.points(listOf(athens), null)))
    }

    @Test fun near_keeps_the_reach_and_the_countries_and_nothing_else() {
        val near = NearMe.near(events, listOf(athens))
        assertTrue(near.isNotEmpty())
        near.forEach { e ->
            if (e.hasPosition) assertTrue(Geo.distanceKm(athens, e)!! <= Geo.reachKm(athens, e))
            else assertEquals("GR", e.countryCode)
        }
    }

    @Test fun a_severe_event_far_away_is_still_counted_in_the_near_view() {
        val far = Fixtures.real().copy(id = "far:tsunami", lat = -20.0, lon = -175.0, severity = "severe", tsunami = true, ongoing = true, expires = null)
        val list = NearMe.elsewhereSevere(events + far, listOf(athens), now)
        assertTrue(list.any { it.id == "far:tsunami" })
        assertTrue(list.all { AlertRules.rankOf(it) >= Severity.SEVERE.rank && !NearMe.isNear(it, listOf(athens)) })
    }

    @Test fun here_joins_the_zones_only_while_on_screen() {
        val here = Here(35.68, 139.76, now, "JP")
        val zoned = LiveUrl.zonePlaces(listOf(athens), here)
        assertEquals(2, zoned.size)
        assertEquals(LiveUrl.HERE_ID, zoned.last().id)
        assertNull(LiveUrl.zonePlaces(emptyList(), null).firstOrNull())
    }
}
