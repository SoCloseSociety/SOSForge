package co.soclose.sosforge.screens

import androidx.compose.ui.test.hasClickAction
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.WindowInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import co.soclose.sosforge.R
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.nav.Shell
import co.soclose.sosforge.ui.theme.ThemeMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.robolectric.annotation.Config
import kotlin.math.roundToInt

/**
 * Folding changes the size of a LIVING screen (manifest configChanges): same page, same words typed,
 * same sheet open, one menu at a time. Then the order of Android's Back.
 */
@Config(qualifiers = "en-w840dp-h840dp-xhdpi")
class ScreensFold : ScreensBase("fold", 1f, ThemeMode.LUNAIRE) {
    private var size by mutableStateOf(CLOSED)
    override val foldCheck = false

    private fun phone(start: String, name: String) = shoot(name) {
        val d = LocalDensity.current
        val cfg = android.content.res.Configuration(LocalConfiguration.current).apply {
            screenWidthDp = size.width.value.toInt()
            screenHeightDp = size.height.value.toInt()
        }
        val win = object : WindowInfo {
            override val isWindowFocused = true
            override val containerSize = with(d) { IntSize(size.width.toPx().roundToInt(), size.height.toPx().roundToInt()) }
        }
        CompositionLocalProvider(LocalConfiguration provides cfg, LocalWindowInfo provides win) {
            Box(Modifier, contentAlignment = Alignment.TopStart) { Box(Modifier.requiredSize(size)) { Shell(start = start, onSetup = {}) } }
        }
    }

    private fun fold(to: DpSize) {
        size = to
        settle()
    }

    private val tab = SemanticsMatcher.expectValue(SemanticsProperties.Role, Role.Tab)
    private fun tabs() = rule.onAllNodes(tab).fetchSemanticsNodes().size
    private fun lit(id: Int) = rule.onNode(tab and hasContentDescription(rule.activity.getString(id))).assertIsSelected()
    private fun shown(t: String) = rule.onAllNodes(hasText(t, substring = true)).fetchSemanticsNodes().isNotEmpty()
    private fun door(id: Int) = tap(tab and hasContentDescription(rule.activity.getString(id)))
    private fun back() {
        // like Android: the window on top gets Back, and a sheet is its own window
        val sheet = org.robolectric.shadows.ShadowDialog.getLatestDialog()?.takeIf { it.isShowing }
        rule.runOnUiThread { @Suppress("DEPRECATION") if (sheet != null) sheet.onBackPressed() else rule.activity.onBackPressedDispatcher.onBackPressed() }
        settle()
    }

    @Test fun one_menu_at_a_time() {
        phone(Routes.LIVE, "one_menu")
        assertEquals(4, tabs())
        fold(OPEN)
        assertEquals(5, tabs())
        fold(CLOSED)
        assertEquals(4, tabs())
    }

    @Test fun a_page_behind_menu_keeps_its_place() {
        phone(Routes.LIVE, "behind_menu")
        door(R.string.tab_menu)
        tap(hasText("Sources"))
        lit(R.string.tab_menu)
        fold(OPEN)
        lit(R.string.tab_sources)
        fold(CLOSED)
        lit(R.string.tab_menu)
        assertTrue(shown("sources up right now"))
    }

    @Test fun menu_unfolds_into_settings() {
        phone(Routes.LIVE, "menu_unfolds")
        door(R.string.tab_menu)
        fold(OPEN)
        lit(R.string.tab_settings)
    }

    @Test fun a_place_being_typed_survives() {
        phone(Routes.PLACES, "typing")
        tap(hasText("Add a place"))
        rule.onAllNodes(hasSetTextAction())[0].fetchSemanticsNode().config[SemanticsActions.SetText].action!!(AnnotatedString("Lisbon"))
        settle(2)
        fold(OPEN)
        assertTrue(shown("Lisbon"))
        fold(CLOSED)
        assertTrue(shown("Lisbon"))
    }

    @Test fun back_closes_the_sheet_then_the_page_then_goes_home_then_leaves() {
        phone(Routes.LIVE, "back_order")
        door(R.string.tab_menu)
        tap(hasText("Sources"))
        back()
        assertTrue("back to Menu", shown("Run setup again"))
        back()
        lit(R.string.tab_live)
        door(R.string.tab_places)
        tap(hasText("Los Angeles"))
        assertTrue(shown("Alert me within"))
        back()
        assertFalse(shown("Alert me within"))
        lit(R.string.tab_places)
        back()
        lit(R.string.tab_live)
        assertFalse(rule.activity.isFinishing)
        back()
        assertTrue(rule.activity.isFinishing)
    }

    @Test fun an_open_alert_survives_the_fold_and_keeps_the_menu() {
        phone(Routes.LIVE, "alert_fold")
        tap(hasText("Alpine", substring = true) and hasClickAction())
        assertTrue("the alert's own page on the cover screen", shown("Show on map"))
        assertEquals("the bar stays under it", 4, tabs())
        fold(OPEN)
        assertTrue("still open, unfolded", shown("Show on map"))
        assertEquals("the rail stays beside it", 5, tabs())
        lit(R.string.tab_live)
        fold(CLOSED)
        assertTrue("still open, folded again", shown("Show on map"))
        back()
        assertFalse(shown("Show on map"))
        lit(R.string.tab_live)
        assertFalse(rule.activity.isFinishing)
    }

    @Test fun unfolded_back_empties_the_right_pane_before_it_leaves() {
        phone(Routes.LIVE, "pane_back")
        fold(OPEN)
        assertFalse("no empty pane, no alert open yet", shown("Show on map"))
        tap(hasText("Alpine", substring = true) and hasClickAction())
        assertTrue("list + detail", shown("Show on map") && shown("World"))
        // folded with the pane open: the alert stays open, alone; unfolded again: beside its list
        fold(CLOSED)
        assertTrue(shown("Show on map"))
        fold(OPEN)
        assertTrue(shown("Show on map") && shown("World"))
        back()
        assertFalse("Back closed the pane", shown("Show on map"))
        lit(R.string.tab_live)
        assertFalse("and did not leave", rule.activity.isFinishing)
        back()
        assertTrue(rule.activity.isFinishing)
    }

    @Test fun a_sheet_open_survives_the_fold_with_its_words() {
        phone(Routes.SOURCES, "sheet_fold")
        fold(OPEN)
        tap(hasText("USGS aftershock") and hasClickAction())
        assertTrue(shown("Last error"))
        assertFalse("the server's own words stay behind Show more", shown("HTTPStatusError"))
        fold(CLOSED)
        assertTrue(shown("Last error"))
        back()
        assertFalse(shown("Last error"))
    }

    private companion object {
        val CLOSED = DpSize(360.dp, 840.dp)
        val OPEN = DpSize(752.dp, 835.dp)
    }
}
