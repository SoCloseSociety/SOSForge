package co.soclose.sosforge.core.net

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull

/**
 * The hazard kinds of the backend (backend/app/models/event.py `Kind`), plus OTHER for a value this
 * build does not know yet: a new kind must land in the feed as "other", never as a crash.
 */
enum class Kind(val key: String) {
    EARTHQUAKE("earthquake"), TSUNAMI("tsunami"), VOLCANO("volcano"), CYCLONE("cyclone"), FLOOD("flood"),
    WILDFIRE("wildfire"), STORM("storm"), HEAT("heat"), DROUGHT("drought"), LANDSLIDE("landslide"),
    AVALANCHE("avalanche"), SPACE_WEATHER("space_weather"), OTHER("other");

    companion object {
        fun of(key: String?): Kind = entries.firstOrNull { it.key == key } ?: OTHER
    }
}

/** The reserved status scale (frontend/src/styles.css --sev-*). Ranked: info 0 ... extreme 4. */
enum class Severity(val key: String, val rank: Int) {
    INFO("info", 0), MINOR("minor", 1), MODERATE("moderate", 2), SEVERE("severe", 3), EXTREME("extreme", 4);

    companion object {
        fun of(key: String?): Severity = entries.firstOrNull { it.key == key } ?: INFO
    }

    /**
     * One rung down, INFO at the bottom. What a FILTERED socket asks the server for: the escalation
     * rule needs a memory of events seen BELOW the floor, and a server filtering at the same floor
     * never populates it (spec item 20).
     */
    fun oneBelow(): Severity = entries[maxOf(0, rank - 1)]
}

/**
 * One normalised event, exactly as `event.public()` serialises it (frontend/src/types.ts SosEvent).
 * Every field the server may omit or add later is optional: the fixtures are verbatim captures, and a
 * field unknown to this build (`last_seen` is not in types.ts) is simply ignored.
 */
@Serializable
data class SosEvent(
    val id: String,
    val source: String = "",
    @SerialName("source_id") val sourceId: String = "",
    val kind: String = "other",
    val time: String,
    @SerialName("received_at") val receivedAt: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null,
    val lat: Double? = null,
    val lon: Double? = null,
    /**
     * `[west, south, east, north]` of the warned AREA, when the source published a shape: NWS polygons
     * and UGC zones, WMO CAP areas, UK Meteoalarm polygons, ash SIGMETs. Read as a raw element and
     * validated by [boxOf], never as a typed list: a server that one day writes it differently must
     * cost us the box, not the whole event.
     */
    val bbox: JsonElement? = null,
    @SerialName("depth_km") val depthKm: Double? = null,
    val magnitude: Double? = null,
    @SerialName("mag_type") val magType: String? = null,
    val place: String = "",
    val region: String? = null,
    val country: String? = null,
    @SerialName("country_code") val countryCode: String? = null,
    val severity: String = "info",
    val ongoing: Boolean = false,
    val preliminary: Boolean = false,
    /**
     * What the ISSUING service itself called this, before the server's CAP rule demoted a forecast
     * one rung. Null when the issuer publishes no tier of its own (every seismic source: a magnitude
     * is not a tier). It decides only what may make a NOISE -- never the colour on screen.
     */
    @SerialName("official_tier") val officialTier: String? = null,
    @SerialName("intensity_mmi") val intensityMmi: Double? = null,
    @SerialName("felt_reports") val feltReports: Int? = null,
    val instruction: String? = null,
    val description: String? = null,
    @SerialName("response_type") val responseType: String? = null,
    @SerialName("intensity_cdi") val intensityCdi: Double? = null,
    @SerialName("wave_eta") val waveEta: String? = null,
    @SerialName("wave_eta_site") val waveEtaSite: String? = null,
    @SerialName("wave_max_m") val waveMaxM: Double? = null,
    @SerialName("wave_max_site") val waveMaxSite: String? = null,
    val expires: String? = null,
    val tsunami: Boolean = false,
    val alert: String? = null,
    val title: String = "",
    val url: String? = null,
    @SerialName("forecast_track") val forecastTrack: JsonElement? = null,
    /**
     * The source's own extra measurements (backend `Event.details`): GDACS population exposure, the NWS
     * impact tags, the aftershock probability table, an ash plume's height, a cyclone's central
     * pressure, the CAP severity/urgency/certainty triplet verbatim. Read TOLERANTLY by [Details]:
     * every key optional, unknown keys ignored, never fatal -- 0.1.4 may meet a server that predates
     * the field, and an older server must keep working.
     */
    val details: JsonElement? = null,
    @SerialName("cluster_id") val clusterId: String? = null,
    val revision: Int = 0,
) {
    val kindOf: Kind get() = Kind.of(kind)
    val severityOf: Severity get() = Severity.of(severity)

    /**
     * The rung the SEVERITY FLOOR is measured against: the issuer's own tier when it published one,
     * ours otherwise.
     *
     * Our `severity` conflates two different things at `moderate` -- an ADVISORY the issuer itself
     * put below its warning tier, and a WARNING the server demoted for being a forecast. Measured on
     * the live feed 2026-12-20: of 167 events the flat floor silenced, 127 were their issuer's own
     * warning tier (Meteoalarm orange, NWS Warnings). Without this the phone is markedly quieter
     * than the browser for the same event, which is the divergence this round exists to close.
     */
    val floorSubject: Severity get() = officialTier?.let { Severity.of(it) } ?: severityOf

    /** A position is only a position inside the globe (lesson 15: a wrong place is worse than none). */
    val hasPosition: Boolean
        get() = lat != null && lon != null && lat in -90.0..90.0 && lon in -180.0..180.0

    /**
     * The warned area's box as four finite degrees `[west, south, east, north]`, or null. `west > east`
     * is legal: the box crosses the antimeridian. Anything else (three numbers, a string, an inverted
     * latitude) is no box at all -- the point, or nothing, decides instead.
     */
    val boxOf: List<Double>?
        get() {
            val arr = bbox as? JsonArray ?: return null
            if (arr.size != 4) return null
            val v = arr.map { (it as? JsonPrimitive)?.doubleOrNull ?: return null }
            if (v.any { !it.isFinite() }) return null
            val (w, s, e, n) = v
            if (s !in -90.0..90.0 || n !in -90.0..90.0 || s > n) return null
            if (w !in -180.0..180.0 || e !in -180.0..180.0) return null
            return v
        }

    /** True when the event says WHERE at all: a box, or a point. */
    val hasArea: Boolean get() = boxOf != null || hasPosition

    /**
     * The country name the source published, when it named one without an ISO code. The UI reads
     * `countryCode` first (it is what a flag and a translation need); this is the fallback, because
     * half the traps in CLAUDE.md are sources that name a country and never code it -- and an event
     * with a country name and no code used to show no country at all.
     */
    val countryName: String? get() = country?.trim()?.takeIf { it.isNotEmpty() }

    /** The event's own instant in epoch ms, or null when the stamp is unreadable (never "now"). */
    val timeMs: Long? get() = Iso.ms(time)
    val expiresMs: Long? get() = Iso.ms(expires)

    /** The key two solutions of ONE event share (BMKG and USGS for one quake): what is notified once. */
    val clusterKey: String get() = clusterId?.takeIf { it.isNotBlank() } ?: id

    /** A CAP "all clear": the warning is LIFTED, it must not stay on a lock screen. */
    val isAllClear: Boolean get() = responseType.equals("AllClear", ignoreCase = true)

    /** What a row shows as its name: the place, else the title, never an empty line. */
    val displayPlace: String get() = Entities.decode(place.ifBlank { title.ifBlank { id } })

    /** Upcoming: a warning published before its onset (lead time), not yet running. */
    fun isUpcoming(serverNow: Long): Boolean = (timeMs ?: Long.MIN_VALUE) > serverNow
}

@Serializable
data class Stats(
    @SerialName("total_buffered") val totalBuffered: Int = 0,
    @SerialName("last_hour") val lastHour: Int = 0,
    @SerialName("earthquakes_last_hour") val earthquakesLastHour: Int = 0,
    @SerialName("max_magnitude_last_hour") val maxMagnitudeLastHour: Double? = null,
    @SerialName("tsunami_active") val tsunamiActive: Int = 0,
    @SerialName("by_source") val bySource: Map<String, Int> = emptyMap(),
    @SerialName("server_time") val serverTime: String? = null,
)

/** One feed of a multi-feed source that is failing RIGHT NOW (backend SourceHealth.failed_feeds). */
@Serializable
data class FailedFeed(val feed: String = "", val error: String? = null)

/**
 * One source as `/api/sources` and the tick describe it (`mode` only on the REST route). Production
 * sends FOURTEEN fields there, counted on the verbatim capture of 2026-12-20 (thirteen in the tick,
 * which omits `mode`); 0.1.3 declared nine and showed six, which cost two things:
 *  - five of 33 sources (`imo`, `imo-volcano`, `jma-volcano`, `ncs`, `usdm`) rendered as raw lowercase
 *    keys, because the app's own table had 29 entries -- while [label] carries the display name;
 *  - a HALF-DEAD source showed plain green "Up". CLAUDE.md is explicit that such a source
 *    *"is `degraded` with its name in `failed_feeds`, never plain green"*.
 */
@Serializable
data class SourceHealth(
    val name: String,
    /** The server's own display name. Absent on an older server: fall back to the app's table. */
    val label: String? = null,
    val connected: Boolean = false,
    @SerialName("last_ok") val lastOk: String? = null,
    @SerialName("last_error") val lastError: String? = null,
    // null when the server did not say: shown as "unknown", never as a guessed 0
    @SerialName("events_seen") val eventsSeen: Long? = null,
    val ingested: Long? = null,
    val errors: Long? = null,
    val mode: String? = null,
    /** Connected, but one or more of its feeds is failing: amber, never green. */
    val degraded: Boolean = false,
    @SerialName("failed_feeds") val failedFeeds: List<FailedFeed> = emptyList(),
    /**
     * The freshness triple (backend/app/sources/base.py, and CLAUDE.md's "Source health freshness"):
     *  - [lastEventAt]: first-seen time of an event never handed over before. Re-listing is not news.
     *  - [newestEventTime]: the newest event's OWN time, so how recent the source's data is.
     *  - [lastDeliveryAt]: the last poll that returned anything at all. Diagnostics only.
     * `last_ok` alone (all 0.1.3 showed) is true of a source that has returned nothing for two days.
     */
    @SerialName("last_event_at") val lastEventAt: String? = null,
    @SerialName("newest_event_time") val newestEventTime: String? = null,
    @SerialName("last_delivery_at") val lastDeliveryAt: String? = null,
) {
    /** Up, degraded or down: the three states the pill must be able to say. */
    val up: Boolean get() = connected && !degraded

    /** The names of the feeds failing right now, for the one line that says which half is dead. */
    val failedNames: List<String> get() = failedFeeds.map { it.feed }.filter { it.isNotBlank() }
}

/**
 * `GET /api/events`. The legacy body is `count, server_time, events`. The v2 body (integration branch
 * feat/sosforge-upgrade-2026-10) adds `scope` / `unplaced` (a zoned read) and `cursor` / `reset` /
 * `reset_reason` / `removed` (an incremental read, `since=`). A v2 delta is never truncated: one too big
 * comes back as a full read with `reset: true`. Absent fields read as "not offered", never as an error.
 */
@Serializable
data class EventsReply(
    val count: Int = 0,
    @SerialName("server_time") val serverTime: String? = null,
    val events: List<SosEvent> = emptyList(),
    /** `{dropped, delivered}` on v2 (an object, not a count): kept raw, read by [Unplaced.of]. */
    val unplaced: JsonElement? = null,
    val cursor: String? = null,
    val removed: List<String> = emptyList(),
    val reset: Boolean = false,
    /** no_cursor | unknown_cursor | expired | too_many_changes */
    @SerialName("reset_reason") val resetReason: String? = null,
)

/** What a zoned read could not place by distance: `dropped` (not sent) and `delivered` (sent by country). */
data class Unplaced(val dropped: Int, val delivered: Int) {
    companion object {
        fun of(el: JsonElement?): Unplaced? = when (el) {
            is JsonObject -> Unplaced(
                (el["dropped"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 0,
                (el["delivered"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 0,
            )
            is JsonPrimitive -> el.contentOrNull?.toIntOrNull()?.let { Unplaced(it, 0) }
            else -> null
        }
    }
}

@Serializable
data class SourcesReply(
    @SerialName("server_time") val serverTime: String? = null,
    val sources: List<SourceHealth> = emptyList(),
)

@Serializable
data class GeoResult(
    val name: String,
    val lat: Double,
    val lon: Double,
    val type: String? = null,
    @SerialName("country_code") val countryCode: String? = null,
)

@Serializable
data class GeocodeReply(val query: String = "", val results: List<GeoResult> = emptyList())

/**
 * `GET /api/version` (lane B, backend/app/main.py): `{"api": 2, "features": [...], "app": "..."}`.
 * `api` is a NUMBER there, so it is read as a raw element. A 404 is the legacy server: [NONE].
 */
@Serializable
data class ApiVersion(val api: JsonElement? = null, val features: List<String> = emptyList()) {
    fun has(feature: String) = feature in features

    /**
     * A zoned socket (`/ws?zones=&min_severity=&kinds=&unplaced=`). On such a server the app ALWAYS
     * connects with zones: its unfiltered snapshot pins every running, severe+ or tsunami event
     * (about 880 KiB), too heavy for a phone to fetch at every reconnect.
     */
    val wsScope: Boolean get() = has(WS_ZONES) || has(WS_SCOPE_DRAFT)

    /** The poll fallback can ask "what changed since" with a zone, and get a 304 when nothing did. */
    val incremental: Boolean get() = has(EVENTS_CURSOR) && has(EVENTS_ZONE)

    companion object {
        const val WS_ZONES = "ws_zones"
        /** The name lane B's draft used, before the merge: still understood. */
        const val WS_SCOPE_DRAFT = "ws_scope"
        const val WS_OUT_OF_SCOPE = "ws_out_of_scope"
        const val WS_ERROR = "ws_error"
        const val SNAPSHOT_PINNED = "snapshot_pinned"
        const val EVENTS_ZONE = "events_zone"
        const val EVENTS_CURSOR = "events_cursor"
        const val EVENTS_ETAG = "events_etag"
        const val GUIDANCE = "guidance"
        const val ESCALATED = "escalated"
        const val SNAPSHOT_CHUNKED = "snapshot_chunked"
        /** lane P: `/ws?tick=lite`, a tick without `sources`, and `sources` messages when they change. */
        const val TICK_LITE = "tick_lite"
        /** `/ws?tick=idle[&beat=s]`: no tick a second, alerts at once, and a beat when nothing else was sent. */
        const val TICK_IDLE = "tick_idle"
        /** `GET /api/place`: the per-location briefing (22 blocks). */
        const val PLACE = "place"
        /** `GET /api/climate`: the climate indicators. Read by no screen yet (round 4). */
        const val CLIMATE = "climate"
        val NONE = ApiVersion(null, emptyList())
    }
}

/** One line of what to do, with the official page it paraphrases. */
@Serializable
data class GuidanceLine(val text: String, val url: String? = null, val source: String? = null)

/** What to do before / during / after one kind of hazard (lane B `GET /api/guidance?lang=`). */
@Serializable
data class KindGuidance(
    val kind: String,
    val before: List<GuidanceLine> = emptyList(),
    val during: List<GuidanceLine> = emptyList(),
    val after: List<GuidanceLine> = emptyList(),
) {
    val isEmpty: Boolean get() = before.isEmpty() && during.isEmpty() && after.isEmpty()
}

@Serializable
data class Guidance(val lang: String = "", val kinds: List<KindGuidance> = emptyList()) {
    fun of(kind: String): KindGuidance? = kinds.firstOrNull { it.kind == kind && !it.isEmpty }
}

/**
 * The guidance catalogue, read TOLERANTLY: lane B's `app/guidance.py` was still being written when this
 * client was, so the reader accepts the shapes such a catalogue can reasonably take -- kinds as an
 * object keyed by kind or as a list with a `kind` field, phases as lists of strings or of objects whose
 * text is `text`/`line` and whose link is `url`/`source_url`/`href` (or a nested `source` object).
 * Anything it cannot read is skipped, never fatal. Pure, unit-tested.
 */
object GuidanceReader {
    fun read(root: JsonElement, lang: String): Guidance {
        val obj = root as? JsonObject ?: return Guidance(lang)
        val kindsEl = obj["kinds"] ?: obj["catalogue"] ?: obj["guidance"] ?: obj
        val kinds = mutableListOf<KindGuidance>()
        when (kindsEl) {
            is JsonObject -> kindsEl.forEach { (k, v) -> kindOf(k, v)?.let(kinds::add) }
            is JsonArray -> kindsEl.forEach { v ->
                val k = ((v as? JsonObject)?.get("kind") as? JsonPrimitive)?.contentOrNull
                if (k != null) kindOf(k, v)?.let(kinds::add)
            }
            else -> Unit
        }
        val l = (obj["lang"] as? JsonPrimitive)?.contentOrNull ?: lang
        return Guidance(l, kinds)
    }

    private fun kindOf(kind: String, el: JsonElement): KindGuidance? {
        val o = el as? JsonObject ?: return null
        val phases = (o["phases"] as? JsonObject) ?: o
        val g = KindGuidance(kind, lines(phases["before"]), lines(phases["during"]), lines(phases["after"]))
        return if (g.isEmpty) null else g
    }

    private fun lines(el: JsonElement?): List<GuidanceLine> {
        val arr = el as? JsonArray ?: return emptyList()
        return arr.mapNotNull { line(it) }
    }

    private fun str(o: JsonObject, vararg keys: String): String? =
        keys.firstNotNullOfOrNull { k -> (o[k] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull?.takeIf { it.isNotBlank() } }

    private fun line(el: JsonElement): GuidanceLine? = when (el) {
        is JsonPrimitive -> el.contentOrNull?.takeIf { el.isString && it.isNotBlank() }?.let { GuidanceLine(it) }
        is JsonObject -> {
            val text = str(el, "text", "line", "title")
            val nested = el["source"] as? JsonObject
            val url = str(el, "url", "source_url", "href", "link") ?: nested?.let { str(it, "url", "href") }
            val source = str(el, "source_name", "publisher", "agency") ?: nested?.let { str(it, "name", "title") }
                ?: (el["source"] as? JsonPrimitive)?.contentOrNull?.takeIf { !it.startsWith("http") }
            val safeUrl = url?.takeIf { it.startsWith("https://") || it.startsWith("http://") }
            text?.let { GuidanceLine(it, safeUrl, source) }
        }
        else -> null
    }

    /** True when the element says `needs_review` (kept for the UI to say "translation pending"). */
    fun needsReview(el: JsonObject): Boolean = (el["needs_review"] as? JsonPrimitive)?.booleanOrNull == true
}

/** One readable line of [SosEvent.details]: its key as the server wrote it, and its value as text. */
data class DetailLine(val key: String, val value: String, val rows: List<String> = emptyList())

/**
 * [SosEvent.details], read TOLERANTLY. Twenty-five source modules parse figures no client has ever
 * seen (GDACS population exposure, the NWS impact tags, the aftershock probability table, an ash
 * plume's height, a cyclone's central pressure, the CAP triplet verbatim) and the backend now
 * publishes them under `details`.
 *
 * Every field is optional, every unknown key is kept (shown with its own name rather than dropped),
 * and NOTHING here throws: 0.1.4 may meet a server that predates the field, and a server that adds a
 * key must not need a new app. A value is a scalar, a flat list of scalars, or ONE level of flat
 * mapping (a probability row, a forecast day); anything deeper is skipped rather than guessed at.
 */
object Details {
    /** At most this many lines, so a bad payload can never stretch a card off the screen. */
    const val MAX_LINES = 40

    fun read(el: JsonElement?): List<DetailLine> {
        val obj = el as? JsonObject ?: return emptyList()
        val out = mutableListOf<DetailLine>()
        for ((k, v) in obj) {
            if (out.size >= MAX_LINES) break
            line(k, v)?.let(out::add)
        }
        return out
    }

    private fun line(key: String, v: JsonElement): DetailLine? = when (v) {
        is JsonPrimitive -> scalar(v)?.let { DetailLine(key, it) }
        is JsonArray -> {
            val scalars = v.mapNotNull { (it as? JsonPrimitive)?.let(::scalar) }
            when {
                scalars.size == v.size && scalars.isNotEmpty() -> DetailLine(key, scalars.joinToString(", "))
                // a flat list of flat mappings: one row of "a: 1 · b: 2" per entry (the aftershock table)
                else -> v.mapNotNull { row(it) }.takeIf { it.isNotEmpty() }?.let { DetailLine(key, "", it) }
            }
        }
        is JsonObject -> row(v)?.let { DetailLine(key, it) }
        else -> null
    }

    /** ONE level of flat mapping, rendered as "key: value · key: value". Deeper: skipped. */
    private fun row(el: JsonElement): String? {
        val o = el as? JsonObject ?: return null
        val parts = o.mapNotNull { (k, v) -> (v as? JsonPrimitive)?.let(::scalar)?.let { "$k: $it" } }
        return parts.takeIf { it.isNotEmpty() }?.joinToString(" · ")
    }

    /** A scalar as text. `null` is absent, not "null"; a whole double loses its ".0". */
    private fun scalar(p: JsonPrimitive): String? {
        if (p is kotlinx.serialization.json.JsonNull) return null
        val s = p.contentOrNull?.takeIf { it.isNotBlank() } ?: return null
        if (p.isString) return s
        val d = s.toDoubleOrNull() ?: return s
        return if (d == Math.floor(d) && !d.isInfinite() && kotlin.math.abs(d) < 1e15) d.toLong().toString() else s
    }
}

/** Who published one block of the place report, and under what licence (shown, never hidden). */
@Serializable
data class PlaceSource(
    val name: String = "",
    val url: String? = null,
    val attribution: String? = null,
    val licence: String? = null,
)

/** Why a block has no value, in the server's own words -- `message` is already in the asked language. */
@Serializable
data class PlaceProblem(val code: String = "", val reason: String? = null, val message: String? = null)

/**
 * One block of `GET /api/place`: one dataset, one source, one `as_of` (the DATASET's own time, never
 * our read of it). `data` is null unless the status is `ok`, and an unknown value inside it is null,
 * never 0 and never the lowest class -- that honesty is the point of the endpoint, so the app carries
 * it instead of flattening it into a number.
 */
@Serializable
data class PlaceBlock(
    val status: String = "unavailable",
    val nature: String? = null,
    @SerialName("as_of") val asOf: String? = null,
    @SerialName("as_of_kind") val asOfKind: String? = null,
    val stale: Boolean = false,
    @SerialName("max_age_s") val maxAgeS: Double? = null,
    @SerialName("fetched_at") val fetchedAt: String? = null,
    val source: PlaceSource? = null,
    val error: PlaceProblem? = null,
    val missing: List<JsonElement> = emptyList(),
    val data: JsonElement? = null,
) {
    val ok: Boolean get() = status == "ok"
    val notApplicable: Boolean get() = status == "not_applicable"
    val asOfMs: Long? get() = Iso.ms(asOf)

    /** The block's own figures, read by the same tolerant reader as an event's `details`. */
    val lines: List<DetailLine> get() = Details.read(data)
}

/**
 * `GET /api/place?lat=&lon=&radius_km=&lang=`. [complete] false means at least one block is still
 * being fetched: the app says so and refetches after [retryAfterS], it never presents a partial
 * report as the whole picture.
 */
@Serializable
data class PlaceReport(
    val api: JsonElement? = null,
    @SerialName("server_time") val serverTime: String? = null,
    val query: JsonElement? = null,
    val place: JsonElement? = null,
    val complete: Boolean = true,
    @SerialName("retry_after_s") val retryAfterS: Double? = null,
    val counts: Map<String, Int> = emptyMap(),
    val blocks: Map<String, PlaceBlock> = emptyMap(),
) {
    val serverTimeMs: Long? get() = Iso.ms(serverTime)
    val okCount: Int get() = counts["ok"] ?: blocks.values.count { it.ok }

    /** The blocks in the order the screen shows them, unknown ids last (a new block is never lost). */
    fun ordered(): List<Pair<String, PlaceBlock>> =
        blocks.entries.sortedBy { (id, _) -> BLOCK_ORDER.indexOf(id).takeIf { it >= 0 } ?: BLOCK_ORDER.size }
            .map { it.key to it.value }

    companion object {
        /** The 22 blocks of app/place, in reading order: what is happening, then the place, then its past. */
        val BLOCK_ORDER = listOf(
            "alerts_now", "weather_now", "forecast_hourly", "forecast_daily", "wind",
            "sea.waves", "sea.level", "sea.temperature", "sea.buoy",
            "air", "pollen", "drought", "fire.hotspots", "fire.danger", "risk.water", "risk.country",
            "history.earthquakes", "history.significant_earthquakes", "history.tsunamis",
            "history.eruptions", "history.volcanoes", "history.cyclones",
        )
    }
}

/**
 * Some feeds hand us HTML-escaped text (Meteoalarm: "East Sterea &amp; Evvoia"). Decoded for DISPLAY,
 * into a plain text node: nothing is ever rendered as HTML, so a decoded "<" stays a character.
 */
object Entities {
    private val NUM = Regex("&#(x[0-9a-fA-F]{1,6}|[0-9]{1,7});")
    fun decode(s: String?): String {
        if (s.isNullOrEmpty() || '&' !in s) return s.orEmpty()
        val named = s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&#39;", "'").replace("&apos;", "'")
        val num = NUM.replace(named) { m ->
            val v = m.groupValues[1]
            val cp = runCatching { if (v.startsWith("x")) v.substring(1).toInt(16) else v.toInt() }.getOrNull()
            if (cp != null && Character.isValidCodePoint(cp) && cp != 0) String(Character.toChars(cp)) else m.value
        }
        // &amp; last, so "&amp;lt;" reads "&lt;" and is not decoded twice
        return num.replace("&amp;", "&")
    }
}

/** ISO-8601 parsing as the backend writes it: "2026-10-26T17:44:08.220000Z" or "+00:00". Pure. */
object Iso {
    fun ms(s: String?): Long? {
        if (s.isNullOrBlank()) return null
        return runCatching { java.time.OffsetDateTime.parse(s).toInstant().toEpochMilli() }.getOrNull()
            ?: runCatching { java.time.Instant.parse(s).toEpochMilli() }.getOrNull()
            ?: runCatching {
                // a naive stamp: the backend only writes UTC, so read it as UTC (never as local time)
                java.time.LocalDateTime.parse(s).toInstant(java.time.ZoneOffset.UTC).toEpochMilli()
            }.getOrNull()
    }
}
