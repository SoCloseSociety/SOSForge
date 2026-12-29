package co.soclose.sosforge.screens

// Shape of GSTATSFORGE/android app/src/test/.../screens/Screens.kt (0.2.4, GStats commit cdb56f0): the
// window's root view drawn into a Bitmap ourselves (Robolectric NATIVE graphics), inside a Box painted
// with the theme background, at real panel sizes. No captureToImage: it waits for idle frames.

import co.soclose.sosforge.MainActivity
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.core.app.ApplicationProvider
import co.soclose.sosforge.Fixtures
import co.soclose.sosforge.SosApp
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.net.ApiVersion
import co.soclose.sosforge.core.net.GuidanceReader
import co.soclose.sosforge.core.net.SosJson
import co.soclose.sosforge.feature.detail.EventDetail
import co.soclose.sosforge.feature.funnel.FunnelScreen
import co.soclose.sosforge.feature.funnel.Step
import co.soclose.sosforge.ui.kit.ScreensMode
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.nav.Shell
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.SosTheme
import co.soclose.sosforge.ui.theme.ThemeMode
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.text.TextLayoutResult
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * Every funnel step and every screen rendered to PNG on the JVM, from the VERBATIM production capture
 * (fixtures/ws.ndjson snapshot + sources) and lane B's guidance body. Run on demand:
 *   ./gradlew --no-daemon :app:testDebugUnitTest -Psos.screens=true --tests '*Screens*'
 * Output: app/build/screens/<variant>/<screen>.png
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
abstract class ScreensBase(private val variant: String, private val scale: Float, private val mode: ThemeMode) {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()
    protected lateinit var app: SosApp

    @Before fun seed() {
        assumeTrue("screenshots run with -Psos.screens=true", System.getProperty("sos.screens") == "true")
        ScreensMode.on = true
        app = ApplicationProvider.getApplicationContext()
        val snap = Fixtures.snapshot
        app.seedForScreens(snap.events, snap.sources, snap.serverTimeMs!!, fromCache = false)
        app.pinnedLink = Link.LIVE
        app.prefs.setPlaces(
            listOf(
                Place("la", "Los Angeles", 34.05, -118.24, 300, "search"),
                Place("ath", "Athens", 37.98, 23.73, 300, "search"),
            ),
        )
        app.prefs.setOnboarded(true)
        val g = GuidanceReader.read(SosJson.parseToJsonElement(Fixtures.text("guidance-en.json")), "en")
        app.seedVersionForScreens(ApiVersion(null, listOf(ApiVersion.GUIDANCE, ApiVersion.WS_ZONES)), g)
    }

    /** All the window roots (the app, then each sheet), bottom to top. */
    @Suppress("UNCHECKED_CAST")
    protected fun windows(): List<View> {
        val g = Class.forName("android.view.WindowManagerGlobal")
        val inst = g.getMethod("getInstance").invoke(null)
        return (g.getDeclaredField("mViews").apply { isAccessible = true }.get(inst) as List<View>).filter { it.width > 0 }
    }

    protected fun settle(rounds: Int = 6) = repeat(rounds) {
        Thread.sleep(40)
        rule.mainClock.advanceTimeBy(300)
        shadowOf(Looper.getMainLooper()).idle()
    }

    protected fun tap(m: SemanticsMatcher, index: Int = 0) {
        val nodes = rule.onAllNodes(m)
        settle(1)
        nodes[index].performSemanticsAction(SemanticsActions.OnClick)
        settle()
    }

    protected fun shoot(name: String, act: () -> Unit = {}, content: @Composable () -> Unit) {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            SosTheme(mode = mode, textScale = scale) {
                Box(Modifier.fillMaxSize().background(Sos.colors.bg0)) { content() }
            }
        }
        settle()
        act()
        val roots = windows()
        val bmp = Bitmap.createBitmap(roots.first().width, roots.first().height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        roots.forEach { it.draw(canvas) }
        val dir = File(System.getProperty("sos.screens.out") ?: "build/screens", variant).apply { mkdirs() }
        File(dir, "$name.png").outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        val nodes = rule.onAllNodes(isRoot(), useUnmergedTree = true).fetchSemanticsNodes()
        val checks = nodes.map { Overflow.check(it, bmp.width) }
        val hard = checks.flatMap { it.first }
        val soft = checks.flatMap { it.second }
        val small = rule.onAllNodes(isRoot()).fetchSemanticsNodes().flatMap { Overflow.underFinger(it, 44 * rule.activity.resources.displayMetrics.density) }
        File(dir, "overflow.txt").appendText(
            "== $name: ${hard.size} overflow, ${soft.size} ellipsized\n" + (hard.map { "  OVERFLOW $it" } + small.map { "  under44 $it" } + soft.map { "  ellipsized $it" }).joinToString("\n") + "\n",
        )
        // unfolded (600 dp and more): nothing to press on the fold, and no button wider than 320 dp
        val dp = rule.activity.resources.displayMetrics.density
        val onFold = if (foldCheck && bmp.width / dp >= 600f) rule.onAllNodes(isRoot()).fetchSemanticsNodes().flatMap { Overflow.onTheFold(it, bmp.width, dp) } else emptyList()
        File(dir, "overflow.txt").appendText(onFold.joinToString("") { "  FOLD $it\n" })
        assertTrue("$variant/$name overflows:\n" + hard.joinToString("\n"), hard.isEmpty())
        assertTrue("$variant/$name on the fold:\n" + onFold.joinToString("\n"), onFold.isEmpty())
    }

    /** False where the drawn window is not the app's (the folding test holds a 360 or 752 dp screen in a larger one). */
    protected open val foldCheck = true

    /** The page a tapped notification opens: the alert's own page, inside the shell (the menu stays). */
    protected fun eventPage(name: String, id: String) {
        MainActivity.OPEN_EVENT.value = id
        shoot(name) { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    /** A real event with the most to show: a CAP instruction and a position, else the first placed one. */
    private fun richEvent(): String = Fixtures.snapshot.events.firstOrNull { it.hasPosition && !it.instruction.isNullOrBlank() }?.id
        ?: Fixtures.snapshot.events.first { it.hasPosition }.id

    /** The swarm the replay rang for near Los Angeles (AlertRulesTest), shown with its distances. */
    private fun nearEvent(): String = Fixtures.snapshot.events.firstOrNull { it.id.startsWith("swarm:33.5") }?.id ?: richEvent()

    @Test fun f1_welcome() = shoot("f1_welcome") { FunnelScreen(onDone = {}, start = Step.WELCOME) }
    @Test fun f2_places() = shoot("f2_places") { FunnelScreen(onDone = {}, start = Step.PLACES) }
    @Test fun f3_kinds() = shoot("f3_kinds") { FunnelScreen(onDone = {}, start = Step.KINDS) }
    @Test fun f4_notify() = shoot("f4_notify") { FunnelScreen(onDone = {}, start = Step.NOTIFY) }
    @Test fun f5_background() = shoot("f5_background") { FunnelScreen(onDone = {}, start = Step.BACKGROUND) }
    @Test fun f6_done() = shoot("f6_done") { FunnelScreen(onDone = {}, start = Step.DONE) }

    /** No place yet (the Fold, 0.1.1): the step must lead back to adding one, not just "Continue". */
    @Test fun f5b_background_no_place() {
        app.prefs.setPlaces(emptyList())
        shoot("f5b_background_no_place") { FunnelScreen(onDone = {}, start = Step.BACKGROUND) }
    }
    @Test fun s1_live() = shoot("s1_live") { Shell(start = Routes.LIVE, onSetup = {}) }
    @Test fun s2_map() = shoot("s2_map") { Shell(start = Routes.MAP, onSetup = {}) }
    @Test fun s3_places() = shoot("s3_places") { Shell(start = Routes.PLACES, onSetup = {}) }
    @Test fun s4_sources() = shoot("s4_sources") { Shell(start = Routes.SOURCES, onSetup = {}) }
    @Test fun s5_settings() = shoot("s5_settings") { Shell(start = Routes.SETTINGS, onSetup = {}) }
    @Test fun s5b_menu() = shoot("s5b_menu") { Shell(start = if (rule.activity.resources.configuration.screenWidthDp < 600) Routes.MENU else Routes.SETTINGS, onSetup = {}) }
    @Test fun s6_detail_warning() = eventPage("s6_detail_warning", richEvent())
    @Test fun s7_detail_near() = eventPage("s7_detail_near", nearEvent())

    /** An alert picked in Live: its own page on the cover screen, list + detail beside the rail. */
    @Test fun s10_live_alert_open() = shoot("s10_live_alert_open", {
        // the first alert row in view (its age ends in "ago"); at the largest text on the smallest card none is
        val rows = androidx.compose.ui.test.hasText(" ago", substring = true) and androidx.compose.ui.test.hasClickAction()
        assumeTrue("no alert row in view at this size", rule.onAllNodes(rows).fetchSemanticsNodes().isNotEmpty())
        tap(rows)
        assertTrue("the alert is open", rule.onAllNodes(androidx.compose.ui.test.hasText(rule.activity.getString(co.soclose.sosforge.R.string.detail_show_map))).fetchSemanticsNodes().isNotEmpty())
    }) { Shell(start = Routes.LIVE, onSetup = {}) }

    @Test fun s8_live_cached_unreachable() {
        val snap = Fixtures.snapshot
        app.seedForScreens(snap.events, snap.sources, snap.serverTimeMs!!, fromCache = true)
        app.pinnedLink = Link.RECONNECTING
        shoot("s8_live_cached_unreachable") { Shell(start = Routes.LIVE, onSetup = {}) }
    }

    @Test fun s9_live_busy() {
        app.pinnedLink = Link.BUSY
        shoot("s9_live_busy") { Shell(start = Routes.LIVE, onSetup = {}) }
    }
}

// Fold cover 360 x 780 dp, Fold inner 752 x 835 dp: the real panels. Lunaire and Doux, normal and largest text.
@Config(qualifiers = "w360dp-h780dp-xxhdpi")
class Screens360Lunaire : ScreensBase("360_lunaire", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w360dp-h780dp-xxhdpi")
class Screens360Doux : ScreensBase("360_doux", 1f, ThemeMode.DOUX)

@Config(qualifiers = "w360dp-h780dp-xxhdpi")
class Screens360LunaireXl : ScreensBase("360_lunaire_xl", 1.3f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w360dp-h780dp-xxhdpi")
class Screens360DouxXl : ScreensBase("360_doux_xl", 1.3f, ThemeMode.DOUX)

@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class Screens752Lunaire : ScreensBase("752_lunaire", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class Screens752Doux : ScreensBase("752_doux", 1f, ThemeMode.DOUX)

@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class Screens752LunaireXl : ScreensBase("752_lunaire_xl", 1.3f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w752dp-h835dp-xxhdpi")
class Screens752DouxXl : ScreensBase("752_doux_xl", 1.3f, ThemeMode.DOUX)

// Tall: the whole of each long page at the largest text, to see every card end (owner rule).
@Config(qualifiers = "w360dp-h2600dp-xxhdpi")
class Screens360TallXl : ScreensBase("360_tall_lunaire_xl", 1.3f, ThemeMode.LUNAIRE)

// French at the cover's width: the longest of the five languages.
@Config(qualifiers = "fr-w360dp-h780dp-xxhdpi")
class Screens360French : ScreensBase("360_fr_doux", 1f, ThemeMode.DOUX)

// The two-column frontier from the other side (Fold inner in landscape).
@Config(qualifiers = "w835dp-h752dp-xxhdpi")
class Screens835Lunaire : ScreensBase("835_land_lunaire", 1f, ThemeMode.LUNAIRE)

/**
 * The owner's rule measured on the real layout (2026-10-10: nothing overflows its card, long detail
 * behind "Show more"), not eyeballed: the semantics tree of the rendered screen, walked.
 *  - OVERFLOW (fails the test): a node pushed past the window's left or right edge, or a text cut in
 *    WIDTH (a single line wider than its box: a word cut mid-way). Nodes inside a horizontal scroller
 *    (the chip rows) are exempt: going past the edge is what a scroller does.
 *  - ellipsized (listed in overflow.txt for review): a text cut at its maxLines. That is the "Show
 *    more" pattern, or a two-line title; each one is read, not assumed.
 */
object Overflow {
    fun check(root: SemanticsNode, widthPx: Int): Pair<List<String>, List<String>> {
        val hard = mutableListOf<String>()
        val soft = mutableListOf<String>()
        fun label(n: SemanticsNode): String =
            (n.config.getOrNull(SemanticsProperties.Text)?.joinToString(" ") { it.text }
                ?: n.config.getOrNull(SemanticsProperties.ContentDescription)?.joinToString(" ") ?: "#${n.id}").take(60)
        fun walk(n: SemanticsNode, inScroller: Boolean) {
            val scroller = inScroller || n.config.getOrNull(SemanticsProperties.HorizontalScrollAxisRange) != null
            val b = n.boundsInRoot
            if (!scroller && b.width > 0 && (b.right > widthPx + 1 || b.left < -1)) hard += "${label(n)} [${b.left.toInt()}..${b.right.toInt()} of $widthPx px]"
            n.config.getOrNull(SemanticsActions.GetTextLayoutResult)?.action?.let { get ->
                val out = mutableListOf<TextLayoutResult>()
                if (runCatching { get(out) }.getOrDefault(false)) out.firstOrNull()?.let { t ->
                    // NOT t.didOverflowWidth: the semantics action re-lays the text out at its MAX width,
                    // so every wrap-content text shorter than that read as "cut" (288 false failures on the
                    // first run). A line wider than the box it is drawn in is the real cut, whatever the
                    // alignment.
                    val widest = (0 until t.lineCount).maxOfOrNull { t.getLineRight(it) - t.getLineLeft(it) } ?: 0f
                    if (!scroller && b.width > 0 && widest > b.width + 1) hard += "${label(n)} (cut in width: ${widest.toInt()} px in ${b.width.toInt()})"
                    else if (t.didOverflowHeight) soft += label(n)
                    brokenWord(t)?.let { hard += "${label(n)} (word broken across lines: $it)" }
                }
            }
            n.children.forEach { walk(it, scroller) }
        }
        walk(root, false)
        return hard to soft
    }

    /**
     * The fold of an unfolded window runs down its middle. Listed (and failed): anything to press whose
     * centre is within 20 dp of it while it is 320 dp wide or less (a button, a switch, a link sitting ON
     * the fold), anything that does not keep 44 dp to press clear of that band, and a button (under 60 dp
     * tall and saying one thing: a row or a card of a list says several) wider than 320 dp. Rows and cards as wide as their column cross the fold by nature: they keep a clear side.
     * The filter lines slide: exempt.
     */
    fun onTheFold(root: SemanticsNode, widthPx: Int, density: Float): List<String> {
        val out = mutableListOf<String>()
        val mid = widthPx / 2f
        val lo = mid - 20 * density
        val hi = mid + 20 * density
        fun label(n: SemanticsNode): String =
            (n.config.getOrNull(SemanticsProperties.Text)?.joinToString(" ") { it.text }
                ?: n.config.getOrNull(SemanticsProperties.ContentDescription)?.joinToString(" ") ?: "#${n.id}").take(40)
        fun walk(n: SemanticsNode, inScroller: Boolean) {
            val scroller = inScroller || n.config.getOrNull(SemanticsProperties.HorizontalScrollAxisRange) != null
            val b = n.boundsInRoot
            if (!scroller && n.config.getOrNull(SemanticsActions.OnClick) != null && b.width > 0 && b.height > 0) {
                val w = b.width / density
                val at = "${label(n)} [${(b.left / density).toInt()}..${(b.right / density).toInt()} dp]"
                val crosses = b.left < hi && b.right > lo
                val centre = (b.left + b.right) / 2f
                val clear = maxOf(lo - b.left, b.right - hi) / density
                // a button says ONE thing; a row or a card of a list (several texts: a name, a state, an age) is content
                val button = n.config.getOrNull(SemanticsProperties.Role) == androidx.compose.ui.semantics.Role.Button && b.height / density < 60f &&
                    (n.config.getOrNull(SemanticsProperties.Text)?.size ?: 0) <= 1
                if (crosses && w <= 320f && centre in lo..hi) out += "centred on the fold: $at"
                else if (crosses && clear < 44f) out += "under 44 dp clear of the fold: $at"
                if (button && w > 320.5f) out += "button wider than 320 dp: $at"
            }
            n.children.forEach { walk(it, scroller) }
        }
        walk(root, false)
        return out
    }

    /** Everything that can be pressed and is smaller than a finger (44 dp), measured on its touch bounds. */
    fun underFinger(root: SemanticsNode, minPx: Float): List<String> {
        val out = mutableListOf<String>()
        fun walk(n: SemanticsNode, scrolled: Boolean) {
            val sc = scrolled || n.config.getOrNull(SemanticsProperties.HorizontalScrollAxisRange) != null || n.config.getOrNull(SemanticsProperties.VerticalScrollAxisRange) != null
            val b = n.touchBoundsInRoot
            // inside a scroller a half-visible row is clipped, not small: its full size is asked instead
            val w = if (sc) maxOf(b.width, n.size.width.toFloat()) else b.width
            val h = if (sc) maxOf(b.height, n.size.height.toFloat()) else b.height
            if (n.config.getOrNull(SemanticsActions.OnClick) != null && b.width > 0 && (w < minPx - 1 || h < minPx - 1)) {
                out += (n.config.getOrNull(SemanticsProperties.ContentDescription)?.joinToString() ?: n.config.getOrNull(SemanticsProperties.Text)?.joinToString { it.text } ?: "#${n.id}").take(40) + " ${w.toInt()}x${h.toInt()} px"
            }
            n.children.forEach { walk(it, sc) }
        }
        walk(root, false)
        return out
    }

    /**
     * A short word split between two lines ("Liv / e"): a layout too narrow for its words, which no
     * width check sees (Compose breaks the word instead of overflowing). Long tokens (ids, URLs,
     * hashes, over 18 characters) may break anywhere (owner rule: overflow-wrap anywhere), and so may
     * CJK text, which has no spaces.
     */
    fun brokenWord(t: TextLayoutResult): String? {
        val txt = t.layoutInput.text.text
        fun latin(ch: Char) = ch.isLetterOrDigit() && ch.code < 0x2E80
        for (i in 0 until t.lineCount - 1) {
            val end = t.getLineEnd(i, visibleEnd = false)
            if (end <= 0 || end >= txt.length || !latin(txt[end - 1]) || !latin(txt[end])) continue
            var a = end
            while (a > 0 && !txt[a - 1].isWhitespace()) a--
            var b = end
            while (b < txt.length && !txt[b].isWhitespace()) b++
            if (b - a <= 18) return txt.substring(a, end) + " / " + txt.substring(end, b)
        }
        return null
    }
}

// Round 2 (2026-10-27): every format. The narrowest phone, a landscape phone (rail, no labels), the
// fold34 AVD inner screen, a tablet, and the system font scale 2.0 on top of the owner's text size.
@Config(qualifiers = "w320dp-h640dp-xxhdpi")
class Screens320Lunaire : ScreensBase("320_lunaire", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w320dp-h640dp-xxhdpi")
class Screens320DouxFont2 : ScreensBase("320_doux_font2", 2f, ThemeMode.DOUX)

@Config(qualifiers = "w360dp-h780dp-xxhdpi")
class Screens360LunaireFont2 : ScreensBase("360_lunaire_font2", 2f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w800dp-h360dp-xxhdpi")
class Screens800x360Lunaire : ScreensBase("800x360_land_phone_lunaire", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w673dp-h841dp-xxhdpi")
class Screens673Doux : ScreensBase("673_fold34_inner_doux", 1f, ThemeMode.DOUX)

@Config(qualifiers = "w1280dp-h800dp-xhdpi")
class Screens1280Lunaire : ScreensBase("1280_tablet_lunaire", 1f, ThemeMode.LUNAIRE)

@Config(qualifiers = "w1280dp-h800dp-xhdpi")
class Screens1280DouxFont2 : ScreensBase("1280_tablet_doux_font2", 2f, ThemeMode.DOUX)
