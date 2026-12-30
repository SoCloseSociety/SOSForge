package co.soclose.sosforge.ui.kit

// Kit: GStatsForge android 0.2.4 (GStats commit cdb56f0), ui/kit/Panes.kt (the fleet's Fold navigation
// rule). Changed for SOSForge: ONE width frontier (599/600, see below), measured on the
// WINDOW like a CSS media query. Dropped: the 960 dp "roomy" switch and
// the adaptive list-detail scaffold (two columns are a plain Row here).

import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.ui.Alignment
import androidx.compose.ui.unit.dp
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalConfiguration

/**
 *   width <  600                 bottom bar           (Fold cover 360, phones)
 *   width >= 600                 LEFT rail, labels    (Fold inner 752 and 835, tablets)
 *   width >= 600, height < 480   LEFT rail, icons only (a phone in landscape)
 *   width >= 600 AND 300 dp left for each pane beside the rail: two columns (list + detail, or two
 *                                stacks of cards). Fold inner 752: 616 dp beside the rail, two panes of 308.
 *   otherwise                    ONE reading column, 560 dp at most
 * ONE width frontier, on the WINDOW: 600 (the fleet's rule of 2026-12-29: 600 and 1000 only, nothing
 * within 40 dp of 752). The old 780 sat 28 dp above the Fold's inner screen and left it in one column.
 */
object Breakpoints {
    const val RAIL_DP = 600
    const val SHORT_DP = 480

    /** What a pane must keep to stand beside another one. */
    const val MIN_PANE_DP = 300

    /** The rail's own width, with labels and with icons only (socle/Socle.kt, Coque). */
    const val RAIL_WIDTH_DP = 120
    const val RAIL_ICONS_WIDTH_DP = 68

    /** Beside the labelled rail the shell adds this on each side of a page (not the map): its 16 dp gutter becomes 24. */
    const val WIDE_EDGE_DP = 8

    /** The longest line a page lets run when it stands in one column (about 70 characters). */
    const val READING_DP = 560

    /** A list standing alone where two columns would fit: the whole page of the open Fold (616 dp), like Places. */
    const val LIST_DP = 640

    /** A button at most this wide from 600 dp, inside ONE half of the window. */
    const val BUTTON_MAX_DP = 320

    /** Nothing to press within 20 dp of the middle of an unfolded window: the gutter kept there. */
    const val FOLD_GUTTER_DP = 40

    /** Every width at which ANY layout switches. RulesTest refuses any other. */
    val WIDTHS: List<Int> = listOf(RAIL_DP)
}

enum class NavPlace { BOTTOM_BAR, LEFT_RAIL }

data class NavSpec(val place: NavPlace, val labels: Boolean)

/** The navigation of a window. Pure, unit-tested on the real fleet widths. */
fun navFor(widthDp: Int, heightDp: Int): NavSpec = when {
    widthDp < Breakpoints.RAIL_DP -> NavSpec(NavPlace.BOTTOM_BAR, labels = true)
    heightDp < Breakpoints.SHORT_DP -> NavSpec(NavPlace.LEFT_RAIL, labels = false)
    else -> NavSpec(NavPlace.LEFT_RAIL, labels = true)
}

/** The width the page really gets: the window minus the left rail when there is one. Pure. */
fun contentWidthDp(widthDp: Int, heightDp: Int): Int = widthDp - navFor(widthDp, heightDp).let {
    if (it.place == NavPlace.BOTTOM_BAR) 0 else if (it.labels) Breakpoints.RAIL_WIDTH_DP + 2 * Breakpoints.WIDE_EDGE_DP else Breakpoints.RAIL_ICONS_WIDTH_DP
}

/** Two content columns? From 600 dp of window, when each pane keeps 300 dp beside the rail. Pure. */
fun twoColumns(widthDp: Int, heightDp: Int): Boolean =
    widthDp >= Breakpoints.RAIL_DP && contentWidthDp(widthDp, heightDp) >= 2 * Breakpoints.MIN_PANE_DP

/**
 * A page in one column never runs a line across the whole unfolded screen. The page of a NavHost is
 * handed its full width as a MINIMUM: that floor is dropped first, or the cap would do nothing.
 */
fun Modifier.readingColumn(max: Int = Breakpoints.READING_DP): Modifier = wrapContentWidth(Alignment.Start).widthIn(max = max.dp)

/** The window the APP measures, in dp (what Settings > Diagnostics prints). */
@Composable
fun windowDp(): Pair<Int, Int> {
    val cfg = LocalConfiguration.current
    return cfg.screenWidthDp to cfg.screenHeightDp
}
