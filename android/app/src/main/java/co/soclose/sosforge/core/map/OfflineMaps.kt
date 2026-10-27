package co.soclose.sosforge.core.map

import android.content.Context
import android.os.Build
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import co.soclose.sosforge.app
import co.soclose.sosforge.core.geo.Place
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import org.maplibre.android.MapLibre
import org.maplibre.android.geometry.LatLngBounds
import org.maplibre.android.offline.OfflineManager
import org.maplibre.android.offline.OfflineRegion
import org.maplibre.android.offline.OfflineRegionError
import org.maplibre.android.offline.OfflineRegionStatus
import org.maplibre.android.offline.OfflineTilePyramidRegionDefinition
import kotlin.math.PI
import kotlin.math.asinh
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.tan

/** The basemap styles (frontend/src/components/MapView.tsx, OpenFreeMap): one per theme. */
object MapStyles {
    const val DARK = "https://tiles.openfreemap.org/styles/dark"
    const val LIGHT = "https://tiles.openfreemap.org/styles/positron"
    val ALL = listOf(DARK, LIGHT)

    /**
     * Where our copy of [remote] without its unused sources ([StyleStrip]) lives in MapLibre's database.
     * A `.invalid` host (RFC 2606) on purpose: no network can ever answer for it, so nothing but that
     * database copy is ever read under this name. Only the PACKS use it; the map keeps the remote style.
     */
    fun local(remote: String): String = "https://sosforge-offline.invalid/styles/" + remote.substringAfterLast('/') + ".json"

    fun tag(style: String): String = if (style == DARK || style == local(DARK)) "dark" else "light"
}

/**
 * A style without the sources no layer draws. MapLibre's offline download fetches EVERY source of a
 * style: OpenFreeMap's `dark` and `positron` declare `ne2_shaded`, a Natural Earth relief raster no
 * layer of theirs uses, and it was 104 MB of a 157 MB world pack (measured 2026-10-27). Pure
 * (StyleStripTest, on the two styles as served that day). Null when the text is not a style.
 */
object StyleStrip {
    fun strip(json: String): String? {
        val root = runCatching { co.soclose.sosforge.core.net.SosJson.parseToJsonElement(json) }.getOrNull() as? kotlinx.serialization.json.JsonObject ?: return null
        val sources = root["sources"] as? kotlinx.serialization.json.JsonObject ?: return null
        val layers = root["layers"] as? kotlinx.serialization.json.JsonArray ?: return null
        val used = layers.mapNotNull { l ->
            ((l as? kotlinx.serialization.json.JsonObject)?.get("source") as? kotlinx.serialization.json.JsonPrimitive)?.content
        }.toSet()
        if (used.isEmpty() || !sources.keys.containsAll(used)) return null
        return kotlinx.serialization.json.JsonObject(root + ("sources" to kotlinx.serialization.json.JsonObject(sources.filterKeys { it in used }))).toString()
    }
}

/**
 * Which offline packs should exist, pure (PackPlanTest). Measured in the real MapLibre database of the
 * fold34 emulator after a full download on 2026-10-27 (files/mbgl-offline.db, 157 MB, read with sqlite):
 *  - OpenMapTiles vector tiles, per zoom for the whole world: z0 0.05 MB, z1 0.45, z2 6.7, z3 9.0,
 *    z4 12.8 (so 0..3 = 16 MB, 0..4 = 29 MB); a 300 km place (Tokyo) at 5..9: 171 tiles, 8.1 MB;
 *  - BOTH OpenFreeMap styles also declare `ne2_shaded`, a Natural Earth relief RASTER that no layer of
 *    `dark` or `positron` draws, and MapLibre downloads every source of a style: a 256 px raster is
 *    fetched one zoom deeper, so the world at 0..4 pulled 1364 relief PNGs, 104 MB (z5 alone 72 MB),
 *    70 % of the database for nothing on screen. At 0..3 the relief is 31 MB.
 *  - glyphs and sprites, 6.5 MB, shared by every pack.
 * So: the world at 0..3 (about 54 MB on disk with the glyphs, vector tiles overzoom cleanly to z5),
 * and each place from zoom 5 down to the deepest zoom whose CUMULATIVE tile count stays within
 * [PLACE_TILE_BUDGET] (5..9 for 300 km, deeper for a smaller radius, never past [PLACE_MAX_ZOOM]).
 * The two styles share their tiles (one TileJSON): the second style costs only its style and sprites.
 * Dropping the unused relief needs a style without it, served from a URL (MapLibre's offline download
 * reads a style from the network only): reported, not hacked around here.
 */
object PackPlan {
    /** The world with the remote style (its relief raster included): 0..3, about 54 MB. */
    const val WORLD_MAX_ZOOM = 3
    /** The world with our stripped style: 0..4 is 29 MB of vector tiles, no relief. */
    const val WORLD_MAX_ZOOM_STRIPPED = 4
    const val PLACE_MIN_ZOOM = 5
    const val PLACE_MAX_ZOOM = 12
    const val PLACE_TILE_BUDGET = 200
    /** The map's own cache, beside the packs (MapLibre's default is 50 MB too; said here on purpose). */
    const val AMBIENT_CACHE_BYTES = 50L * 1024 * 1024

    @Serializable
    data class Bounds(val south: Double, val west: Double, val north: Double, val east: Double)

    @Serializable
    data class Spec(val key: String, val style: String, val bounds: Bounds, val minZoom: Int, val maxZoom: Int, val placeId: String?)

    val WORLD = Bounds(-85.0, -180.0, 85.0, 180.0)

    /** The square around a place's radius, clamped to the Web Mercator band and the antimeridian. */
    fun bounds(p: Place): Bounds {
        val dLat = p.radiusKm / 111.0
        val dLon = p.radiusKm / (111.0 * cos(Math.toRadians(p.lat)).coerceAtLeast(0.05))
        return Bounds(
            (p.lat - dLat).coerceIn(-85.0, 85.0), (p.lon - dLon).coerceIn(-180.0, 180.0),
            (p.lat + dLat).coerceIn(-85.0, 85.0), (p.lon + dLon).coerceIn(-180.0, 180.0),
        )
    }

    private fun tileX(lon: Double, z: Int): Int = floor((lon + 180.0) / 360.0 * (1 shl z)).toInt().coerceIn(0, (1 shl z) - 1)
    private fun tileY(lat: Double, z: Int): Int =
        floor((1 - asinh(tan(Math.toRadians(lat))) / PI) / 2 * (1 shl z)).toInt().coerceIn(0, (1 shl z) - 1)

    fun tilesAt(b: Bounds, z: Int): Long =
        (tileX(b.east, z) - tileX(b.west, z) + 1).toLong() * (tileY(b.south, z) - tileY(b.north, z) + 1).toLong()

    fun tiles(b: Bounds, minZ: Int, maxZ: Int): Long = (minZ..maxZ).sumOf { tilesAt(b, it) }

    fun placeMaxZoom(b: Bounds): Int {
        var z = PLACE_MIN_ZOOM
        while (z < PLACE_MAX_ZOOM && tiles(b, PLACE_MIN_ZOOM, z + 1) <= PLACE_TILE_BUDGET) z++
        return z
    }

    /**
     * [stripped]: the remote styles whose stripped copy is in the database ([MapStyles.local]). For
     * those, the packs download through the copy (no relief, the world one zoom deeper), and one tiny
     * pack keeps the REMOTE style at zoom 0 ("style|dark"): the map loads the remote style, and in
     * airplane mode it must find it, its sprites and its glyphs in the database (5 relief tiles, 0.6 MB).
     */
    fun wanted(places: List<Place>, styles: List<String> = MapStyles.ALL, stripped: Set<String> = emptySet()): List<Spec> = styles.flatMap { remote ->
        val tag = MapStyles.tag(remote)
        val copy = remote in stripped
        val style = if (copy) MapStyles.local(remote) else remote
        val pin = if (copy) listOf(Spec("style|$tag", remote, WORLD, 0, 0, null)) else emptyList()
        pin + Spec("world|$tag", style, WORLD, 0, if (copy) WORLD_MAX_ZOOM_STRIPPED else WORLD_MAX_ZOOM, null) + places.map { p ->
            val b = bounds(p)
            // the radius is part of the key: a new radius is a new pack (the old one goes)
            Spec("place:${p.id}:${p.radiusKm}|$tag", style, b, PLACE_MIN_ZOOM, placeMaxZoom(b), p.id)
        }
    }

    /**
     * Keys to delete (a removed place, a changed radius, or a pack whose definition is no longer the
     * wanted one: another style URL or zoom range, e.g. the 0.1.2 world going from 0..4 to 0..3) and
     * specs to create. [existingDefs]: key to [defOf] of the pack on the phone (unknown keys: kept).
     */
    fun diff(existing: Set<String>, wanted: List<Spec>, existingDefs: Map<String, String> = emptyMap()): Pair<Set<String>, List<Spec>> {
        val byKey = wanted.associateBy { it.key }
        val stale = existing.filter { k -> existingDefs[k]?.let { d -> byKey[k]?.let { defOf(it) } != d } == true }.toSet()
        val drop = (existing - byKey.keys) + stale
        return drop to wanted.filter { it.key !in existing || it.key in stale }
    }

    /** What makes two packs the same download: the style and the zoom range (the bounds follow the key). */
    fun defOf(spec: Spec): String = defOf(spec.style, spec.minZoom, spec.maxZoom)
    fun defOf(style: String, minZoom: Int, maxZoom: Int): String = "$style|$minZoom..$maxZoom"
}

/** One pack as Settings shows it. */
data class PackState(
    val key: String,
    val placeId: String?,
    val completed: Long = 0,
    val required: Long = 0,
    val bytes: Long = 0,
    val complete: Boolean = false,
    val error: String? = null,
)

/**
 * The offline packs, through MapLibre's OfflineManager (main thread only, as MapLibre requires).
 * Downloads run on UNMETERED networks only: a metered network pauses every pack, the next unmetered
 * one resumes them (also from the background, through [OfflineMapWorker] with an UNMETERED constraint).
 * A removed place, or a place whose radius changed, loses its pack.
 */
class OfflineMaps(private val ctx: Context) {
    private val _packs = MutableStateFlow<Map<String, PackState>>(emptyMap())
    val packs: StateFlow<Map<String, PackState>> = _packs.asStateFlow()
    private val regions = mutableMapOf<String, OfflineRegion>()
    private var unmetered = false
    @Volatile private var ready = false

    /** MapLibre's native part cannot load on the JVM (unit and screenshot tests): nothing happens there. */
    private val available: Boolean get() = Build.FINGERPRINT != "robolectric" && runCatching { MapLibre.getInstance(ctx) }.isSuccess

    private fun manager(): OfflineManager? {
        if (!available) return null
        val m = OfflineManager.getInstance(ctx)
        if (!ready) {
            ready = true
            m.setMaximumAmbientCacheSize(PackPlan.AMBIENT_CACHE_BYTES, null)
        }
        return m
    }

    /**
     * Puts our stripped copy of each style ([StyleStrip]) in MapLibre's database under [MapStyles.local],
     * once a day at most (a style is 2 to 3 KB). A copy put in the last 30 days stays usable offline;
     * a fetch or strip that fails leaves the packs on the remote style, as before.
     */
    suspend fun prepareStyles(http: okhttp3.OkHttpClient) {
        if (!available) return
        val prefs = ctx.app.prefs
        val now = System.currentTimeMillis()
        for (remote in MapStyles.ALL) {
            val key = "offline_style_at:" + MapStyles.tag(remote)
            if (now - prefs.getLong(key) < STYLE_REFRESH_MS) continue
            val body = withContext(Dispatchers.IO) {
                runCatching {
                    http.newCall(okhttp3.Request.Builder().url(remote).build()).execute().use { r -> if (r.isSuccessful) r.body?.string() else null }
                }.getOrNull()
            } ?: continue
            val copy = StyleStrip.strip(body) ?: continue
            val put = withContext(Dispatchers.Main) {
                runCatching {
                    // seconds since 1970 (MapLibre's put API); never revalidated: no network serves this name
                    manager()?.putResourceWithUrl(MapStyles.local(remote), copy.toByteArray(), now / 1000, (now + STYLE_KEEP_MS) / 1000, null, false)
                }.isSuccess
            }
            if (put) prefs.putLong(key, now)
        }
    }

    /** The styles whose copy is in the database and still within its 30 days. */
    fun strippedStyles(): Set<String> {
        val prefs = ctx.app.prefs
        val now = System.currentTimeMillis()
        return MapStyles.ALL.filter { now - prefs.getLong("offline_style_at:" + MapStyles.tag(it)) < STYLE_KEEP_MS }.toSet()
    }

    /** Must run on the main thread. */
    fun sync(places: List<Place>, unmeteredNow: Boolean) {
        unmetered = unmeteredNow
        val m = runCatching { manager() }.getOrNull() ?: return
        m.listOfflineRegions(object : OfflineManager.ListOfflineRegionsCallback {
            override fun onList(offlineRegions: Array<OfflineRegion>?) {
                val byKey = offlineRegions.orEmpty().associateBy { keyOf(it) }
                val defs = byKey.mapNotNull { (k, r) ->
                    (r.definition as? OfflineTilePyramidRegionDefinition)?.let { d -> d.styleURL?.let { st -> k to PackPlan.defOf(st, d.minZoom.toInt(), d.maxZoom.toInt()) } }
                }.toMap()
                val wanted = PackPlan.wanted(places, stripped = strippedStyles())
                val (drop, create) = PackPlan.diff(byKey.keys, wanted, defs)
                drop.forEach { k ->
                    byKey[k]?.let { r ->
                        r.setDownloadState(OfflineRegion.STATE_INACTIVE)
                        if (regions[k] === r) regions.remove(k)
                        r.delete(object : OfflineRegion.OfflineRegionDeleteCallback {
                            override fun onDelete() {
                                // a replaced pack (same key, new definition) is already tracked again: keep that one
                                if (regions[k] == null) _packs.value = _packs.value - k
                            }
                            override fun onError(error: String) {
                                _packs.value = _packs.value + (k to (_packs.value[k] ?: PackState(k, null)).copy(error = error))
                            }
                        })
                    }
                }
                byKey.filterKeys { it !in drop }.forEach { (k, r) -> track(k, r, wanted.firstOrNull { it.key == k }?.placeId) }
                create.forEach { spec -> create(m, spec) }
            }

            override fun onError(error: String) = Unit
        })
    }

    /** The network changed: resume on unmetered, pause on metered. Main thread. */
    fun onNetwork(unmeteredNow: Boolean) {
        unmetered = unmeteredNow
        regions.forEach { (k, r) -> if (_packs.value[k]?.complete != true) r.setDownloadState(if (unmetered) OfflineRegion.STATE_ACTIVE else OfflineRegion.STATE_INACTIVE) }
    }

    val allComplete: Boolean get() = _packs.value.isNotEmpty() && _packs.value.values.all { it.complete }

    /** The database on disk (packs + the ambient cache): what Settings says this costs the phone. */
    val bytesOnDisk: Long get() = runCatching { java.io.File(ctx.filesDir, "mbgl-offline.db").length() }.getOrDefault(0L)

    private fun create(m: OfflineManager, spec: PackPlan.Spec) {
        val b = LatLngBounds.from(spec.bounds.north, spec.bounds.east, spec.bounds.south, spec.bounds.west)
        val def = OfflineTilePyramidRegionDefinition(spec.style, b, spec.minZoom.toDouble(), spec.maxZoom.toDouble(), ctx.resources.displayMetrics.density)
        m.createOfflineRegion(def, spec.key.toByteArray(), object : OfflineManager.CreateOfflineRegionCallback {
            override fun onCreate(offlineRegion: OfflineRegion) = track(spec.key, offlineRegion, spec.placeId)
            override fun onError(error: String) {
                _packs.value = _packs.value + (spec.key to PackState(spec.key, spec.placeId, error = error))
            }
        })
    }

    private fun track(key: String, r: OfflineRegion, placeId: String?) {
        regions[key] = r
        r.setObserver(object : OfflineRegion.OfflineRegionObserver {
            override fun onStatusChanged(status: OfflineRegionStatus) {
                _packs.value = _packs.value + (key to PackState(
                    key, placeId, status.completedResourceCount, status.requiredResourceCount, status.completedResourceSize, status.isComplete,
                ))
                if (status.isComplete) r.setDownloadState(OfflineRegion.STATE_INACTIVE)
            }

            override fun onError(error: OfflineRegionError) {
                _packs.value = _packs.value + (key to (_packs.value[key] ?: PackState(key, placeId)).copy(error = error.reason))
            }

            override fun mapboxTileCountLimitExceeded(limit: Long) {
                _packs.value = _packs.value + (key to (_packs.value[key] ?: PackState(key, placeId)).copy(error = "tile limit $limit"))
            }
        })
        r.setDownloadState(if (unmetered) OfflineRegion.STATE_ACTIVE else OfflineRegion.STATE_INACTIVE)
    }

    private fun keyOf(r: OfflineRegion): String = runCatching { String(r.metadata) }.getOrDefault("")

    companion object {
        const val STYLE_REFRESH_MS = 24 * 3_600_000L
        const val STYLE_KEEP_MS = 30 * 24 * 3_600_000L

        /** Ask WorkManager to finish the packs on the next unmetered network, app open or not. */
        fun schedule(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<OfflineMapWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).build())
                .build()
            runCatching { WorkManager.getInstance(ctx).enqueueUniqueWork("sos-offline-map", ExistingWorkPolicy.KEEP, req) }
        }
    }
}

/** Runs only on an unmetered network: starts the packs and waits (at most 9 min) for them. */
class OfflineMapWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext.app
        withContext(Dispatchers.Main) { app.offline.sync(app.prefs.places.value, unmeteredNow = true) }
        repeat(9 * 12) {
            if (app.offline.allComplete) return Result.success()
            delay(5_000L)
        }
        // not done: run again on the next unmetered window
        return Result.retry()
    }
}
