package co.soclose.sosforge.screens

import androidx.compose.runtime.Composable
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isRoot
import androidx.core.graphics.Insets
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import co.soclose.sosforge.Fixtures
import co.soclose.sosforge.R
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.feature.funnel.FunnelScreen
import co.soclose.sosforge.feature.funnel.Step
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.nav.Shell
import co.soclose.sosforge.ui.theme.ThemeMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.robolectric.annotation.Config
import kotlin.math.abs

/**
 * SOCLE.md section 14 (owner 2026-12-30), on the real layout: every way into a page opens it at its top,
 * Back gives the place back, and the field touched stands whole, near the middle of what the keyboard leaves.
 */
abstract class HautClavier(variant: String, scale: Float) : ScreensBase(variant, scale, ThemeMode.LUNAIRE) {
    override val foldCheck = false
    private val wide get() = rule.activity.resources.configuration.screenWidthDp >= 600
    private fun px(dp: Int) = dp * rule.activity.resources.displayMetrics.density
    private fun word(id: Int) = hasText(rule.activity.getString(id))
    private fun door(id: Int) = tap(SemanticsMatcher.expectValue(SemanticsProperties.Role, Role.Tab) and hasContentDescription(rule.activity.getString(id)))
    private fun back() {
        rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
        settle()
    }

    /** The tallest thing that scrolls in the window on top (a page, or the body of a sheet). */
    private fun scroller(): SemanticsNode? {
        fun all(n: SemanticsNode): List<SemanticsNode> = listOf(n) + n.children.flatMap { all(it) }
        return all(rule.onAllNodes(isRoot(), useUnmergedTree = true).fetchSemanticsNodes().last())
            // the rail scrolls too on a short window: it stands left of the page
            .filter { it.config.getOrNull(SemanticsProperties.VerticalScrollAxisRange) != null && it.size.width > px(200) }.maxByOrNull { it.size.height }
    }
    private fun at() = scroller()?.config?.get(SemanticsProperties.VerticalScrollAxisRange)?.value?.invoke() ?: 0f
    private fun max() = scroller()?.config?.get(SemanticsProperties.VerticalScrollAxisRange)?.maxValue?.invoke() ?: 0f
    private fun by(y: Float) {
        scroller()?.config?.getOrNull(SemanticsActions.ScrollBy)?.action?.let { a -> rule.runOnUiThread { a(0f, y) } }
        settle()
    }

    private val seen = mutableListOf<String>()

    /** Leaves the page scrolled, opens it again by [again], and it stands at its top. */
    private fun top(name: String, again: () -> Unit) {
        by(px(500))
        if (at() <= 0f) return
        seen += name
        again()
        assertEquals("$name opened again", 0f, at(), 0.5f)
    }

    @Test fun ouvre_every_door_at_the_top() {
        shoot("ouvre_doors") { Shell(start = Routes.LIVE, onSetup = {}) }
        val doors = if (wide) listOf(R.string.tab_live, R.string.tab_places, R.string.tab_sources, R.string.tab_settings) else listOf(R.string.tab_live, R.string.tab_places, R.string.tab_menu)
        for (d in doors) {
            val name = rule.activity.getString(d)
            door(d)
            top("$name, from another page") { door(if (d == R.string.tab_live) R.string.tab_places else R.string.tab_live); door(d) }
            top("$name, already open") { door(d) }
        }
        if (!wide) for (row in listOf(R.string.tab_sources, R.string.tab_settings)) {
            door(R.string.tab_menu)
            tap(word(row))
            top("row ${rule.activity.getString(row)}") { back(); tap(word(row)) }
        }
        println("OUVRE $seen")
        assertTrue("pages really scrolled: $seen", seen.size >= 5)
    }

    @Test fun ouvre_an_alert_at_the_top_and_back_gives_the_list_back() {
        shoot("ouvre_alert") { Shell(start = Routes.LIVE, onSetup = {}) }
        by(px(400))
        val list = at()
        assertTrue(list > 0f)
        val rows = hasClickAction() and hasText("km", substring = true)
        tap(rows, 0)
        if (!wide) {
            assertEquals("the alert", 0f, at(), 0.5f)
            by(px(300))
            back()
            assertEquals("the list, on Back", list, at(), 1f)
        }
    }

    @Test fun ouvre_another_notification_at_the_top() {
        val two = Fixtures.snapshot.events.filter { it.hasPosition }.take(2).map { it.id }
        eventPage("ouvre_notification", two[0])
        by(px(300))
        rule.runOnUiThread { co.soclose.sosforge.MainActivity.OPEN_EVENT.value = two[1] }
        settle()
        assertEquals(0f, at(), 0.5f)
    }

    @Test fun ouvre_each_step_of_the_setup_at_the_top() {
        shoot("ouvre_setup") { FunnelScreen(onDone = {}, start = Step.PLACES) }
        by(px(2000))
        tap(word(R.string.funnel_continue))
        assertEquals("the next step", 0f, at(), 0.5f)
    }

    private fun insets(ime: Int) {
        rule.runOnUiThread {
            val b = WindowInsetsCompat.Builder()
                .setInsets(WindowInsetsCompat.Type.statusBars(), Insets.of(0, px(24).toInt(), 0, 0))
                .setInsets(WindowInsetsCompat.Type.navigationBars(), Insets.of(0, 0, 0, px(24).toInt()))
                .setInsets(WindowInsetsCompat.Type.ime(), Insets.of(0, 0, 0, px(ime).toInt())).setVisible(WindowInsetsCompat.Type.ime(), ime > 0)
            // edge to edge, like MainActivity: the page itself makes room for the keyboard
            WindowCompat.setDecorFitsSystemWindows(rule.activity.window, false)
            // whatever asks for the insets again (a layout, the focus) gets these, not Robolectric's empty ones
            windows().forEach {
                ViewCompat.setOnApplyWindowInsetsListener(it) { v, _ -> ViewCompat.onApplyWindowInsets(v, b.build()) }
                ViewCompat.requestApplyInsets(it)
                ViewCompat.dispatchApplyWindowInsets(it, b.build())
            }
        }
        settle()
        rule.onAllNodes(isRoot()).fetchSemanticsNodes() // no frame here: the shorter page is only laid out when asked for
        settle()
    }

    /** Every field of the window on top, touched where it can be seen: high, in the middle, low. */
    private fun fields(form: String, atLeast: Int) {
        insets(0)
        val n = rule.onAllNodes(hasSetTextAction()).fetchSemanticsNodes().size
        assertTrue("$form: $n fields", n >= atLeast)
        for (i in 0 until n) for (part in listOf(0f, 0.5f, 1f)) {
            fun field() = rule.onAllNodes(hasSetTextAction())[i].fetchSemanticsNode()
            fun box() = scroller()!!.let { Offset(it.positionInRoot.y, it.positionInRoot.y + it.size.height) }
            fun top() = field().positionInRoot.y
            val h = field().size.height
            box().let { b -> by(top() - (b.x + (b.y - b.x - h) * part)) }
            val from = at()
            val said = "$form, field $i, touched at ${(part * 100).toInt()} %"
            rule.runOnUiThread { field().config[SemanticsActions.RequestFocus].action!!() }
            settle()
            assertEquals("$said: no move before the keyboard", from, at(), px(3))
            insets(KEYBOARD)
            val floor = windows().last().height - px(KEYBOARD)
            val b = box().let { Offset(it.x, minOf(it.y, floor)) }
            val low = top() + h / 2f - (b.x + b.y) / 2
            val off = abs(low)
            val where = "$said: ${top() - b.x} above, ${b.y - top() - h} under, $off off the middle, scroll ${at()} of ${max()}"
            println("CLAVIER $where")
            assertTrue(where, top() >= b.x - 1 && top() + h <= b.y + 1)
            assertTrue(where, off <= (b.y - b.x) * 0.25f || (low < 0 && at() <= 1f) || (low > 0 && at() >= max() - 1f))
            insets(0)
            assertEquals("$said: keyboard closed, back where it was", from, at(), px(3))
            rule.runOnUiThread { rule.activity.currentFocus?.clearFocus() }
        }
    }

    @Test fun clavier_add_a_place() {
        shoot("clavier_add", { tap(word(R.string.places_add)) }) { Shell(start = Routes.PLACES, onSetup = {}) }
        fields("add a place", 1)
    }

    @Test fun clavier_setup_search() {
        shoot("clavier_setup") { FunnelScreen(onDone = {}, start = Step.PLACES) }
        fields("setup, places", 1)
    }

    @Test fun clavier_settings_server() {
        shoot("clavier_settings") { Shell(start = Routes.SETTINGS, onSetup = {}) }
        fields("settings", 1)
    }

    private companion object {
        /** Samsung's, with its toolbar. */
        const val KEYBOARD = 330
    }
}

@Config(qualifiers = "w360dp-h840dp-xhdpi")
class HautClavierClosed : HautClavier("haut_360", 1f)

@Config(qualifiers = "w752dp-h835dp-xhdpi")
class HautClavierOpen : HautClavier("haut_752", 1f)

@Config(qualifiers = "w360dp-h840dp-xhdpi")
class HautClavierClosedXl : HautClavier("haut_360_x13", 1.3f)

@Config(qualifiers = "w752dp-h835dp-xhdpi")
class HautClavierOpenXl : HautClavier("haut_752_x13", 1.3f)
