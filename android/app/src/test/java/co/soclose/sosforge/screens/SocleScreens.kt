package co.soclose.sosforge.screens

import co.soclose.sosforge.SosApp
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.net.ApiError
import co.soclose.sosforge.feature.detail.EventDetail
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.nav.Shell
import co.soclose.sosforge.ui.theme.ThemeMode
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Test
import androidx.compose.ui.test.hasText
import androidx.core.graphics.Insets
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import co.soclose.sosforge.Fixtures
import co.soclose.sosforge.R
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.geo.Place
import org.robolectric.annotation.Config

// The fleet's reference panel (Fold closed, 360 x 840) and its narrowest card (280 x 653).
@Config(qualifiers = "w360dp-h840dp-xxhdpi")
class Screens360x840 : ScreensBase("360x840", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w360dp-h840dp-xxhdpi")
class Screens360x840Xl : ScreensBase("360x840_x13", 1.3f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w280dp-h653dp-xxhdpi")
class Screens280x653 : ScreensBase("280x653", 1f, ThemeMode.LUNAIRE)

/** An alert app that cannot read must never look like "nothing to report". */
@Config(qualifiers = "w360dp-h840dp-xxhdpi")
class ScreensOutage : ScreensBase("360x840_outage", 1f, ThemeMode.LUNAIRE) {
    private fun world(name: String, read: SosApp.WorldRead?) {
        val f = SosApp::class.java.getDeclaredField(name).apply { isAccessible = true }
        @Suppress("UNCHECKED_CAST")
        (f.get(app) as MutableStateFlow<SosApp.WorldRead?>).value = read
    }

    @Test fun x1_live_never_read() {
        app.seedForScreens(emptyList(), emptyList(), System.currentTimeMillis(), fromCache = false)
        app.pinnedLink = Link.RECONNECTING
        shoot("x1_live_never_read") { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    @Test fun x2_live_offline_empty_cache() {
        app.seedForScreens(emptyList(), emptyList(), System.currentTimeMillis(), fromCache = true)
        app.pinnedLink = Link.OFFLINE
        shoot("x2_live_offline_empty_cache") { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    @Test fun x3_elsewhere_read_failed() {
        world("_severeWorld", SosApp.WorldRead(emptyList(), 0L, null, ApiError.Unreachable))
        shoot("x3_elsewhere_read_failed") { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    @Test fun x4_world_read_failed() {
        app.prefs.setPlaces(emptyList())
        world("_world", SosApp.WorldRead(emptyList(), 0L, null, ApiError.Unreachable))
        shoot("x4_world_read_failed") { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    @Test fun x5_places_offline() {
        app.seedForScreens(emptyList(), emptyList(), System.currentTimeMillis(), fromCache = true)
        app.pinnedLink = Link.OFFLINE
        shoot("x5_places_offline") { Shell(start = Routes.PLACES, onSetup = {}) }
    }

    @Test fun x6_detail_not_loaded() {
        app.seedForScreens(emptyList(), emptyList(), System.currentTimeMillis(), fromCache = false)
        app.pinnedLink = Link.OFFLINE
        shoot("x6_detail_not_loaded") { EventDetail("quake:unknown", onBack = {}, onMap = {}) }
    }

    @Test fun x8_places_quiet_only_when_read() {
        app.prefs.setPlaces(listOf(Place("no", "Point Nemo", -48.88, -123.39, 50, "search")))
        shoot("x8_places_quiet_live") { Shell(start = Routes.PLACES, onSetup = {}) }
    }

    @Test fun x7_sources_never_read() {
        app.seedForScreens(emptyList(), emptyList(), System.currentTimeMillis(), fromCache = false)
        app.pinnedLink = Link.RECONNECTING
        shoot("x7_sources_never_read") { Shell(start = Routes.SOURCES, onSetup = {}) }
    }
}

/** The sheets: the height of their content, their buttons in view, the keyboard's place kept. */
abstract class SheetsBase(variant: String, scale: Float) : ScreensBase(variant, scale, ThemeMode.LUNAIRE) {
    private fun word(id: Int, vararg a: Any) = hasText(rule.activity.getString(id, *a))

    @Test fun d1_add_a_place() = shoot("d1_add_a_place", { tap(word(R.string.places_add)) }) { Shell(start = Routes.PLACES, onSetup = {}) }
    @Test fun d2_edit_a_place() = shoot("d2_edit_a_place", { tap(hasText("Los Angeles")) }) { Shell(start = Routes.PLACES, onSetup = {}) }

    @Test fun d3_remove_asks_first() {
        shoot("d3_remove_asks_first", { tap(hasText("Los Angeles")); tap(word(R.string.place_remove_do)) }) { Shell(start = Routes.PLACES, onSetup = {}) }
        assertEquals("nothing is removed before the answer", 2, app.prefs.places.value.size)
        tap(word(R.string.cancel))
        assertEquals(2, app.prefs.places.value.size)
        tap(hasText("Los Angeles")); tap(word(R.string.place_remove_do)); tap(word(R.string.place_remove_do))
        assertEquals(listOf("Athens"), app.prefs.places.value.map { it.name })
    }

    @Test fun d4_source_detail() = shoot("d4_source_detail", { tap(hasText(Words.source(Fixtures.snapshot.sources.first { !it.connected }))) }) { Shell(start = Routes.SOURCES, onSetup = {}) }

    @Test fun d5_add_a_place_with_the_keyboard() = shoot(
        "d5_add_a_place_keyboard",
        {
            tap(word(R.string.places_add))
            rule.runOnUiThread {
                val px = (300 * rule.activity.resources.displayMetrics.density).toInt()
                val insets = WindowInsetsCompat.Builder().setInsets(WindowInsetsCompat.Type.ime(), Insets.of(0, 0, 0, px)).setVisible(WindowInsetsCompat.Type.ime(), true).build()
                ViewCompat.dispatchApplyWindowInsets(windows().last(), insets)
            }
            settle()
        },
    ) { Shell(start = Routes.PLACES, onSetup = {}) }
}

@Config(qualifiers = "w360dp-h840dp-xxhdpi")
class ScreensSheets360 : SheetsBase("360x840", 1f)

@Config(qualifiers = "w280dp-h653dp-xxhdpi")
class ScreensSheets280Xl : SheetsBase("280x653_x13", 1.3f)

@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class ScreensSheets752 : SheetsBase("752_lunaire", 1f)

// the sheets at the largest text, on both screens of the Fold
@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class ScreensSheets752Xl : SheetsBase("752_lunaire_xl", 1.3f)

@Config(qualifiers = "w360dp-h840dp-xxhdpi")
class ScreensSheets360Xl : SheetsBase("360x840_x13", 1.3f)
