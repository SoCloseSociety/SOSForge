package co.soclose.sosforge.ui.nav

// One menu at a time (the fleet's shared rules, socle/Socle.kt): under 600 dp a bottom bar with the three
// pages a person comes for, plus Menu; from 600 dp a LEFT rail with every page and no Menu. The NavHost
// sits in ONE place of the tree, so folding the phone changes the menu around the page, not the page.

import androidx.compose.runtime.CompositionLocalProvider
import co.soclose.sosforge.socle.Ouvertures
import co.soclose.sosforge.socle.LocalOuverture
import co.soclose.sosforge.ui.kit.Breakpoints
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.Map
import androidx.compose.material.icons.outlined.Menu
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import co.soclose.sosforge.MainActivity
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.feature.common.FeedBanner
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.feature.detail.EventDetail
import co.soclose.sosforge.feature.live.LiveScreen
import co.soclose.sosforge.feature.map.MapScreen
import co.soclose.sosforge.feature.menu.MenuScreen
import co.soclose.sosforge.feature.places.PlacesScreen
import co.soclose.sosforge.feature.settings.SettingsScreen
import co.soclose.sosforge.feature.sources.SourcesScreen
import co.soclose.sosforge.socle.Coque
import co.soclose.sosforge.socle.Ou
import co.soclose.sosforge.socle.Porte
import co.soclose.sosforge.ui.kit.NavPlace
import co.soclose.sosforge.ui.kit.navFor
import co.soclose.sosforge.ui.kit.windowDp
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space

object Routes {
    const val LIVE = "live"
    const val MAP = "map?focus={focus}"
    const val PLACES = "places"
    const val SOURCES = "sources"
    const val SETTINGS = "settings"
    const val MENU = "menu"
    const val EVENT = "event/{id}"

    /** What each menu holds. Pure (SocleTest): every page of the rail is in the bar or behind Menu. */
    val RAIL = listOf(LIVE, MAP, PLACES, SOURCES, SETTINGS)
    val BAR = listOf(LIVE, MAP, PLACES, MENU)
    val IN_MENU = listOf(SOURCES, SETTINGS)

    /** The lit door for a page: Sources and Settings live behind Menu on the bar, on their own on the rail. */
    fun door(route: String, bar: Boolean): String = when {
        bar && route in IN_MENU -> MENU
        !bar && route == MENU -> SETTINGS
        else -> route
    }

    fun map(focus: String? = null) = if (focus == null) "map" else "map?focus=" + Uri.encode(focus)
    fun event(id: String) = "event/" + Uri.encode(id)
}

private data class Tab(val route: String, val label: Int, val icon: ImageVector, val where: Ou = Ou.Partout)

private val TABS = listOf(
    Tab(Routes.LIVE, R.string.tab_live, Icons.Outlined.Bolt),
    Tab(Routes.MAP, R.string.tab_map, Icons.Outlined.Map),
    Tab(Routes.PLACES, R.string.tab_places, Icons.Outlined.Place),
    Tab(Routes.SOURCES, R.string.tab_sources, Icons.Outlined.Sensors, Ou.Rail),
    Tab(Routes.SETTINGS, R.string.tab_settings, Icons.Outlined.Settings, Ou.Rail),
    Tab(Routes.MENU, R.string.tab_menu, Icons.Outlined.Menu, Ou.Barre),
)

/** A door, a row or a link OPENS a page: at its top (socle/Ouverture.kt). Back does not. */
class Nav(private val c: NavHostController, val ouvertures: Ouvertures = Ouvertures()) {
    /** A door of the menu. Menu always opens on itself, never on the page last read behind it. */
    fun tab(route: String) {
        ouvertures.ouvrir(route)
        go(route)
    }

    private fun go(route: String) = c.navigate(if (route == Routes.MAP) "map" else route) {
        popUpTo(Routes.LIVE) { saveState = true }
        launchSingleTop = true
        restoreState = route != Routes.MENU
    }

    /** The door already lit, tapped again: back to that page itself, at its top. */
    fun top(route: String) {
        ouvertures.ouvrir(route)
        up(route)
    }

    /** The arrow of a page behind Menu: Menu as it was left. */
    fun up(route: String) {
        if (!c.popBackStack(route, false)) go(route)
    }

    /** A page behind Menu: Back returns to Menu. */
    fun under(route: String) {
        ouvertures.ouvrir(route)
        c.navigate(route) { launchSingleTop = true }
    }

    fun event(id: String) = c.navigate(Routes.event(id)) { launchSingleTop = true }
    fun map(focus: String) = c.navigate(Routes.map(focus)) {
        popUpTo(Routes.LIVE) { saveState = true }
        launchSingleTop = true
    }

    fun back() = c.popBackStack()
}

@Composable
fun Shell(start: String = Routes.LIVE, onSetup: () -> Unit) {
    val controller = rememberNavController()
    val nav = remember(controller) { Nav(controller) }
    val entry by controller.currentBackStackEntryAsState()
    val route = entry?.destination?.route
    val (w, h) = windowDp()
    val bar = navFor(w, h).place == NavPlace.BOTTOM_BAR
    var last by rememberSaveable { mutableStateOf(start) }
    LaunchedEffect(route) { if (route != null && route != Routes.EVENT) last = route }
    // unfolded, there is no Menu: its page would have no door, so it becomes Settings
    LaunchedEffect(bar, route) { if (!bar && route == Routes.MENU) nav.tab(Routes.SETTINGS) }
    val lit = Routes.door(route?.takeIf { it != Routes.EVENT } ?: last, bar)

    // a tapped notification opens its event
    val open by MainActivity.OPEN_EVENT.collectAsStateWithLifecycle()
    LaunchedEffect(open) {
        open?.let {
            nav.event(it)
            MainActivity.OPEN_EVENT.value = null
        }
    }

    Coque(
        portes = TABS.map { Porte(it.route, stringResource(it.label), it.icon, it.where) },
        active = lit,
        surChoix = { door -> if (door == lit) nav.top(door) else nav.tab(door) },
    ) {
        Column(Modifier.fillMaxSize().background(Sos.colors.bg0).windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))) {
            Outage()
            Box(Modifier.weight(1f).fillMaxWidth()) {
                // Sources and Settings: under Menu on the bar (an arrow back), doors of their own on the rail
                val up: (() -> Unit)? = if (bar) ({ nav.up(Routes.MENU) }) else null
                NavHost(controller, startDestination = start, modifier = Modifier.fillMaxSize()) {
                    composable(Routes.LIVE) { Page(nav.ouvertures.de(Routes.LIVE)) { LiveScreen(onOpen = nav::event, onPlaces = { nav.tab(Routes.PLACES) }, onMap = { nav.map(it) }) } }
                    composable(Routes.MAP, arguments = listOf(navArgument("focus") { type = NavType.StringType; nullable = true; defaultValue = null })) {
                        MapScreen(focusId = it.arguments?.getString("focus"), onOpen = nav::event)
                    }
                    composable(Routes.PLACES) { Page(nav.ouvertures.de(Routes.PLACES)) { PlacesScreen(onOpen = nav::event) } }
                    composable(Routes.MENU) { Page(nav.ouvertures.de(Routes.MENU)) { MenuScreen(onOpen = nav::under, onSetup = onSetup) } }
                    composable(Routes.SOURCES) { Page(nav.ouvertures.de(Routes.SOURCES)) { SourcesScreen(onBack = up) } }
                    composable(Routes.SETTINGS) { Page(nav.ouvertures.de(Routes.SETTINGS)) { SettingsScreen(onSetup = onSetup, onBack = up) } }
                    composable(Routes.EVENT, arguments = listOf(navArgument("id") { type = NavType.StringType })) {
                        val id = it.arguments?.getString("id").orEmpty()
                        Page(0) { EventDetail(id, onBack = { nav.back() }, onMap = { nav.map(id) }) }
                    }
                }
            }
        }
    }
}

/** A page beside the labelled rail: the shell's edge on each side. The map keeps its whole width. */
@Composable
private fun Page(ouverture: Int, content: @Composable () -> Unit) = CompositionLocalProvider(LocalOuverture provides ouverture) {
    Box(Modifier.fillMaxSize().padding(horizontal = wideEdge())) { content() }
}

@Composable
private fun wideEdge() = windowDp().let { (w, h) -> navFor(w, h) }.let { if (it.place == NavPlace.LEFT_RAIL && it.labels) Breakpoints.WIDE_EDGE_DP.dp else 0.dp }

/**
 * The feed is not live: said ONCE, above every page, with its age. An alert app whose link is down must
 * never look calm, whichever page is open. With no socket wanted (no place on a zoned server) there is
 * nothing to announce here: the world list on Live says its own age.
 */
@Composable
private fun Outage() {
    val feed by LocalContext.current.app.feed.collectAsStateWithLifecycle()
    val link = rememberLink()
    if (link != Link.NOT_WANTED) FeedBanner(link, feed, Modifier.padding(horizontal = Space.gutter + wideEdge(), vertical = Space.s))
}
