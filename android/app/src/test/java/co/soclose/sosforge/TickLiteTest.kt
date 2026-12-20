package co.soclose.sosforge

import co.soclose.sosforge.core.alert.AlertPrefs
import co.soclose.sosforge.core.feed.FeedReducer
import co.soclose.sosforge.core.feed.FeedState
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.live.Protocol
import co.soclose.sosforge.core.live.ServerMessage
import co.soclose.sosforge.core.net.ApiVersion
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Lane P's lighter tick (`/ws?tick=lite`, feature `tick_lite`), against VERBATIM frames of lane P's
 * merged server (128127f) with its 33 live sources, captured 2026-10-27 13:14 UTC:
 * ws-lite.ndjson = snapshot, `sources`, two lite ticks; ws-bad-tick.ndjson = the refusal of `tick=full`.
 * Sizes measured on that capture, payload before compression: full tick 11 902 bytes, lite tick 265.
 */
class TickLiteTest {
    private val frames = Fixtures.text("ws-lite.ndjson").lines().filter { it.isNotBlank() }.map { Protocol.parse(it)!! }
    private val t0 = Fixtures.snapshotTime

    @Test fun a_lite_tick_has_no_source_list_and_a_sources_message_carries_it() {
        val snap = frames[0] as ServerMessage.Snapshot
        assertEquals(33, snap.sources.size)
        val src = frames[1] as ServerMessage.Sources
        assertEquals(33, src.sources.size)
        val tick = frames[2] as ServerMessage.Tick
        assertNull("absent means unchanged, not empty", tick.sources)
        assertTrue(tick.stats != null && tick.serverTimeMs != null)
    }

    @Test fun a_lite_tick_keeps_the_sources_and_a_sources_message_replaces_them() {
        var s = FeedState()
        frames.forEachIndexed { i, m -> s = FeedReducer.reduce(s, m, t0 + i * 1_000L).state }
        assertEquals("the lite ticks did not empty the list (0.1.2 read a missing list as none)", 33, s.sources.size)
        assertEquals(t0 + 3_000L, s.lastMessageAt)
        // a source goes down: the server says it in a `sources` message, before that second's tick
        val down = (frames[1] as ServerMessage.Sources).let { m -> m.copy(sources = m.sources.mapIndexed { i, h -> if (i == 0) h.copy(connected = false) else h }) }
        s = FeedReducer.reduce(s, down, t0 + 4_000L).state
        s = FeedReducer.reduce(s, frames[3], t0 + 4_100L).state
        assertFalse(s.sources.first().connected)
        assertEquals(33, s.sources.size)
    }

    @Test fun a_full_tick_still_replaces_the_list() {
        val full = Protocol.parse(Fixtures.wsLines.first { it.contains("\"type\": \"tick\"") || it.contains("\"type\":\"tick\"") })!! as ServerMessage.Tick
        assertTrue(full.sources!!.isNotEmpty())
        val s = FeedReducer.reduce(FeedState(), full, t0).state
        assertEquals(full.sources!!.size, s.sources.size)
    }

    @Test fun a_refused_tick_option_is_a_refusal() {
        val r = Protocol.parse(Fixtures.text("ws-bad-tick.ndjson").lines().first())
        assertEquals("bad_tick", (r as ServerMessage.Refused).code)
    }

    @Test fun the_app_asks_for_the_lite_tick_only_where_the_server_lists_it_and_never_after_a_refusal() {
        val places = listOf(Place("p", "Paris", 48.8566, 2.3522, 300, "search", countryCode = "FR"))
        val today = ApiVersion(null, listOf(ApiVersion.WS_ZONES, ApiVersion.SNAPSHOT_CHUNKED))
        val next = ApiVersion(null, today.features + ApiVersion.TICK_LITE)
        val origin = "https://sosforge.soclose.co"
        assertFalse("production today: the full tick", LiveUrl.url(origin, today, places, AlertPrefs(), foreground = false, refused = false)!!.contains("tick="))
        assertTrue(LiveUrl.url(origin, next, places, AlertPrefs(), foreground = false, refused = false)!!.endsWith("&tick=lite"))
        assertTrue(LiveUrl.url(origin, next, places, AlertPrefs(), foreground = true, refused = false)!!.contains("&tick=lite"))
        assertFalse("bad_tick then 1008: the next socket drops it", LiveUrl.url(origin, next, places, AlertPrefs(), foreground = false, refused = true)!!.contains("tick="))
        // a server with the lite tick but no zones (not deployed anywhere): the plain socket asks for it too
        assertEquals("wss://sosforge.soclose.co/ws?tick=lite", LiveUrl.url(origin, ApiVersion(null, listOf(ApiVersion.TICK_LITE)), places, AlertPrefs(), false, false))
        assertEquals("wss://sosforge.soclose.co/ws", LiveUrl.url(origin, ApiVersion.NONE, places, AlertPrefs(), false, false))
    }
}
