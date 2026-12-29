package co.soclose.sosforge.screens

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import co.soclose.sosforge.R
import co.soclose.sosforge.ui.theme.ThemeMode
import co.soclose.sosforge.feature.map.MAP_PILLS
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.nav.Shell
import org.junit.Assert.assertTrue
import org.junit.Test
import org.robolectric.annotation.Config

/**
 * Two faults seen on the real closed Fold with 0.2.0: the map's logo over the "World list" pill, and the
 * two filter lines of Live touching in Extra large. The map library itself never draws in these tests: what
 * is measured is the height the credits are placed at.
 */
abstract class FoldFindings(variant: String, scale: Float) : ScreensBase(variant, scale, ThemeMode.LUNAIRE) {
    private val dp get() = rule.activity.resources.displayMetrics.density
    private fun texts(t: String) = rule.onAllNodes(hasText(t), useUnmergedTree = true).fetchSemanticsNodes()

    @Test fun g1_the_map_credits_start_under_the_pills() = shoot("g1_map", {
        val pills = rule.onNode(hasTestTag(MAP_PILLS)).fetchSemanticsNode()
        val inside = rule.onAllNodes(androidx.compose.ui.test.hasAnyAncestor(hasTestTag(MAP_PILLS)), useUnmergedTree = true).fetchSemanticsNodes()
        assertTrue("both pills are read", inside.size >= 2)
        val low = inside.maxOf { it.boundsInRoot.bottom }
        val credits = pills.positionInRoot.y + pills.size.height // creditsTopPx, from the top of the map
        assertTrue("credits at $credits, pills down to $low", credits >= low + 4 * dp)
    }) { Shell(start = Routes.MAP, onSetup = {}) }

    @Test fun g2_the_filter_lines_never_touch() = shoot("g2_live", {
        val hours = texts(rule.activity.getString(R.string.window_1440)).first().boundsInRoot
        val kinds = texts(rule.activity.getString(R.string.filter_all_kinds)).first().boundsInRoot
        // each pill adds 8 dp around its text: what is left is the air between the two lines
        val air = (kinds.top - hours.bottom) / dp - 16
        assertTrue("only $air dp between the two lines", air >= 7.5f)
    }) { Shell(start = Routes.LIVE, onSetup = {}) }
}

@Config(qualifiers = "w280dp-h653dp-xxhdpi") class Findings280 : FoldFindings("280x653", 1f)
@Config(qualifiers = "w280dp-h653dp-xxhdpi") class Findings280Xl : FoldFindings("280x653_x13", 1.3f)
@Config(qualifiers = "w320dp-h640dp-xxhdpi") class Findings320 : FoldFindings("320x640", 1f)
@Config(qualifiers = "w320dp-h640dp-xxhdpi") class Findings320Xl : FoldFindings("320x640_x13", 1.3f)
@Config(qualifiers = "w360dp-h840dp-xxhdpi") class Findings360 : FoldFindings("360x840", 1f)
@Config(qualifiers = "w360dp-h840dp-xxhdpi") class Findings360Xl : FoldFindings("360x840_x13", 1.3f)
