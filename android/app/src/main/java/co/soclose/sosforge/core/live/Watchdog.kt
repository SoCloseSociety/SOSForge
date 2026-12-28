package co.soclose.sosforge.core.live

/**
 * The freshness rules of the socket, ported from frontend/src/live.ts and kept PURE so they are tested
 * exactly as the web's are. This is the product's central promise: the feed never lies about its own
 * freshness. The traps closed in the web client, each closed here too:
 *
 *  1. a socket that opens and then says nothing is closed (the reference is the opening when no
 *     message came yet: otherwise the very first connection could hang forever announcing LIVE);
 *  2. after a reconnect, the reference is the MOST RECENT of "last message" and "opened": a stale
 *     last-message stamp from before the outage must not close the brand-new socket at once;
 *  3. the backoff is NOT reset when a socket opens, only when a MESSAGE arrives: a proxy that accepts
 *     TCP and forwards nothing would otherwise be hammered every few seconds forever;
 *  4. a socket stuck in CONNECTING (TLS or the upgrade never answering) is abandoned after
 *     [CONNECT_TIMEOUT_MS]: waiting for a close callback that may never come is how a client hangs;
 *  5. a server at its per-address cap answers 1013 ("try again later", or a refused handshake): the
 *     retry waits with JITTER, so the phones behind one proxy do not all come back on the same second.
 */
object Watchdog {
    /** Silence tolerated before the link is declared dead. The server ticks every second. */
    const val SILENCE_LIMIT_MS = 15_000L

    /** Watchdog step: detection lands between 15 and 17 s of silence. */
    const val STEP_MS = 2_000L

    /**
     * `tick=idle`: how late a promised beat may be before the link is called dead. A sleeping radio
     * takes a few seconds to answer; 30 s covers a bad cell without doubling the wait.
     */
    const val BEAT_GRACE_MS = 30_000L

    /** The beats a server may promise. Outside this, no promise: [SILENCE_LIMIT_MS] applies. */
    val BEAT_RANGE_S = 1..900

    /** The silence tolerated on a socket whose server promised a beat every [beatMs] (0 = a tick a second). */
    fun silenceLimitMs(beatMs: Long): Long = if (beatMs > 0) beatMs + BEAT_GRACE_MS else SILENCE_LIMIT_MS

    /** Off screen, after [IDLE_FAST_ATTEMPTS] quick retries, one per minute: an outage must not drain the phone. */
    const val IDLE_MAX_BACKOFF_MS = 60_000L
    const val IDLE_FAST_ATTEMPTS = 5

    /** Backoff ceiling between reconnection attempts. */
    const val MAX_BACKOFF_MS = 15_000L

    /** A socket not open after this long is given up and retried. */
    const val CONNECT_TIMEOUT_MS = 10_000L

    /** The floor of a retry after the server said it is busy (1013): no point in knocking sooner. */
    const val BUSY_MIN_MS = 5_000L

    /** The instant silence is measured from (0 when the socket is not open). */
    fun reference(lastMessageAt: Long, openedAt: Long): Long = maxOf(lastMessageAt, openedAt)

    /** Should an OPEN socket be closed as dead? */
    fun isDead(connected: Boolean, lastMessageAt: Long, openedAt: Long, now: Long, beatMs: Long = 0L): Boolean {
        if (!connected) return false
        val ref = reference(lastMessageAt, openedAt)
        return ref > 0 && now - ref > silenceLimitMs(beatMs)
    }

    /** Should a socket that never opened be abandoned? [startedAt]: when this attempt began. */
    fun connectTimedOut(connected: Boolean, startedAt: Long, now: Long): Boolean =
        !connected && startedAt > 0 && now - startedAt > CONNECT_TIMEOUT_MS

    /** Delay before attempt [attempt] (1-based): 1 s, 2 s, 4 s, 8 s, then 15 s (live.ts). */
    fun backoffMs(attempt: Int): Long {
        if (attempt <= 1) return 1_000L
        val shift = (attempt - 1).coerceAtMost(20)
        return minOf(1_000L shl shift, MAX_BACKOFF_MS)
    }

    /**
     * The delay actually waited: the backoff plus up to 30 % of jitter ([random] in 0..1), and at least
     * [BUSY_MIN_MS] when the server said it is busy. Pure: the random draw is passed in.
     */
    fun retryDelayMs(attempt: Int, busy: Boolean, random: Double, idle: Boolean = false): Long {
        val base = if (idle && attempt > IDLE_FAST_ATTEMPTS) IDLE_MAX_BACKOFF_MS else backoffMs(attempt)
        val jittered = base + (base * 0.3 * random.coerceIn(0.0, 1.0)).toLong()
        return if (busy) maxOf(jittered, BUSY_MIN_MS + (BUSY_MIN_MS * random.coerceIn(0.0, 1.0)).toLong()) else jittered
    }

    /** A close code or handshake status that means "at capacity, come back later". */
    fun isBusy(closeCode: Int?, handshakeStatus: Int?): Boolean =
        closeCode == 1013 || handshakeStatus == 403 || handshakeStatus == 429 || handshakeStatus == 503
}

/**
 * The beat asked of the server while the app is off screen, longest first. Some networks (a carrier's
 * NAT, a proxy's read timeout) forget a quiet connection sooner than 4 minutes, and say nothing: alerts
 * would then be late on EVERY cycle. So a socket that dies twice before surviving one quiet stretch
 * takes the next step, and past the last one the app goes back to the tick every second. A change of
 * network starts over: the step describes the network, not the phone. Pure.
 */
object IdleBeat {
    /** Seconds; null = the server's own default (240). The last one is under nginx's stock 60 s read timeout. */
    val STEPS: List<Int?> = listOf(null, 120, 50)
    const val STRIKES = 2

    /** Is there still an idle socket to try at this step? */
    fun offered(step: Int): Boolean = step < STEPS.size

    /** The query of an idle socket at [step] (only when [offered]). */
    fun query(step: Int): String = "tick=idle" + (STEPS[step]?.let { "&beat=$it" } ?: "")

    data class Track(val step: Int = 0, val strikes: Int = 0)

    /** A quiet stretch survived: this step works here. */
    fun proved(t: Track): Track = t.copy(strikes = 0)

    /** An idle socket died before surviving one. */
    fun died(t: Track): Track = if (t.strikes + 1 >= STRIKES) Track(t.step + 1) else t.copy(strikes = t.strikes + 1)

    /**
     * Does this end say something about the network? Not when it came within seconds of the opening, and
     * not when the phone noticed long after the limit: that is Doze having cut us off, not a NAT.
     */
    fun counts(openedAt: Long, lastMessageAt: Long, beatMs: Long, now: Long): Boolean {
        if (beatMs <= 0 || openedAt <= 0) return false
        val quiet = now - Watchdog.reference(lastMessageAt, openedAt)
        return quiet in MIN_QUIET_MS..(Watchdog.silenceLimitMs(beatMs) + LATE_MS)
    }

    const val MIN_QUIET_MS = 20_000L
    const val LATE_MS = 60_000L
}

/**
 * What the screen may say about the feed. LIVE is the ONLY state that shows the live pill.
 *
 * [NOT_WANTED] is the app saying "I decided not to connect": a zoned server with no place, where
 * opening the socket would fetch an unfiltered snapshot of about 880 KiB. 0.1.3 rendered that state as
 * CONNECTING on the Map and the Sources screens, so two tabs said "Connecting" forever while the app
 * had deliberately decided not to -- a direct breach of the one rule that governs this product. With a
 * v2 server it is the DEFAULT state of a user who has added no place.
 *
 * [WATCHING] is the off-screen socket (`tick=idle`): alerts are pushed at once, but the link is only
 * proven at each beat, minutes apart. That is NOT "live", so it is never called live: whoever shows it
 * says when it was last proven.
 */
enum class Link { LIVE, WATCHING, CONNECTING, RECONNECTING, BUSY, OFFLINE, NOT_WANTED }

/**
 * The link state shown everywhere (the pill, the banner, the watch notification). Pure.
 *
 * LIVE needs an open socket AND a message within the silence limit, measured at the moment of drawing:
 * a socket the watchdog has not closed yet but that is already silent is no longer called live.
 */
object LinkRules {
    fun status(
        connected: Boolean,
        lastMessageAt: Long,
        openedAt: Long,
        now: Long,
        everReceived: Boolean,
        networkAvailable: Boolean,
        busy: Boolean = false,
        /** Does the app WANT a socket right now? False = it chose not to open one. */
        wanted: Boolean = true,
        /** The beat the server promised on this socket (0 = a tick a second). */
        beatMs: Long = 0L,
    ): Link {
        val heardSinceOpen = lastMessageAt >= openedAt && lastMessageAt > 0
        val proven = connected && heardSinceOpen && now - lastMessageAt <= Watchdog.silenceLimitMs(beatMs)
        if (proven && beatMs == 0L) return Link.LIVE
        // minutes between two proofs: a network known to be gone wins over the last one
        if (proven && networkAvailable) return Link.WATCHING
        // Checked before the network and the backoff: nothing is being retried, so neither
        // "offline" nor "retrying" would be true, and both would be a lie about this feed.
        if (!wanted) return Link.NOT_WANTED
        if (!networkAvailable) return Link.OFFLINE
        if (busy) return Link.BUSY
        return if (everReceived) Link.RECONNECTING else Link.CONNECTING
    }
}
