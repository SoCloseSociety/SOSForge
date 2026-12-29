package co.soclose.sosforge.feature.map

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.LayersClear
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Fmt
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.feed.isEnded
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.net.Kind
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosEvent
import co.soclose.sosforge.feature.common.LiveFilter
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.ui.kit.Card
import co.soclose.sosforge.ui.kit.LinkPill
import co.soclose.sosforge.ui.kit.MetaRow
import co.soclose.sosforge.ui.kit.ScreensMode
import co.soclose.sosforge.ui.kit.SecondaryButton
import co.soclose.sosforge.ui.kit.SeverityBadge
import co.soclose.sosforge.ui.kit.SeverityGlyph
import co.soclose.sosforge.ui.kit.StateBlock
import co.soclose.sosforge.ui.kit.StatusPill
import co.soclose.sosforge.ui.kit.Tone
import co.soclose.sosforge.ui.kit.rememberNow
import co.soclose.sosforge.ui.theme.SeverityFill
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space
import kotlinx.coroutines.delay
import org.maplibre.android.MapLibre
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.camera.CameraUpdateFactory
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style
import org.maplibre.android.style.expressions.Expression
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.FillLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.android.style.sources.GeoJsonSource
import org.maplibre.geojson.Feature
import org.maplibre.geojson.FeatureCollection
import org.maplibre.geojson.Point
import org.maplibre.geojson.Polygon

/**
 * The basemap is OpenFreeMap, as on the web (frontend/src/components/MapView.tsx): OpenStreetMap vector
 * tiles, no key, no quota. Lunaire uses the web's `dark` style, Doux the `positron` light one.
 * A basemap outage degrades the picture, never the alerts: the style falls back to a plain background
 * and the markers still draw; a map that cannot start at all (no GL) shows a fallback and the feed runs.
 */
object MapStyle {
    const val DARK = "https://tiles.openfreemap.org/styles/dark"
    const val LIGHT = "https://tiles.openfreemap.org/styles/positron"

    fun fallback(dark: Boolean): String =
        """{"version":8,"sources":{},"layers":[{"id":"base","type":"background","paint":{"background-color":"${if (dark) "#0d0d0d" else "#efe6d6"}"}}]}"""

    /** Marker size from magnitude (logarithmic energy, as the web), or from severity when there is none. */
    fun radius(e: SosEvent): Float {
        val w = e.magnitude ?: if (e.severityOf == Severity.EXTREME) 6.0 else 4.0
        return (3.0 + (w.coerceIn(0.0, 9.0) / 9.0) * (w.coerceIn(0.0, 9.0) / 9.0) * 19.0).toFloat()
    }

    fun events(events: List<SosEvent>): FeatureCollection = FeatureCollection.fromFeatures(
        events.filter { it.hasPosition }.map { e ->
            Feature.fromGeometry(Point.fromLngLat(e.lon!!, e.lat!!)).apply {
                addStringProperty("id", e.id)
                addStringProperty("color", SeverityFill.hex(e.severityOf))
                addNumberProperty("r", radius(e))
                addNumberProperty("rank", e.severityOf.rank)
            }
        },
    )

    fun places(places: List<Place>): FeatureCollection = FeatureCollection.fromFeatures(
        places.map { p ->
            val ring = Geo.circle(p.lat, p.lon, p.radiusKm.toDouble()).map { (la, lo) -> Point.fromLngLat(lo, la) }
            Feature.fromGeometry(Polygon.fromLngLats(listOf(ring))).apply { addStringProperty("name", p.name) }
        },
    )
}

@Composable
fun MapScreen(focusId: String?, onOpen: (String) -> Unit) {
    val ctx = LocalContext.current
    val app = ctx.app
    val feed by app.feed.collectAsStateWithLifecycle()
    val places by app.prefs.places.collectAsStateWithLifecycle()
    val version by app.version.collectAsStateWithLifecycle()
    val world by app.world.collectAsStateWithLifecycle()
    val severeWorld by app.severeWorld.collectAsStateWithLifecycle()
    val link = rememberLink()
    val deviceNow = rememberNow(5_000L)
    val now = feed.serverNow(deviceNow)
    val dark = Sos.colors.dark
    var picked by rememberSaveable { mutableStateOf(focusId) }
    var failed by remember { mutableStateOf<String?>(null) }

    // On a ZONED server the socket only carries the owner's zones, so `feed.events` is the zones and
    // nothing else: 0.1.3's map was an EMPTY map for a user with no place, and a zones-only map for
    // everyone else, with no explanation. LiveScreen already falls back to the REST world list; this
    // is the same fallback, merged in rather than swapped, so a zone event is never lost to it.
    val zonedServer = version?.wsScope == true
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(zonedServer) {
        if (ScreensMode.on || !zonedServer) return@LaunchedEffect
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                app.refreshWorld()
                delay(60_000L)
            }
        }
    }
    val extra = if (zonedServer) (world?.events.orEmpty() + severeWorld?.events.orEmpty()) else emptyList()
    val all = remember(feed.events, extra) {
        if (extra.isEmpty()) feed.events else {
            val have = feed.events.mapTo(HashSet()) { it.id }
            feed.events + extra.filter { have.add(it.id) }
        }
    }
    val shown = remember(all, now / 60_000L) {
        LiveFilter.apply(all, LiveFilter.DEFAULT_WINDOW, Kind.entries.map { it.key }.toSet(), now).filter { !it.isEnded(now) }
    }
    // the card and the camera read the SAME merged list: "Show on map" on a world event used to open
    // an unfocused, card-less map because both looked only at the zoned feed
    fun byId(id: String): SosEvent? = all.firstOrNull { it.id == id }
    val preview = LocalInspectionMode.current || ScreensMode.on
    // the pills may take one line or several: the map's credits go under them, whatever their height
    var pillsPx by remember { mutableIntStateOf(0) }

    Box(Modifier.fillMaxSize()) {
        if (preview || failed != null) {
            MapFallback(failed)
        } else {
            LiveMap(
                events = shown, places = places, dark = dark, focus = focusId?.let { byId(it) },
                onPick = { picked = it }, onFail = { failed = it }, creditsTopPx = pillsPx,
            )
        }
        FlowRow(Modifier.align(Alignment.TopStart).onSizeChanged { pillsPx = it.height }.testTag(MAP_PILLS).padding(Space.m), horizontalArrangement = Arrangement.spacedBy(Space.xs), verticalArrangement = Arrangement.spacedBy(Space.xs)) {
            LinkPill(link)
            // the world half of this map is a REST read: it never wears the LIVE pill, it says its age
            if (zonedServer) {
                val at = world?.at?.takeIf { it > 0 }
                StatusPill(
                    if (at != null) stringResource(R.string.map_world_age, Fmt.age(ctx, (deviceNow - at).coerceAtLeast(0) / 1000)) else stringResource(R.string.live_title_checking),
                    if (world?.error != null) Tone.WATCH else Tone.NEUTRAL,
                )
            }
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(Space.m), verticalArrangement = Arrangement.spacedBy(Space.s)) {
            val e = picked?.let { byId(it) }
            if (e != null) {
                Card(Modifier.widthIn(max = 560.dp)) {
                    Row(verticalAlignment = Alignment.Top) {
                        Column(Modifier.weight(1f)) {
                            MetaRow {
                                SeverityBadge(e.severityOf)
                                Text(stringResource(Words.kind(e.kindOf)), style = Sos.type.small, color = Sos.colors.t2)
                            }
                            Text(e.displayPlace, style = Sos.type.bodyStrong, color = Sos.colors.t1, maxLines = 2)
                            e.timeMs?.let { Text(Fmt.age(ctx, (now - it) / 1000), style = Sos.type.meta, color = Sos.colors.t3) }
                        }
                        IconButton(onClick = { picked = null }) { Icon(Icons.Outlined.Close, stringResource(R.string.close), tint = Sos.colors.t2) }
                    }
                    SecondaryButton(stringResource(R.string.map_open_detail), { onOpen(e.id) })
                }
            }
            Legend()
        }
    }
}

/** The pills over the map; the credits start at this node's bottom, its lower margin included. */
internal const val MAP_PILLS = "map-pills"

@Composable
private fun Legend() {
    Card(Modifier.widthIn(max = 560.dp)) {
        MetaRow {
            Severity.entries.reversed().forEach { s ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    SeverityGlyph(s, size = 10.dp)
                    Spacer(Modifier.width(4.dp))
                    Text(stringResource(Words.severity(s)), style = Sos.type.meta, color = Sos.colors.sev.of(s))
                }
            }
        }
    }
}

@Composable
private fun MapFallback(reason: String?) {
    Box(Modifier.fillMaxSize().padding(top = 64.dp), contentAlignment = Alignment.TopCenter) {
        StateBlock(
            stringResource(R.string.map_unavailable),
            body = stringResource(R.string.map_unavailable_body) + (reason?.let { "\n($it)" } ?: ""),
            icon = Icons.Outlined.LayersClear,
        )
    }
}

/**
 * The MapLibre view, inside a try/catch (lesson 3): a rendering library must never take the feed
 * down. Its lifecycle follows the screen's.
 */
@Composable
private fun LiveMap(events: List<SosEvent>, places: List<Place>, dark: Boolean, focus: SosEvent?, onPick: (String) -> Unit, onFail: (String) -> Unit, creditsTopPx: Int) {
    val ctx = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val created = remember { runCatching { createMap(ctx) } }
    val view = created.getOrNull()
    if (view == null) {
        LaunchedEffect(Unit) { onFail(created.exceptionOrNull()?.javaClass?.simpleName ?: "MapView") }
        return
    }
    var map by remember { mutableStateOf<MapLibreMap?>(null) }
    var style by remember { mutableStateOf<Style?>(null) }

    DisposableEffect(owner, view) {
        val obs = LifecycleEventObserver { _, ev ->
            runCatching {
                when (ev) {
                    Lifecycle.Event.ON_START -> view.onStart()
                    Lifecycle.Event.ON_RESUME -> view.onResume()
                    Lifecycle.Event.ON_PAUSE -> view.onPause()
                    Lifecycle.Event.ON_STOP -> view.onStop()
                    else -> Unit
                }
            }
        }
        owner.lifecycle.addObserver(obs)
        onDispose {
            owner.lifecycle.removeObserver(obs)
            runCatching { view.onStop(); view.onDestroy() }
        }
    }

    LaunchedEffect(view, dark) {
        runCatching {
            view.getMapAsync { m ->
                map = m
                m.uiSettings.isRotateGesturesEnabled = false
                m.uiSettings.isTiltGesturesEnabled = false
                // the legend and the picked-event card live at the bottom: the OpenStreetMap
                // attribution (required by its licence) and the logo go to the right, under the pills
                m.uiSettings.attributionGravity = android.view.Gravity.TOP or android.view.Gravity.END
                m.uiSettings.logoGravity = android.view.Gravity.TOP or android.view.Gravity.END
                m.cameraPosition = CameraPosition.Builder().target(LatLng(20.0, 10.0)).zoom(1.2).build()
                view.addOnDidFailLoadingMapListener {
                    // the basemap host is down or blocked: a plain background, the markers still draw
                    m.setStyle(Style.Builder().fromJson(MapStyle.fallback(dark))) { s -> style = s; addLayers(s) }
                }
                m.setStyle(Style.Builder().fromUri(if (dark) MapStyle.DARK else MapStyle.LIGHT)) { s -> style = s; addLayers(s) }
                m.addOnMapClickListener { ll ->
                    val pt = m.projection.toScreenLocation(ll)
                    val f = m.queryRenderedFeatures(pt, "sos-events").firstOrNull()
                    f?.getStringProperty("id")?.let(onPick)
                    f != null
                }
            }
        }.onFailure { onFail(it.javaClass.simpleName) }
    }

    // seen on the real Fold (0.2.0): pinned to the top edge, the logo covered the "World list" pill
    LaunchedEffect(map, creditsTopPx) {
        val ui = map?.uiSettings ?: return@LaunchedEffect
        val px = (8 * view.resources.displayMetrics.density).toInt()
        runCatching {
            ui.setAttributionMargins(0, creditsTopPx, px, 0)
            ui.setLogoMargins(0, creditsTopPx, 12 * px, 0)
        }
    }

    LaunchedEffect(style, events) {
        runCatching { style?.getSourceAs<GeoJsonSource>("sos-events")?.setGeoJson(MapStyle.events(events)) }
    }
    LaunchedEffect(style, places) {
        runCatching { style?.getSourceAs<GeoJsonSource>("sos-places")?.setGeoJson(MapStyle.places(places)) }
    }
    LaunchedEffect(map, focus?.id) {
        val m = map ?: return@LaunchedEffect
        val f = focus ?: return@LaunchedEffect
        if (f.hasPosition) {
            runCatching { m.animateCamera(CameraUpdateFactory.newLatLngZoom(LatLng(f.lat!!, f.lon!!), 5.0)) }
            onPick(f.id)
        }
    }

    AndroidView(factory = { view }, modifier = Modifier.fillMaxSize())
}

private fun createMap(ctx: Context): MapView {
    MapLibre.getInstance(ctx)
    return MapView(ctx).apply { onCreate(null) }
}

private fun addLayers(s: Style) {
    if (s.getSource("sos-places") == null) s.addSource(GeoJsonSource("sos-places", FeatureCollection.fromFeatures(emptyList())))
    if (s.getSource("sos-events") == null) s.addSource(GeoJsonSource("sos-events", FeatureCollection.fromFeatures(emptyList())))
    if (s.getLayer("sos-places-fill") == null) s.addLayer(
        FillLayer("sos-places-fill", "sos-places").withProperties(PropertyFactory.fillColor("#45c9e6"), PropertyFactory.fillOpacity(0.07f)),
    )
    if (s.getLayer("sos-places-line") == null) s.addLayer(
        LineLayer("sos-places-line", "sos-places").withProperties(PropertyFactory.lineColor("#45c9e6"), PropertyFactory.lineWidth(1.5f), PropertyFactory.lineOpacity(0.8f)),
    )
    if (s.getLayer("sos-events") == null) s.addLayer(
        CircleLayer("sos-events", "sos-events").withProperties(
            PropertyFactory.circleColor(Expression.get("color")),
            PropertyFactory.circleRadius(Expression.get("r")),
            PropertyFactory.circleOpacity(0.85f),
            PropertyFactory.circleStrokeColor("#05070a"),
            PropertyFactory.circleStrokeWidth(1f),
            // the most severe draw on top
            PropertyFactory.circleSortKey(Expression.get("rank")),
        ),
    )
}
