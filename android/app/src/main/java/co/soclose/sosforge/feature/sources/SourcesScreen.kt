package co.soclose.sosforge.feature.sources

import co.soclose.sosforge.socle.positionListe
import co.soclose.sosforge.ui.kit.TextAction
import co.soclose.sosforge.ui.kit.windowDp
import co.soclose.sosforge.ui.kit.twoColumns
import co.soclose.sosforge.ui.kit.readingColumn
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Fmt
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.net.ApiError
import co.soclose.sosforge.core.net.ApiException
import co.soclose.sosforge.core.net.Iso
import co.soclose.sosforge.core.net.SourceHealth
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.socle.Bouton
import co.soclose.sosforge.socle.CarteSuivi
import co.soclose.sosforge.socle.Etat
import co.soclose.sosforge.socle.Popup
import co.soclose.sosforge.socle.delaiReprise
import co.soclose.sosforge.ui.kit.Banner
import co.soclose.sosforge.ui.kit.Card
import co.soclose.sosforge.ui.kit.KeyValue
import co.soclose.sosforge.ui.kit.Overline
import co.soclose.sosforge.ui.kit.PageHero
import co.soclose.sosforge.ui.kit.Tone
import co.soclose.sosforge.ui.kit.rememberNow
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/**
 * Sources: the REAL state of every one (`/api/sources`), its last error included. The REST read is
 * re-done every 30 s while the screen is visible; between reads the ticks keep it current. A failed
 * read keeps what was known and says how old it is.
 */
@Composable
fun SourcesScreen(onBack: (() -> Unit)? = null) {
    val ctx = LocalContext.current
    val app = ctx.app
    val feed by app.feed.collectAsStateWithLifecycle()
    val link = rememberLink()
    val owner = LocalLifecycleOwner.current
    var rest by remember { mutableStateOf<List<SourceHealth>?>(null) }
    var restAt by remember { mutableLongStateOf(0L) }
    var error by remember { mutableStateOf<ApiError?>(null) }
    val deviceNow = rememberNow(5_000L)
    val now = feed.serverNow(deviceNow)

    LaunchedEffect(Unit) {
        // screenshots render the verbatim tick copy; they never reach the network
        if (co.soclose.sosforge.ui.kit.ScreensMode.on) return@LaunchedEffect
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var failures = 0
            while (true) {
                try {
                    val r = withContext(Dispatchers.IO) { app.api().sources() }
                    rest = r.sources
                    restAt = System.currentTimeMillis()
                    error = null
                    failures = 0
                } catch (e: ApiException) {
                    error = e.error
                    failures++
                }
                delay(if (failures > 0) delaiReprise(failures) else 30_000L)
            }
        }
    }

    // the REST copy carries `mode`; the tick copy is newer between reads: merge by name
    val tick = feed.sources.associateBy { it.name }
    val sources = (rest ?: feed.sources).map { s -> tick[s.name]?.copy(mode = s.mode ?: tick[s.name]?.mode) ?: s }
    // is this list about NOW? A live tick says so, or a read that did not fail
    val current = link == Link.LIVE || (rest != null && error == null)
    var opened by rememberSaveable { mutableStateOf<String?>(null) }
    val up = sources.count { it.up }
    val degraded = sources.filter { it.degraded }
    val stats = feed.stats
    val (w, h) = windowDp()
    val two = twoColumns(w, h)

    LazyColumn(if (two) Modifier.fillMaxSize() else Modifier.fillMaxHeight().readingColumn().fillMaxWidth(), positionListe(), contentPadding = PaddingValues(horizontal = Space.gutter, vertical = Space.s), verticalArrangement = Arrangement.spacedBy(Space.s)) {
        item(key = "hero") {
            PageHero(
                title = stringResource(R.string.sources_title),
                onBack = onBack,
                // an old list has no "right now": the outage line above says how old it is
                sentence = if (sources.isEmpty()) stringResource(R.string.sources_none) else if (current) stringResource(R.string.sources_sentence, up, sources.size) else null,
                meta = {
                    // a half-dead source is never counted as up, and it is said here too
                    if (current && degraded.isNotEmpty()) {
                        Text(
                            stringResource(R.string.sources_degraded_count, degraded.size, degraded.joinToString(", ") { Words.source(it) }),
                            style = Sos.type.meta, color = Sos.colors.amber,
                        )
                    }
                },
            )
        }
        if (error != null) item(key = "err") {
            val age = if (restAt > 0) Fmt.age(ctx, (deviceNow - restAt) / 1000) else null
            Banner(
                if (error == ApiError.Unreachable) {
                    if (age != null) stringResource(R.string.sources_unreachable_age, age) else stringResource(R.string.sources_unreachable)
                } else stringResource(R.string.sources_failed),
                Tone.WATCH,
            )
        }
        // down first, then the half-dead, then the healthy: what needs reading is at the top
        val sorted = sources.sortedWith(compareBy<SourceHealth>({ if (!it.connected) 0 else if (it.degraded) 1 else 2 }, { Words.source(it) }))
        // unfolded: two cards a row, so a card's age is no longer 300 dp from its name
        items(if (two) sorted.chunked(2) else sorted.map { listOf(it) }, key = { r -> r.joinToString { it.name } }) { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.m)) {
                row.forEach { s -> SourceCard(s, now, current, Modifier.weight(1f)) { opened = s.name } }
                if (row.size == 1 && two) Spacer(Modifier.weight(1f))
            }
        }
        // figures of the live tick only: without a live link they describe a past hour
        if (stats != null && link == Link.LIVE) item(key = "stats") { Box(Modifier.readingColumn()) { StatsCard(stats, feed.clients) } }
    }
    sources.firstOrNull { it.name == opened }?.let { s ->
        Popup(Words.source(s), { opened = null }, pied = { Bouton(stringResource(R.string.close), Modifier.weight(1f)) { opened = null } }) { SourceDetail(s, now) }
    }
}

/** What the tick already carries about the whole feed, and which no screen showed until 0.1.4. */
@Composable
private fun StatsCard(s: co.soclose.sosforge.core.net.Stats, clients: Int?) {
    val unknown = stringResource(R.string.value_unknown)
    Card {
        Overline(stringResource(R.string.stats_overline))
        KeyValue(stringResource(R.string.stats_buffered), s.totalBuffered.toString())
        KeyValue(stringResource(R.string.stats_last_hour), s.lastHour.toString())
        KeyValue(stringResource(R.string.stats_quakes_hour), s.earthquakesLastHour.toString())
        KeyValue(stringResource(R.string.stats_max_mag), s.maxMagnitudeLastHour?.let { Fmt.magnitude(it) } ?: unknown)
        KeyValue(stringResource(R.string.stats_tsunami_active), s.tsunamiActive.toString())
        if (clients != null) KeyValue(stringResource(R.string.stats_clients), clients.toString())
    }
}

/** One source, live: its state, its last delivery, what fails. Everything else opens in the sheet. */
@Composable
private fun SourceCard(s: SourceHealth, serverNow: Long, current: Boolean, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    val ctx = LocalContext.current
    CarteSuivi(
        nom = Words.source(s),
        // the technical name only when it adds something to the readable one
        role = s.mode ?: s.name.takeUnless { Words.source(s).replace(" ", "").contains(it.replace("_", ""), ignoreCase = true) },
        // THREE states, not two. CLAUDE.md: a half-dead source "is `degraded` with its name in
        // `failed_feeds`, never plain green". And a state read a while ago is an old reading, never green.
        etat = when {
            !current -> Etat.Inconnu
            !s.connected -> Etat.Alerte
            s.degraded -> Etat.Attention
            else -> Etat.Ok
        },
        etatMot = stringResource(
            when {
                !current -> R.string.place_block_stale
                !s.connected -> R.string.source_down
                s.degraded -> R.string.source_degraded
                else -> R.string.source_up
            },
        ),
        vu = Iso.ms(s.lastOk)?.let { Fmt.age(ctx, (serverNow - it) / 1000) } ?: "--",
        icone = Icons.Outlined.Sensors,
        modifier = modifier,
        surAppui = onOpen,
        tuiles = if (s.failedNames.isEmpty()) null else ({
            Text(stringResource(R.string.source_failed_feeds, s.failedNames.joinToString(", ")), style = Sos.type.small, color = Sos.colors.amber, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }),
    )
}

@Composable
private fun SourceDetail(s: SourceHealth, serverNow: Long) {
    val ctx = LocalContext.current
    val never = stringResource(R.string.source_never)
    val unknown = stringResource(R.string.value_unknown)
    fun age(iso: String?): String = Iso.ms(iso)?.let { Fmt.age(ctx, (serverNow - it) / 1000) } ?: never
    Column {
        // the freshness triple (CLAUDE.md "Source health freshness"): `last_ok` alone is true of a
        // source that has answered every poll for two days and delivered nothing
        KeyValue(stringResource(R.string.source_last_ok), age(s.lastOk))
        KeyValue(stringResource(R.string.source_last_event), age(s.lastEventAt))
        KeyValue(stringResource(R.string.source_newest_event), age(s.newestEventTime))
        KeyValue(stringResource(R.string.source_last_delivery), age(s.lastDeliveryAt))
        KeyValue(stringResource(R.string.source_seen), s.eventsSeen?.toString() ?: unknown)
        KeyValue(stringResource(R.string.source_ingested), s.ingested?.toString() ?: unknown)
        KeyValue(stringResource(R.string.source_errors), s.errors?.toString() ?: unknown)
        // what the server wrote is for a developer: the cause in words, its own text behind "Show more"
        if (!s.lastError.isNullOrBlank()) {
            Text(stringResource(R.string.source_last_error), style = Sos.type.small, color = Sos.colors.t2, modifier = Modifier.padding(top = Space.s))
            Text(stringResource(Words.sourceError(s.lastError)), style = Sos.type.body, color = Sos.colors.t1)
            Technical(s.name + ":error", s.lastError)
        }
        if (s.failedFeeds.isNotEmpty()) {
            Text(stringResource(R.string.source_failed_detail), style = Sos.type.small, color = Sos.colors.t2, modifier = Modifier.padding(top = Space.s))
            Text(s.failedFeeds.joinToString(", ") { it.feed }, style = Sos.type.body, color = Sos.colors.t1)
            if (s.failedFeeds.any { !it.error.isNullOrBlank() }) Technical(s.name + ":feeds", s.failedFeeds.joinToString("\n") { "${it.feed}: ${it.error.orEmpty()}" })
        }
    }
}

/** A server's own words (an exception name, a status line): never on the card, shown on demand only. */
@Composable
private fun Technical(key: String, raw: String) {
    var open by rememberSaveable(key) { mutableStateOf(false) }
    if (open) Text(raw, style = Sos.type.mono, color = Sos.colors.t2)
    TextAction(stringResource(if (open) R.string.show_less else R.string.show_more), { open = !open })
}
