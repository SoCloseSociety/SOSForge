package co.soclose.sosforge

import co.soclose.sosforge.core.alert.AlertPrefs
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.live.IdleBeat
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.live.LinkRules
import co.soclose.sosforge.core.live.LiveClient
import co.soclose.sosforge.core.live.Protocol
import co.soclose.sosforge.core.live.ServerMessage
import co.soclose.sosforge.core.live.Wakeup
import co.soclose.sosforge.core.live.Watchdog
import co.soclose.sosforge.core.net.ApiVersion
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger

/**
 * The off-screen socket (`tick=idle`): the radio sleeps, the product rule does not. On the owner's phone,
 * 2026-12-28: 13 516 packets received in 3 h 49, the mobile radio on 73 % of the time.
 */
class TickIdleTest {
    private val origin = "https://sosforge.soclose.co"
    private val places = listOf(Place("p", "Athens", 37.98, 23.73, 300))
    private val old = ApiVersion(null, listOf(ApiVersion.WS_ZONES, ApiVersion.SNAPSHOT_CHUNKED, ApiVersion.TICK_LITE))
    private val new = ApiVersion(null, old.features + ApiVersion.TICK_IDLE)
    private fun url(v: ApiVersion, fg: Boolean, refused: Boolean = false, step: Int = 0) =
        LiveUrl.url(origin, v, places, AlertPrefs(), fg, refused, step)!!

    // ------------------------------------------------------------ negotiation

    @Test fun off_screen_asks_for_the_rare_beat_and_on_screen_never_does() {
        assertTrue(url(new, fg = false).endsWith("&chunks=1&tick=idle"))
        assertTrue(url(new, fg = true).endsWith("&chunks=1&tick=lite"))
    }

    @Test fun an_older_server_gets_exactly_what_0_1_4_sent() {
        assertTrue(url(old, fg = false).endsWith("&chunks=1&tick=lite"))
        assertFalse(url(old, fg = false).contains("idle"))
        assertEquals("wss://sosforge.soclose.co/ws", LiveUrl.url(origin, ApiVersion.NONE, places, AlertPrefs(), false, false))
    }

    @Test fun a_refusal_drops_it_and_a_network_that_forgets_shortens_it() {
        assertFalse(url(new, fg = false, refused = true).contains("tick="))
        assertTrue(url(new, fg = false, step = 1).endsWith("&tick=idle&beat=120"))
        assertTrue(url(new, fg = false, step = 2).endsWith("&tick=idle&beat=50"))
        assertTrue("past the last step: a tick a second, as before", url(new, fg = false, step = 3).endsWith("&tick=lite"))
    }

    @Test fun the_step_moves_after_two_early_deaths_and_one_survival_forgives() {
        var t = IdleBeat.died(IdleBeat.Track())
        assertEquals(0, t.step)
        t = IdleBeat.died(IdleBeat.proved(t))
        assertEquals("a beat was heard in between", 0, t.step)
        assertEquals(IdleBeat.Track(step = 1), IdleBeat.died(t))
    }

    @Test fun only_a_death_noticed_on_time_accuses_the_network() {
        assertTrue("silent past the limit", IdleBeat.counts(1_000, 1_000, 240_000, 272_000))
        assertTrue("a proxy closed it after 60 s", IdleBeat.counts(1_000, 1_000, 240_000, 61_000))
        assertFalse("at once: the server, not a timeout", IdleBeat.counts(1_000, 1_000, 240_000, 3_000))
        assertFalse("noticed an hour later: that was Doze", IdleBeat.counts(1_000, 1_000, 240_000, 3_600_000))
        assertFalse("not an idle socket", IdleBeat.counts(1_000, 1_000, 0, 30_000))
    }

    // ------------------------------------------------------------ the promise, and the watchdog

    @Test fun the_beat_is_read_from_the_server_and_nonsense_is_no_promise() {
        assertEquals(240, (Protocol.parse("""{"type":"snapshot","events":[],"beat_s":240}""") as ServerMessage.Snapshot).beatS)
        assertEquals(50, (Protocol.parse("""{"type":"tick","beat_s":50}""") as ServerMessage.Tick).beatS)
        for (bad in listOf("0", "-5", "86400", "\"x\"", "null", "{}")) {
            assertNull(bad, (Protocol.parse("""{"type":"tick","beat_s":$bad}""") as ServerMessage.Tick).beatS)
        }
        assertNull((Protocol.parse("""{"type":"tick"}""") as ServerMessage.Tick).beatS)
    }

    @Test fun the_silence_limit_follows_the_promise() {
        assertEquals(15_000L, Watchdog.silenceLimitMs(0))
        assertEquals(270_000L, Watchdog.silenceLimitMs(240_000))
        assertFalse(Watchdog.isDead(true, 1_000, 500, 271_000, beatMs = 240_000))
        assertTrue(Watchdog.isDead(true, 1_000, 500, 271_001, beatMs = 240_000))
        assertTrue("without a promise the strict rule stays", Watchdog.isDead(true, 1_000, 500, 16_001))
    }

    @Test fun an_idle_link_is_never_called_live() {
        assertEquals(Link.WATCHING, LinkRules.status(true, 10_000, 9_000, 10_001, true, true, beatMs = 240_000))
        assertEquals(Link.WATCHING, LinkRules.status(true, 10_000, 9_000, 280_000, true, true, beatMs = 240_000))
        assertEquals(Link.RECONNECTING, LinkRules.status(true, 10_000, 9_000, 280_001, true, true, beatMs = 240_000))
        assertEquals("a network known to be gone wins", Link.OFFLINE, LinkRules.status(true, 10_000, 9_000, 10_001, true, false, beatMs = 240_000))
    }

    @Test fun an_outage_costs_one_attempt_a_minute_off_screen_and_nothing_changes_on_screen() {
        assertEquals(15_000L, Watchdog.retryDelayMs(5, false, 0.0, idle = true))
        assertEquals(60_000L, Watchdog.retryDelayMs(6, false, 0.0, idle = true))
        assertEquals(15_000L, Watchdog.retryDelayMs(6, false, 0.0))
    }

    // ------------------------------------------------------------ the real client, on a real socket

    private val server = MockWebServer()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val http = OkHttpClient()

    @After fun close() {
        scope.cancel()
        http.dispatcher.executorService.shutdownNow()
        runCatching { server.shutdown() }
    }

    private class Wakes : Wakeup {
        val alarms = CopyOnWriteArrayList<Long?>()
        val held = AtomicInteger(0)
        @Volatile var releasedAfterAlert = false
        override fun hold(ms: Long) { held.incrementAndGet() }
        override fun release() { releasedAfterAlert = true }
        override fun alarmIn(ms: Long?) { alarms += ms }
    }

    private fun accept(onOpen: (WebSocket) -> Unit) = server.enqueue(
        MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) = onOpen(webSocket)
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(code, null) }
        }),
    )

    private fun until(what: String, ms: Long = 8_000, ok: () -> Boolean) {
        val end = System.currentTimeMillis() + ms
        while (!ok()) {
            assertTrue("timed out: $what", System.currentTimeMillis() < end)
            Thread.sleep(10)
        }
    }

    private fun ws(q: String) = server.url("/ws?$q").toString()

    /** The client's clock is moved, so minutes of silence cost no time. */
    @Test fun a_quiet_idle_socket_is_kept_until_its_limit_then_declared_dead_and_reopened() {
        val shift = AtomicInteger(0)
        val clock = { System.currentTimeMillis() + shift.get() }
        val wakes = Wakes()
        val opened = AtomicInteger(0)
        repeat(2) { accept { it.send("""{"type":"snapshot","events":[],"beat_s":240}"""); opened.incrementAndGet() } }
        server.start()
        val client = LiveClient(scope, http, clock, { 0.0 }, wakes) { _, _ -> }
        client.start { ws("tick=idle") }
        until("the beat is known") { client.state.value.beatMs == 240_000L }
        until("one alarm on the deadline") { wakes.alarms.lastOrNull()?.let { it in 260_000L..270_001L } == true }
        val holds = wakes.held.get()

        shift.set(200_000)
        client.nudge()
        Thread.sleep(300)
        assertTrue("200 s of silence is what the server promised", client.state.value.connected)
        assertEquals(1, opened.get())
        assertEquals("nothing woke the CPU meanwhile", holds, wakes.held.get())

        shift.set(271_000)
        client.nudge() // what the alarm does
        until("reopened") { opened.get() == 2 }
        assertEquals("the first strike", 1, client.state.value.idle.strikes)
        client.stop()
    }

    @Test fun the_cpu_is_held_until_an_alert_is_handled() {
        val wakes = Wakes()
        var socket: WebSocket? = null
        accept { it.send("""{"type":"snapshot","events":[],"beat_s":240}"""); socket = it }
        server.start()
        val got = CopyOnWriteArrayList<ServerMessage>()
        val releasedBefore = CopyOnWriteArrayList<Boolean>()
        val client = LiveClient(scope, http, wakeup = wakes) { batch, _ ->
            Thread.sleep(50)
            releasedBefore += wakes.releasedAfterAlert
            got += batch.map { it.message }
        }
        client.start { ws("tick=idle") }
        until("settled") { wakes.alarms.lastOrNull() != null && wakes.releasedAfterAlert }
        wakes.releasedAfterAlert = false
        val holds = wakes.held.get()
        val t0 = System.currentTimeMillis()
        socket!!.send("""{"type":"purge","ids":["a"],"reason":"cancelled"}""")
        until("delivered") { got.any { it is ServerMessage.Purge } }
        assertTrue("the batch window, not a beat", System.currentTimeMillis() - t0 < 2_000)
        assertTrue(wakes.held.get() > holds)
        assertFalse("released before the alert was handled", releasedBefore.last())
        until("released after") { wakes.releasedAfterAlert }
        client.stop()
    }

    @Test fun another_network_reopens_an_idle_socket_at_once() {
        val opened = AtomicInteger(0)
        repeat(2) { accept { it.send("""{"type":"snapshot","events":[],"beat_s":240}"""); opened.incrementAndGet() } }
        server.start()
        val client = LiveClient(scope, http, random = { 0.0 }) { _, _ -> }
        client.start { ws("tick=idle") }
        until("open") { client.state.value.beatMs > 0 }
        client.networkChanged()
        until("reopened without waiting for a beat", 4_000) { opened.get() == 2 }
        client.stop()
    }

    @Test fun without_network_nothing_is_tried_and_its_return_is_immediate() {
        val online = java.util.concurrent.atomic.AtomicBoolean(true)
        val opened = AtomicInteger(0)
        repeat(2) { accept { it.send("""{"type":"snapshot","events":[],"beat_s":240}"""); opened.incrementAndGet() } }
        server.start()
        val client = LiveClient(scope, http, random = { 0.0 }, online = { online.get() }) { _, _ -> }
        client.start { ws("tick=idle") }
        until("open") { client.state.value.beatMs > 0 }
        online.set(false)
        client.networkLost()
        until("not connected") { !client.state.value.connected }
        Thread.sleep(2_500)
        assertEquals(1, server.requestCount)
        online.set(true)
        client.networkChanged()
        until("back", 2_000) { opened.get() == 2 }
        client.stop()
    }

    @Test fun a_live_socket_never_touches_the_power_api() {
        val wakes = Wakes()
        accept { it.send("""{"type":"snapshot","events":[]}""") }
        server.start()
        val client = LiveClient(scope, http, wakeup = wakes) { _, _ -> }
        client.start { ws("tick=lite") }
        until("heard") { client.state.value.everReceived }
        assertEquals(0L, client.state.value.beatMs)
        assertEquals(0, wakes.held.get())
        assertTrue(wakes.alarms.all { it == null })
        client.stop()
    }
}
