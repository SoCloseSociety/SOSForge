package co.soclose.sosforge.feature.places

import co.soclose.sosforge.ui.kit.readingColumn
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AddLocationAlt
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Fmt
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.feed.isCurrentAlert
import co.soclose.sosforge.core.feed.isEnded
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.net.ApiError
import co.soclose.sosforge.core.net.PlaceBlock
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosEvent
import co.soclose.sosforge.feature.common.EventRow
import co.soclose.sosforge.feature.common.FeedStatusRules
import co.soclose.sosforge.feature.common.Known
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.socle.Bouton
import co.soclose.sosforge.socle.CarteSuivi
import co.soclose.sosforge.socle.Etat
import co.soclose.sosforge.socle.Popup
import co.soclose.sosforge.ui.kit.LoadingState
import co.soclose.sosforge.ui.kit.PageHero
import co.soclose.sosforge.ui.kit.PrimaryButton
import co.soclose.sosforge.ui.kit.ShowMore
import co.soclose.sosforge.ui.kit.StateBlock
import co.soclose.sosforge.ui.kit.StatusPill
import co.soclose.sosforge.ui.kit.TextAction
import co.soclose.sosforge.ui.kit.Tone
import co.soclose.sosforge.ui.kit.rememberNow
import co.soclose.sosforge.ui.kit.twoColumns
import co.soclose.sosforge.ui.kit.windowDp
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space

/** The events within a place's reach, nearest first: running alerts, and point events of the last 24 h. Pure. */
object Nearby {
    fun of(place: Place, events: List<SosEvent>, serverNow: Long, max: Int = 3): List<Pair<SosEvent, Double>> =
        events.asSequence()
            .filter { !it.isEnded(serverNow) && (it.isCurrentAlert(serverNow) || (it.timeMs ?: 0L) >= serverNow - 86_400_000L) }
            .mapNotNull { e -> Geo.distanceKm(place, e)?.takeIf { it <= Geo.reachKm(place, e) }?.let { e to it } }
            .sortedWith(compareByDescending<Pair<SosEvent, Double>> { it.first.severityOf.rank }.thenBy { it.second })
            .take(max)
            .toList()
}

/** A place's state in one shape and one word. "Quiet" needs a feed that was really read. Pure (SocleTest). */
enum class Watched { QUIET, NEARBY, SEVERE, CHECKING, UNREAD;

    companion object {
        fun of(near: List<SosEvent>, known: Known): Watched = when {
            near.any { it.severityOf.rank >= Severity.SEVERE.rank } -> SEVERE
            near.isNotEmpty() -> NEARBY
            known == Known.YES -> QUIET
            known == Known.LOADING -> CHECKING
            else -> UNREAD
        }
    }
}

/** Places: the zones the owner watches, each with what is happening inside it right now. */
@Composable
fun PlacesScreen(onOpen: (String) -> Unit) {
    val ctx = LocalContext.current
    val app = ctx.app
    val places by app.prefs.places.collectAsStateWithLifecycle()
    val feed by app.feed.collectAsStateWithLifecycle()
    val deviceNow = rememberNow(5_000L)
    val now = feed.serverNow(deviceNow)
    val known = FeedStatusRules.known(rememberLink(), feed)
    // one sheet at a time: each of these replaces the other
    var adding by rememberSaveable { mutableStateOf(false) }
    var editing by rememberSaveable { mutableStateOf<String?>(null) }
    var removing by rememberSaveable { mutableStateOf<String?>(null) }
    // the briefing left open, held above the grid: folding changes the columns, not what is open
    var briefing by rememberSaveable { mutableStateOf<String?>(null) }
    val (w, h) = windowDp()
    val two = twoColumns(w, h)

    fun save(next: List<Place>) {
        app.prefs.setPlaces(next)
        app.watch.reconcile()
    }

    LazyColumn(if (two) Modifier.fillMaxSize() else Modifier.fillMaxHeight().readingColumn().fillMaxWidth(), contentPadding = PaddingValues(horizontal = Space.gutter, vertical = Space.s), verticalArrangement = Arrangement.spacedBy(Space.m)) {
        item(key = "hero") {
            PageHero(
                title = stringResource(R.string.places_title),
                sentence = stringResource(R.string.places_sentence),
                action = if (places.size < Place.MAX_PLACES) {
                    { PrimaryButton(stringResource(R.string.places_add), { adding = true }, icon = Icons.Outlined.AddLocationAlt) }
                } else null,
            )
        }
        if (places.isEmpty()) item(key = "empty") {
            StateBlock(stringResource(R.string.places_empty_title), body = stringResource(R.string.places_empty_body), icon = Icons.Outlined.Place)
        }
        val chunks = if (two) places.chunked(2) else places.map { listOf(it) }
        items(chunks, key = { c -> c.joinToString { it.id } }) { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.m)) {
                row.forEach { p ->
                    val near = remember(feed.events, p, now / 30_000L) { Nearby.of(p, feed.events, now, max = Int.MAX_VALUE) }
                    val state = Watched.of(near.map { it.first }, known)
                    CarteSuivi(
                        nom = p.name,
                        role = stringResource(R.string.place_within, Fmt.km(ctx, p.radiusKm.toDouble())),
                        etat = when (state) {
                            Watched.QUIET -> Etat.Ok
                            Watched.NEARBY -> Etat.Attention
                            Watched.SEVERE -> Etat.Alerte
                            Watched.CHECKING, Watched.UNREAD -> Etat.Inconnu
                        },
                        etatMot = when (state) {
                            Watched.QUIET -> stringResource(R.string.state_quiet)
                            Watched.NEARBY, Watched.SEVERE -> pluralStringResource(R.plurals.place_nearby, near.size, near.size)
                            Watched.CHECKING -> stringResource(R.string.live_title_checking)
                            Watched.UNREAD -> stringResource(R.string.state_unread)
                        },
                        vu = FeedStatusRules.dataAt(feed)?.let { Fmt.age(ctx, (deviceNow - it).coerceAtLeast(0) / 1000) },
                        icone = Icons.Outlined.Place,
                        modifier = Modifier.weight(1f),
                        surAppui = { editing = p.id },
                    ) {
                        Column {
                            if (state == Watched.QUIET) Text(stringResource(R.string.places_quiet, p.radiusKm), style = Sos.type.small, color = Sos.colors.t2)
                            near.take(3).forEach { (e, _) -> EventRow(e, now, listOf(p), selected = false, onClick = { onOpen(e.id) }) }
                            PlaceBriefing(p, open = briefing == p.id) { briefing = if (briefing == p.id) null else p.id }
                        }
                    }
                }
                if (row.size == 1 && two) Spacer(Modifier.weight(1f))
            }
        }
        item(key = "privacy") {
            Text(stringResource(R.string.places_privacy), style = Sos.type.meta, color = Sos.colors.t3, modifier = Modifier.fillMaxWidth())
        }
    }

    val cancel = stringResource(R.string.cancel)
    val half = Modifier.fillMaxHeight()
    if (adding) Popup(
        stringResource(R.string.places_add), { adding = false },
        pied = { Bouton(cancel, half.weight(1f)) { adding = false } },
    ) {
        PlaceAdder(onAdd = { p ->
            save(places + p)
            adding = false
        }, onLocated = { adding = false })
    }
    places.firstOrNull { it.id == editing }?.let { p ->
        Popup(
            p.name, { editing = null },
            pied = {
                Bouton(stringResource(R.string.place_remove_do), half.weight(1f), danger = true) { editing = null; removing = p.id }
                Bouton(stringResource(R.string.done), half.weight(1f), principal = true) { editing = null }
            },
        ) {
            PlaceFields(p, 20.dp, Sos.colors.bg1) { np -> save(places.map { if (it.id == np.id) np else it }) }
            Text(Fmt.latLon(p.lat, p.lon), style = Sos.type.meta, color = Sos.colors.t3)
        }
    }
    places.firstOrNull { it.id == removing }?.let { p ->
        Popup(
            stringResource(R.string.place_remove_ask, p.name), { removing = null }, question = true,
            pied = {
                Bouton(cancel, half.weight(1f)) { removing = null }
                Bouton(stringResource(R.string.place_remove_do), half.weight(1f), danger = true) { removing = null; save(places.filter { it.id != p.id }) }
            },
        ) { Text(stringResource(R.string.place_remove_body), style = Sos.type.body, color = Sos.colors.t2) }
    }
}

/**
 * The place report (`GET /api/place`): 22 blocks for ONE point -- weather, forecast, wind, sea waves,
 * level, temperature and buoy, air, pollen, drought, fire hotspots and danger, water and country
 * risk, and six kinds of history. The backend has served it since lane "place"; no screen read it.
 *
 * It carries the backend's OWN honesty and this screen does not flatten it: a block that could not be
 * fetched says why, in the server's words and in the asked language; a block that does not apply here
 * ("at sea", "inland") says that instead of showing zero; a reading past its own `max_age_s` is
 * marked stale; and while `complete` is false the app says a block is still being fetched rather than
 * presenting a part as the whole.
 */
@Composable
private fun PlaceBriefing(p: Place, open: Boolean, onToggle: () -> Unit) {
    val ctx = LocalContext.current
    val app = ctx.app
    val version by app.version.collectAsStateWithLifecycle()
    val reports by app.place.collectAsStateWithLifecycle()
    val read = reports[p.id]
    val deviceNow = rememberNow(10_000L)

    // asked for only when the owner opens it: a report that nobody reads still spends the budget the
    // server rate-limits per address, and starts upstream fetches on a dozen third-party APIs
    LaunchedEffect(open, p.id, p.lat, p.lon, p.radiusKm) {
        if (open && !co.soclose.sosforge.ui.kit.ScreensMode.on) app.refreshPlace(p)
    }
    if (version?.has(co.soclose.sosforge.core.net.ApiVersion.PLACE) == false || read?.offered == false) return

    Spacer(Modifier.height(Space.s))
    TextAction(stringResource(if (open) R.string.show_less else R.string.place_report_open), onToggle)
    if (!open) return

    val r = read?.report
    val readAt = read?.at ?: 0L
    when {
        read?.error != null -> Text(
            stringResource(if (read.error == ApiError.Unreachable) R.string.place_report_unreachable else R.string.place_report_failed),
            style = Sos.type.small, color = Sos.colors.amber,
        )
        r == null -> LoadingState()
        else -> {
            val age = readAt.takeIf { it > 0 }?.let { Fmt.age(ctx, (deviceNow - it).coerceAtLeast(0) / 1000) }
            Text(
                stringResource(R.string.place_report_counts, r.okCount, r.blocks.size) + (age?.let { " · $it" } ?: ""),
                style = Sos.type.meta, color = Sos.colors.t3,
            )
            if (!r.complete) {
                Text(stringResource(R.string.place_report_partial), style = Sos.type.meta, color = Sos.colors.amber)
            }
            r.ordered().forEach { (id, b) -> BriefingBlock(id, b, deviceNow) }
        }
    }
}

@Composable
private fun BriefingBlock(id: String, b: PlaceBlock, deviceNow: Long) {
    val ctx = LocalContext.current
    Spacer(Modifier.height(Space.s))
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(Words.placeBlock(ctx, id), style = Sos.type.small, color = Sos.colors.t1, modifier = Modifier.weight(1f))
        val (word, tone) = when {
            b.ok && b.stale -> R.string.place_block_stale to Tone.WATCH
            b.ok -> R.string.place_block_ok to Tone.OK
            b.notApplicable -> R.string.place_block_na to Tone.NEUTRAL
            else -> R.string.place_block_missing to Tone.WATCH
        }
        StatusPill(stringResource(word), tone)
    }
    // the DATASET's own time, never our read of it, with what kind of time it is
    b.asOfMs?.let {
        Text(
            Fmt.age(ctx, (deviceNow - it) / 1000) + " · " + Words.asOfKind(ctx, b.asOfKind),
            style = Sos.type.meta, color = Sos.colors.t3,
        )
    }
    if (!b.ok) {
        // the server's own sentence, already in the language we asked for
        b.error?.message?.takeIf { it.isNotBlank() }?.let { Text(it, style = Sos.type.meta, color = Sos.colors.t2) }
        return
    }
    val lines = b.lines
    if (lines.isEmpty()) {
        Text(stringResource(R.string.place_block_empty), style = Sos.type.meta, color = Sos.colors.t3)
    } else {
        ShowMore(
            lines.joinToString("\n") { d ->
                Words.detailLabel(ctx, d.key) + ": " + (if (d.rows.isEmpty()) d.value else d.rows.joinToString(" | "))
            },
            collapsedLines = 3,
        )
    }
    // the licence is a condition of using the data, so it travels with it
    b.source?.let { s ->
        val attribution = s.attribution?.takeIf { it.isNotBlank() } ?: s.name
        Text(
            listOfNotNull(attribution.takeIf { it.isNotBlank() }, s.licence?.takeIf { it.isNotBlank() }).joinToString(" · "),
            style = Sos.type.meta, color = Sos.colors.t3,
        )
    }
}
