package co.soclose.sosforge.feature.live

import co.soclose.sosforge.ui.kit.Breakpoints
import co.soclose.sosforge.ui.kit.readingColumn
import androidx.compose.foundation.layout.widthIn
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.FilterAltOff
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Fmt
import co.soclose.sosforge.core.Prefs
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.alert.AlertRules
import co.soclose.sosforge.core.feed.isEnded
import co.soclose.sosforge.core.net.Kind
import co.soclose.sosforge.core.update.UpdateRules
import co.soclose.sosforge.core.update.UpdateState
import co.soclose.sosforge.feature.common.DataNote
import co.soclose.sosforge.feature.common.EventRow
import co.soclose.sosforge.feature.common.FeedStatusRules
import co.soclose.sosforge.feature.common.Known
import co.soclose.sosforge.feature.common.LiveFilter
import co.soclose.sosforge.feature.common.NearMe
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.feature.detail.EventDetail
import co.soclose.sosforge.feature.detail.openUrl
import co.soclose.sosforge.socle.Choix
import co.soclose.sosforge.socle.Filtres
import co.soclose.sosforge.socle.FiltresMulti
import co.soclose.sosforge.socle.Segments
import co.soclose.sosforge.socle.delaiReprise
import co.soclose.sosforge.ui.kit.Banner
import co.soclose.sosforge.ui.kit.Card
import co.soclose.sosforge.ui.kit.LinkPill
import co.soclose.sosforge.ui.kit.LoadingState
import co.soclose.sosforge.ui.kit.MetaRow
import co.soclose.sosforge.ui.kit.Overline
import co.soclose.sosforge.ui.kit.PageHero
import co.soclose.sosforge.ui.kit.ScreensMode
import co.soclose.sosforge.ui.kit.StateBlock
import co.soclose.sosforge.ui.kit.StatusPill
import co.soclose.sosforge.ui.kit.TextAction
import co.soclose.sosforge.ui.kit.Tone
import co.soclose.sosforge.ui.kit.rememberNow
import co.soclose.sosforge.ui.kit.twoColumns
import co.soclose.sosforge.ui.kit.windowDp
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Live. Near me by default (the person's position and places), the world's latest otherwise or on
 * demand, newest EVENT first (lesson 5), every age on the server clock, the LIVE pill from the tick
 * watchdog only. In the near view a card keeps counting the severe events ELSEWHERE, so a far
 * tsunami never vanishes. Beside the rail, when each pane keeps 300 dp (Fold inner 752), the open event sits beside the list.
 */
@Composable
fun LiveScreen(onOpen: (String) -> Unit, onPlaces: () -> Unit, onMap: (String) -> Unit) {
    val ctx = LocalContext.current
    val app = ctx.app
    val feed by app.feed.collectAsStateWithLifecycle()
    val places by app.prefs.places.collectAsStateWithLifecycle()
    val here by app.prefs.here.collectAsStateWithLifecycle()
    val prefs by app.prefs.alerts.collectAsStateWithLifecycle()
    val version by app.version.collectAsStateWithLifecycle()
    val world by app.world.collectAsStateWithLifecycle()
    val severeWorld by app.severeWorld.collectAsStateWithLifecycle()
    val update by app.update.collectAsStateWithLifecycle()
    val link = rememberLink()
    val deviceNow = rememberNow(1_000L)
    val now = feed.serverNow(deviceNow)
    var window by rememberSaveable { mutableIntStateOf(LiveFilter.DEFAULT_WINDOW) }
    var kinds by rememberSaveable { mutableStateOf(Kind.entries.map { it.key }.toSet()) }
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    val (w, h) = windowDp()
    val two = twoColumns(w, h)
    val rail = w >= Breakpoints.RAIL_DP

    val points = remember(places, here) { NearMe.points(places, here) }
    var nearChoice by rememberSaveable { mutableStateOf<Boolean?>(null) }
    // near by default whenever there is something to be near to; the owner's own choice wins after
    val nearView = points.isNotEmpty() && (nearChoice ?: NearMe.defaultNear(points))
    // a zoned server's socket only carries the zones: the world, and the severe events elsewhere, are REST reads
    val zonedServer = version?.wsScope == true
    val worldFromRest = zonedServer && !nearView
    val severeFromRest = zonedServer && nearView
    val owner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    LaunchedEffect(worldFromRest, severeFromRest) {
        if (ScreensMode.on || (!worldFromRest && !severeFromRest)) return@LaunchedEffect
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var failures = 0
            while (true) {
                app.refreshWorld(severeOnly = severeFromRest)
                val failed = (if (severeFromRest) app.severeWorld else app.world).value?.error != null
                failures = if (failed) failures + 1 else 0
                delay(if (failed) delaiReprise(failures) else 60_000L)
            }
        }
    }
    val source = when {
        worldFromRest -> world?.events.orEmpty()
        nearView -> remember(feed.events, points) { NearMe.near(feed.events, points) }
        else -> feed.events
    }
    val elsewhereSource = if (severeFromRest) severeWorld?.events else feed.events
    val elsewhere = remember(elsewhereSource, points, now / 30_000L) { elsewhereSource?.let { NearMe.elsewhereSevere(it, points, now) } }

    // derivations on stable inputs only (lesson 1)
    val visible = remember(source, window, kinds, now / 30_000L) { LiveFilter.apply(source, window, kinds, now) }
    val near = remember(feed.events, places, prefs, now / 30_000L) {
        feed.events.filter { !it.isEnded(now) && AlertRules.isNews(it, now) && AlertRules.match(it, places, prefs) != null }
    }
    // may this page say "nothing"? Only once the thing it speaks of has really been read
    val known = if (worldFromRest) FeedStatusRules.known(world?.at, world?.error != null, deviceNow) else FeedStatusRules.known(link, feed)
    val elsewhereKnown = if (severeFromRest) FeedStatusRules.known(severeWorld?.at, severeWorld?.error != null, deviceNow) else FeedStatusRules.known(link, feed)
    // a first read that cannot succeed (no link) is not "checking" forever
    val elsewhereUnread = elsewhereKnown == Known.NO || (elsewhereKnown == Known.LOADING && FeedStatusRules.known(link, feed) == Known.NO)
    // one scroll position, whether the list stands alone or beside the detail
    val scroll = rememberLazyListState()
    var dismissed by remember { mutableIntStateOf(app.prefs.getLong(Prefs.K_UPDATE_DISMISSED).toInt()) }

    val list: @Composable (Modifier) -> Unit = { mod ->
        LazyColumn(mod, state = scroll, contentPadding = PaddingValues(horizontal = Space.gutter, vertical = Space.s), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            item(key = "hero") {
                PageHero(
                    // the title IS the answer; in the world view the list is the answer
                    title = when {
                        nearView && places.isNotEmpty() && near.isNotEmpty() ->
                            // "now" only while the feed is live: a saved copy says it is one
                            pluralStringResource(if (known == Known.YES) R.plurals.live_near_count else R.plurals.live_near_count_saved, near.size, near.size)
                        known == Known.NO -> stringResource(R.string.live_title_unread)
                        known == Known.LOADING -> stringResource(R.string.live_title_checking)
                        nearView && places.isNotEmpty() -> stringResource(R.string.live_near_quiet).trimEnd('.')
                        else -> stringResource(R.string.live_title)
                    },
                    // the world from the REST list (zoned server) is a "World list"; on a legacy server it is the live socket's own
                    // full feed, a "World feed"
                    overline = stringResource(
                        when {
                            nearView -> R.string.live_overline_near
                            worldFromRest -> R.string.live_overline_world
                            else -> R.string.live_overline
                        },
                    ),
                    // the world list on a zoned server is a REST read: it never wears the LIVE pill, it says its age
                    // a lost link is said once, above the page: the pill here only ever adds "live" or "connecting"
                    trailing = when {
                        worldFromRest -> ({ StatusPill(stringResource(R.string.live_world_pill), Tone.NEUTRAL) })
                        FeedStatusRules.note(link, feed) == DataNote.NONE || FeedStatusRules.note(link, feed) == DataNote.WAITING -> ({ LinkPill(link) })
                        else -> null
                    },
                    meta = {
                        // no source state read, or an old one: no figure, never "0 of 0"
                        if (known == Known.YES && FeedStatusRules.known(link, feed) == Known.YES && feed.sources.isNotEmpty()) {
                            Text(stringResource(R.string.live_meta, visible.size, feed.sources.count { it.connected }, feed.sources.size), style = Sos.type.meta, color = Sos.colors.t3)
                        }
                    },
                )
            }
            val u = update
            if (u is UpdateState.Available && UpdateRules.showCard(u, dismissed)) item(key = "update") {
                Banner(
                    stringResource(R.string.update_body, u.release.version),
                    Tone.INFO,
                    Modifier.padding(bottom = Space.s),
                    title = stringResource(R.string.update_title),
                    action = {
                        MetaRow {
                            TextAction(stringResource(R.string.update_download), { openUrl(ctx, u.downloadUrl) })
                            TextAction(stringResource(R.string.update_later), {
                                app.prefs.putLong(Prefs.K_UPDATE_DISMISSED, u.release.versionCode.toLong())
                                dismissed = u.release.versionCode
                            }, color = Sos.colors.t2)
                        }
                    },
                )
            }
            if (worldFromRest) item(key = "banner") {
                run {
                    val at = world?.at?.takeIf { it > 0 }
                    val age = at?.let { Fmt.age(ctx, (deviceNow - it).coerceAtLeast(0) / 1000) }
                    Banner(
                        when {
                            world?.error != null && age != null -> stringResource(R.string.live_world_unreachable_age, age)
                            world?.error != null -> stringResource(R.string.live_world_unreachable)
                            age != null && points.isEmpty() -> stringResource(R.string.live_world_no_places, age)
                            age != null -> stringResource(R.string.live_world_read, age)
                            else -> stringResource(R.string.live_world_reading)
                        },
                        if (world?.error != null) Tone.WATCH else Tone.INFO,
                        Modifier.padding(bottom = Space.s),
                        action = if (world?.error == null) null else ({ TextAction(stringResource(R.string.locate_retry), { scope.launch { app.refreshWorld() } }) }),
                    )
                }
            }
            item(key = "view") {
                Column(Modifier.padding(top = Space.xs)) {
                    if (points.isNotEmpty()) {
                        Segments(
                            listOf(Choix("near", stringResource(R.string.live_view_near)), Choix("world", stringResource(R.string.live_view_world))),
                            if (nearView) "near" else "world", { nearChoice = it == "near" },
                            // unfolded: two short words, not a switch stretched across the fold
                            modifier = if (rail) Modifier.widthIn(max = 220.dp) else Modifier,
                        )
                    } else {
                        Text(stringResource(R.string.live_world_because), style = Sos.type.small, color = Sos.colors.t3)
                        TextAction(stringResource(R.string.places_add), onPlaces)
                    }
                }
            }
            if (nearView) item(key = "elsewhere") {
                Card(onClick = { nearChoice = false }, modifier = Modifier.padding(vertical = Space.xs)) {
                    Overline(stringResource(R.string.live_elsewhere_overline))
                    Spacer(Modifier.height(Space.xs))
                    Text(
                        when {
                            !elsewhere.isNullOrEmpty() -> pluralStringResource(R.plurals.live_elsewhere_count, elsewhere.size, elsewhere.size)
                            elsewhereUnread -> stringResource(R.string.live_elsewhere_unread)
                            elsewhereKnown == Known.LOADING || elsewhere == null -> stringResource(R.string.live_elsewhere_reading)
                            else -> stringResource(R.string.live_elsewhere_none)
                        },
                        style = Sos.type.bodyStrong,
                        color = when {
                            !elsewhere.isNullOrEmpty() -> Sos.colors.t1
                            elsewhereUnread -> Sos.colors.amber
                            else -> Sos.colors.t2
                        },
                    )
                    if (!elsewhere.isNullOrEmpty()) {
                        // the most severe one, by name: a far tsunami is SAID, not just counted
                        val top = elsewhere.maxWith(compareBy({ AlertRules.rankOf(it) }, { it.timeMs ?: 0L }))
                        Text(
                            stringResource(Words.severity(top.severityOf)) + " · " + stringResource(Words.kind(top.kindOf)) + " · " + top.displayPlace,
                            style = Sos.type.small, color = Sos.colors.t2, maxLines = 2,
                        )
                    }
                }
            }
            // a position but no place yet: the list is near you, the ALERTS still need a place
            if (nearView && places.isEmpty()) item(key = "near") {
                Card(onClick = onPlaces, modifier = Modifier.padding(vertical = Space.xs)) {
                    Text(stringResource(R.string.live_near_none_places), style = Sos.type.bodyStrong, color = Sos.colors.t1)
                }
            }
            item(key = "filters") {
                Column(Modifier.padding(top = Space.s)) {
                    Filtres(
                        LiveFilter.WINDOWS.map { Choix(it.toString(), stringResource(windowLabel(it))) }, window.toString(),
                        { window = it.toInt() }, marge = Space.gutter,
                    )
                    val all = kinds.size == Kind.entries.size
                    FiltresMulti(
                        listOf(Choix(ALL_KINDS, stringResource(R.string.filter_all_kinds))) + Kind.entries.map { Choix(it.key, stringResource(Words.kinds(it))) },
                        if (all) setOf(ALL_KINDS) else kinds,
                        { k ->
                            val every = Kind.entries.map { it.key }.toSet()
                            kinds = when {
                                k == ALL_KINDS -> every
                                all -> setOf(k)
                                k in kinds -> (kinds - k).ifEmpty { every }
                                else -> kinds + k
                            }
                        },
                        marge = Space.gutter,
                    )
                }
            }
            when {
                !worldFromRest && FeedStatusRules.note(link, feed) == DataNote.WAITING -> item(key = "wait") { LoadingState() }
                worldFromRest && world == null -> item(key = "wait") { LoadingState() }
                !worldFromRest && visible.isEmpty() && feed.snapshotRemaining > 0 -> item(key = "wait") { LoadingState() }
                source.isEmpty() && known == Known.NO -> item(key = "unread") {
                    StateBlock(stringResource(R.string.live_unread_title), body = stringResource(R.string.live_unread_body), icon = Icons.Outlined.CloudOff, tone = Tone.WATCH)
                }
                source.isEmpty() && known == Known.LOADING -> item(key = "wait") { LoadingState() }
                visible.isEmpty() -> item(key = "empty") {
                    StateBlock(
                        stringResource(
                            when {
                                nearView && source.isEmpty() -> R.string.live_empty_near
                                source.isEmpty() -> R.string.live_empty_title
                                else -> R.string.live_empty_filtered
                            },
                        ),
                        body = stringResource(
                            when {
                                nearView && source.isEmpty() -> R.string.live_empty_near_body
                                source.isEmpty() -> R.string.live_empty_body
                                window > 0 -> R.string.live_empty_window
                                else -> R.string.live_empty_kinds
                            },
                        ),
                        icon = Icons.Outlined.FilterAltOff,
                    )
                }
                else -> items(visible, key = { it.id }) { e ->
                    EventRow(e, now, places, selected = two && selected == e.id, onClick = {
                        if (two) selected = e.id else onOpen(e.id)
                    })
                }
            }
        }
    }

    val folded = selected
    if (!two && folded != null) {
        // the event open beside the list when the phone was folded stays open, alone
        BackHandler { selected = null }
        EventDetail(folded, onBack = { selected = null }, onMap = { onMap(folded) })
    } else if (!two) {
        list(Modifier.fillMaxHeight().readingColumn().fillMaxWidth())
    } else {
        // never an empty pane: the list stands alone until an alert is picked, then list + detail
        val id = selected?.takeIf { feed.byId(it) != null || world?.events?.any { e -> e.id == it } == true }
        // Back empties the right pane before it leaves the page
        BackHandler(enabled = id != null) { selected = null }
        if (id == null) {
            list(Modifier.fillMaxHeight().readingColumn().fillMaxWidth())
        } else {
            Row(Modifier.fillMaxSize()) {
                list(Modifier.weight(1f).fillMaxHeight())
                Box(Modifier.padding(vertical = Space.l).width(1.dp).fillMaxHeight().background(Sos.colors.line))
                Box(Modifier.weight(1f).fillMaxHeight()) {
                    EventDetail(id, onBack = { selected = null }, onMap = { onMap(id) }, pane = true)
                }
            }
        }
    }
}

private const val ALL_KINDS = "all"

fun windowLabel(m: Int): Int = when (m) {
    15 -> R.string.window_15
    60 -> R.string.window_60
    360 -> R.string.window_360
    1440 -> R.string.window_1440
    else -> R.string.window_all
}
