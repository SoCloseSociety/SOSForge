package co.soclose.sosforge.core.live

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.atomic.AtomicInteger
import kotlin.random.Random

/** The socket as the screens and the watch see it. Times are device milliseconds. */
data class SocketState(
    val running: Boolean = false,
    val connected: Boolean = false,
    /** When the current attempt began (0 when none is in flight). */
    val startedAt: Long = 0L,
    val openedAt: Long = 0L,
    val lastMessageAt: Long = 0L,
    val everReceived: Boolean = false,
    val attempt: Int = 0,
    val nextRetryAt: Long = 0L,
    val lastError: String? = null,
    /** The server said it is at capacity (1013, or a refused handshake): "server busy, retrying". */
    val busy: Boolean = false,
    /** The query the current socket was opened with (empty = the plain, unscoped feed). */
    val query: String = "",
    /** lane B refused our scope: the next sockets go plain, the client filters alone. */
    val refused: String? = null,
    /** Device time of that refusal, so it can expire ([refusedActive]). */
    val refusedAt: Long = 0L,
    /** The beat the server promised on THIS socket, in ms. 0 = a tick a second (Watchdog.silenceLimitMs). */
    val beatMs: Long = 0L,
    /** Which beat the off-screen socket asks for on this network. */
    val idle: IdleBeat.Track = IdleBeat.Track(),
) {
    /**
     * Is the refusal still in force? It EXPIRES after [REFUSE_COOLDOWN_MS].
     *
     * Until 0.1.3 `refused` was only ever set, never cleared: not by `closeCurrent`, not by `ended`,
     * not by `stop`, not by a change of server -- while `_version` did reset. So ONE transient refusal
     * degraded the socket to zones-only for the whole process lifetime: no `min_severity`, no `kinds`,
     * no `unplaced`, no chunking, no lite tick, until the app was killed. A cooldown costs at most one
     * refused handshake every ten minutes and heals by itself when the server starts accepting again.
     */
    fun refusedActive(now: Long): Boolean = refused != null && now - refusedAt < REFUSE_COOLDOWN_MS

    companion object {
        const val REFUSE_COOLDOWN_MS = 10 * 60_000L
    }
}

/** What keeps, or gets, the CPU awake for an off-screen socket. Nothing on the JVM; SystemWake on a phone. */
interface Wakeup {
    /** Stay awake at most [ms] more. */
    fun hold(ms: Long) {}
    fun release() {}

    /** Wake up in [ms] and nudge the client; null cancels. One alarm at a time. */
    fun alarmIn(ms: Long?) {}

    object None : Wakeup
}

/**
 * The websocket (frontend/src/live.ts, ported): ONE current socket only. Every callback carries the
 * generation of the socket that produced it and is IGNORED unless it is the current one (GStats lesson:
 * a stale socket's late callbacks once double-applied a stream). Messages are batched about every
 * [BATCH_MS] so a burst of 200 GDACS re-polls costs one state change, not 200.
 *
 * The rules (silence, connect timeout, backoff with jitter, busy) are [Watchdog]'s, pure and tested.
 */
class LiveClient(
    private val scope: CoroutineScope,
    private val http: OkHttpClient,
    private val clock: () -> Long = System::currentTimeMillis,
    private val random: () -> Double = { Random.nextDouble() },
    private val wakeup: Wakeup = Wakeup.None,
    private val online: () -> Boolean = { true },
    private val onBatch: suspend (List<Arrived>, Long) -> Unit,
) {
    private val _state = MutableStateFlow(SocketState())

    /** A message with the device time it ARRIVED (the clock offset is read per message, not per batch). */
    data class Arrived(val message: ServerMessage, val at: Long)
    val state: StateFlow<SocketState> = _state.asStateFlow()

    @Volatile private var gen = 0
    private var socket: WebSocket? = null
    private var loop: Job? = null
    private var drainer: Job? = null
    /** Returns the socket URL, or null for "not now" (the server's contract is not known yet). */
    private var urlProvider: (() -> String?)? = null
    @Volatile private var openedUrl: String? = null

    /** Is the current socket the off-screen one (`tick=idle`)? Only then is anything below about power used. */
    private val idle: Boolean get() = openedUrl?.contains("tick=idle") == true

    /** Messages received and not handled yet: the CPU is let go when the last one is. */
    private val pending = AtomicInteger(0)
    private val inbox = Channel<Triple<Int, String, Long>>(Channel.UNLIMITED)
    private val wake = Channel<Unit>(Channel.CONFLATED)

    /** Start (or keep) the socket on [url]. Calling it again with the same URL changes nothing. */
    @Synchronized
    fun start(url: () -> String?) {
        urlProvider = url
        if (drainer?.isActive != true) drainer = scope.launch { drain() }
        if (loop?.isActive == true) {
            // the wanted URL changed (scope, server): reopen at once
            if (url() != openedUrl) reopen()
            return
        }
        _state.update { it.copy(running = true, attempt = 0) }
        loop = scope.launch { run() }
    }

    @Synchronized
    fun stop() {
        loop?.cancel()
        loop = null
        closeCurrent("stopped")
        openedUrl = null
        wakeup.alarmIn(null)
        wakeup.release()
        // the state must fall to "disconnected" even when stopping for good (live.ts scheduleReconnect)
        _state.update { it.copy(running = false, connected = false, startedAt = 0L) }
    }

    /** The network came back, or the scope changed: do not wait out the backoff. */
    fun nudge() {
        wake.trySend(Unit)
    }

    /**
     * The default network is another one. A socket ticking every second finds out by itself; the
     * off-screen one would wait for its beat, so it is reopened now, back on the longest beat.
     */
    @Synchronized
    fun networkChanged() {
        _state.update { it.copy(idle = IdleBeat.Track()) }
        if (idle && loop?.isActive == true) {
            wakeup.hold(CONNECT_HOLD_MS)
            reopen()
        } else nudge()
    }

    /** No network at all: the off-screen socket is gone, and saying otherwise until the next beat would lie. */
    @Synchronized
    fun networkLost() {
        if (!idle || socket == null) return
        closeCurrent("network lost")
        nudge()
    }

    @Synchronized
    private fun reopen() {
        closeCurrent("reopen")
        _state.update { it.copy(attempt = 0) }
        nudge()
    }

    @Synchronized
    private fun closeCurrent(reason: String) {
        gen += 1
        socket?.cancel()
        socket = null
        _state.update { it.copy(connected = false, startedAt = 0L, lastError = reason) }
    }

    private suspend fun run() {
        while (scope.isActive) {
            val provider = urlProvider ?: return
            val url = provider()
            if (url == null) {
                // nothing to open yet: wait for a nudge (the version arrived) or the next step
                withTimeoutOrNull(Watchdog.STEP_MS) { wake.receive() }
                continue
            }
            open(url)
            // watch this socket until it dies: closed, failed, silent, or never opened
            while (scope.isActive) {
                val s = _state.value
                if (socketGone()) break
                val now = clock()
                if (Watchdog.connectTimedOut(s.connected, s.startedAt, now)) {
                    closeCurrent("no answer in ${Watchdog.CONNECT_TIMEOUT_MS / 1000} s")
                    break
                }
                if (Watchdog.isDead(s.connected, s.lastMessageAt, s.openedAt, now, s.beatMs)) {
                    strike(s, now)
                    closeCurrent("silent for ${Watchdog.silenceLimitMs(s.beatMs) / 1000} s")
                    break
                }
                // on the rare beat there is nothing to look at before the deadline (the alarm is set there too)
                val step = if (s.connected && s.beatMs > 0) {
                    Watchdog.reference(s.lastMessageAt, s.openedAt) + Watchdog.silenceLimitMs(s.beatMs) - now + 1
                } else Watchdog.STEP_MS
                withTimeoutOrNull(step) { wake.receive() }
            }
            val attempt = _state.value.attempt + 1
            val wait = Watchdog.retryDelayMs(attempt, _state.value.busy, random(), idle)
            _state.update { it.copy(attempt = attempt, nextRetryAt = clock() + wait, connected = false, startedAt = 0L) }
            if (idle) {
                // no network: nothing to try. The system says when it is back (networkChanged nudges).
                if (!online()) {
                    while (idle && !online() && provider() == url) {
                        wakeup.alarmIn(null)
                        wakeup.release()
                        withTimeoutOrNull(OFFLINE_RECHECK_MS) { wake.receive() }
                    }
                    // it is back: now, not after the backoff
                    continue
                }
                // a short wait is slept awake; a longer one is left to the alarm
                if (wait <= SHORT_WAIT_MS) wakeup.hold(wait + SHORT_WAIT_MS) else {
                    wakeup.alarmIn(wait)
                    wakeup.release()
                }
            }
            withTimeoutOrNull(wait) { wake.receive() }
        }
    }

    /** An off-screen socket ended by itself: does this network forget a quiet connection? */
    private fun strike(s: SocketState, now: Long) {
        if (!idle || quietSurvived || !IdleBeat.counts(s.openedAt, s.lastMessageAt, s.beatMs, now)) return
        _state.update { it.copy(idle = IdleBeat.died(it.idle)) }
    }

    /** Did the current socket already carry a message after a whole quiet beat? */
    @Volatile private var quietSurvived = false

    @Synchronized
    private fun socketGone(): Boolean = socket == null

    @Synchronized
    private fun open(url: String) {
        gen += 1
        val mine = gen
        openedUrl = url
        quietSurvived = false
        wakeup.alarmIn(null)
        if (idle) wakeup.hold(CONNECT_HOLD_MS) else wakeup.release()
        val query = url.substringAfter('?', "")
        _state.update { it.copy(connected = false, openedAt = 0L, startedAt = clock(), query = query, beatMs = 0L) }
        socket = http.newWebSocket(Request.Builder().url(url).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (mine != gen) return webSocket.cancel()
                // An open socket proves nothing: the backoff is NOT reset here (live.ts trap 3), and
                // "busy" is only cleared by a message.
                _state.update { it.copy(connected = true, openedAt = clock(), lastError = null) }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (mine != gen) return
                pending.incrementAndGet()
                if (idle) wakeup.hold(MESSAGE_HOLD_MS)
                inbox.trySend(Triple(mine, text, clock()))
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(code, null)
                ended(mine, "closed $code ${reason.take(80)}".trim(), Watchdog.isBusy(code, null))
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) =
                ended(mine, "closed $code", Watchdog.isBusy(code, null))

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                val status = response?.code
                val why = if (status != null) "handshake $status" else t.javaClass.simpleName + (t.message?.let { ": " + it.take(80) } ?: "")
                ended(mine, why, Watchdog.isBusy(null, status))
            }
        })
    }

    @Synchronized
    private fun ended(mine: Int, why: String, busy: Boolean) {
        if (mine != gen) return
        strike(_state.value, clock())
        gen += 1
        socket = null
        _state.update { it.copy(connected = false, startedAt = 0L, lastError = why, busy = busy) }
        nudge()
    }

    private suspend fun drain() {
        val batch = ArrayList<Pair<String, Long>>()
        while (scope.isActive) {
            val first = inbox.receive()
            var taken = 1
            if (first.first == gen) batch += first.second to first.third
            val deadline = clock() + BATCH_MS
            while (true) {
                val left = deadline - clock()
                if (left <= 0) break
                val next = withTimeoutOrNull(left) { inbox.receive() } ?: break
                taken++
                if (next.first == gen) batch += next.second to next.third
            }
            handle(batch)
            batch.clear()
            // everything received is handled (an alert is on the lock screen): the CPU may sleep again,
            // with the alarm on the instant this link must have spoken by
            if (pending.addAndGet(-taken) == 0 && idle) settle()
        }
    }

    private fun settle() {
        val s = _state.value
        if (!s.connected || s.beatMs <= 0) return
        wakeup.alarmIn(Watchdog.reference(s.lastMessageAt, s.openedAt) + Watchdog.silenceLimitMs(s.beatMs) - clock() + 1)
        wakeup.release()
    }

    private suspend fun handle(batch: List<Pair<String, Long>>) {
        if (batch.isEmpty()) return
        val now = clock()
        val messages = batch.mapNotNull { (text, at) -> Protocol.parse(text)?.let { Arrived(it, at) } }
        if (messages.isEmpty()) return
        // the promise is the server's, stated on this very socket; without it the strict rule stays
        val beat = messages.firstNotNullOfOrNull { (m, _) -> (m as? ServerMessage.Snapshot)?.beatS ?: (m as? ServerMessage.Tick)?.beatS }
        val before = _state.value
        if (before.beatMs > 0 && now - Watchdog.reference(before.lastMessageAt, before.openedAt) >= before.beatMs * 9 / 10) {
            quietSurvived = true
            _state.update { it.copy(idle = IdleBeat.proved(it.idle)) }
        }
        // Success is a MESSAGE received: only now are the backoff and "busy" reset.
        val refused = messages.map { it.message }.filterIsInstance<ServerMessage.Refused>().firstOrNull()
        // A snapshot on a socket that CARRIED the options is the server accepting them: the
        // refusal is over, and the next URL may ask for everything again.
        val accepted = refused == null && messages.any { it.message is ServerMessage.Snapshot } && optionsInQuery(_state.value.query)
        _state.update {
            it.copy(
                beatMs = if (beat != null && idle) beat * 1000L else it.beatMs,
                lastMessageAt = now, everReceived = true, attempt = 0, busy = false,
                refused = when {
                    refused != null -> "${refused.code}: ${refused.reason}"
                    accepted -> null
                    else -> it.refused
                },
                refusedAt = if (refused != null) now else if (accepted) 0L else it.refusedAt,
            )
        }
        onBatch(messages, now)
    }

    /** A new server: forget what the old one refused (its own contract says nothing about this one). */
    fun clearRefused() {
        _state.update { it.copy(refused = null, refusedAt = 0L) }
    }

    companion object {
        const val BATCH_MS = 200L

        /** Bounds of the wake lock (off-screen socket only): one message handled, one connection made. */
        const val MESSAGE_HOLD_MS = 10_000L
        const val CONNECT_HOLD_MS = 30_000L

        /** Under this, a retry is waited awake: the system rounds a shorter alarm up to 5 s anyway. */
        const val SHORT_WAIT_MS = 5_000L

        /** Without network, how often the state is looked at while the CPU happens to be awake. */
        const val OFFLINE_RECHECK_MS = 5 * 60_000L

        /** The optional parameters a server may refuse; `zones` is the one we never drop. */
        private val OPTIONS = listOf("min_severity=", "kinds=", "unplaced=", "chunks=", "tick=", "beat=")

        /** Did this socket's query carry any refusable option? Pure, so the rule is testable. */
        fun optionsInQuery(query: String): Boolean = OPTIONS.any { it in query }
    }
}
