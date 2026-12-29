package co.soclose.sosforge

import co.soclose.sosforge.R
import co.soclose.sosforge.socle.largeurPanneau
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.feed.FeedState
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.feature.common.FeedStatusRules
import co.soclose.sosforge.feature.common.Known
import co.soclose.sosforge.feature.places.Watched
import co.soclose.sosforge.socle.Menu
import co.soclose.sosforge.socle.delaiReprise
import co.soclose.sosforge.socle.menuPour
import co.soclose.sosforge.socle.plafond
import co.soclose.sosforge.ui.nav.Routes
import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The shared rules, and the one that matters most here: a read that failed never looks like "nothing to report". */
class SocleTest {
    @Test fun only_a_complete_live_feed_may_say_nothing() {
        val f = FeedState(lastMessageAt = 1L)
        assertEquals(Known.YES, FeedStatusRules.known(Link.LIVE, f))
        assertEquals("a saved copy", Known.LOADING, FeedStatusRules.known(Link.LIVE, f.copy(fromCache = true)))
        assertEquals("half a snapshot", Known.LOADING, FeedStatusRules.known(Link.LIVE, f.copy(snapshotRemaining = 2)))
        for (l in Link.entries.filter { it != Link.LIVE && it != Link.WATCHING }) assertNotEquals("$l", Known.YES, FeedStatusRules.known(l, f))
    }

    @Test fun a_failed_or_old_read_is_not_an_answer() {
        val now = 10_000_000L
        assertEquals(Known.LOADING, FeedStatusRules.known(null, false, now))
        assertEquals(Known.NO, FeedStatusRules.known(now, true, now))
        assertEquals(Known.LOADING, FeedStatusRules.known(now - FeedStatusRules.READ_FRESH_MS - 1, false, now))
        assertEquals(Known.YES, FeedStatusRules.known(now - 1_000, false, now))
    }

    @Test fun a_place_is_quiet_only_when_the_feed_was_read() {
        assertEquals(Watched.QUIET, Watched.of(emptyList(), Known.YES))
        assertEquals(Watched.CHECKING, Watched.of(emptyList(), Known.LOADING))
        assertEquals(Watched.UNREAD, Watched.of(emptyList(), Known.NO))
        val severe = Fixtures.snapshot.events.first { it.severityOf.rank >= Severity.SEVERE.rank }
        // what is known stays said, even once the link is lost
        for (k in Known.entries) assertEquals(Watched.SEVERE, Watched.of(listOf(severe), k))
    }

    @Test fun every_page_is_a_door_or_behind_menu() {
        assertEquals(Routes.RAIL.toSet(), (Routes.BAR - Routes.MENU + Routes.IN_MENU).toSet())
        assertTrue(Routes.BAR.size <= 5)
        for (r in Routes.RAIL) assertTrue(r, Routes.door(r, bar = true) in Routes.BAR && Routes.door(r, bar = false) == r)
        assertEquals(Routes.SETTINGS, Routes.door(Routes.MENU, bar = false))
    }

    @Test fun the_menu_the_caps_and_the_retries() {
        assertEquals(Menu.Barre, menuPour(360.dp, 840.dp))
        assertEquals(Menu.Barre, menuPour(599.dp, 840.dp))
        assertEquals(Menu.Rail, menuPour(752.dp, 835.dp))
        assertEquals(Menu.RailIcones, menuPour(800.dp, 360.dp))
        assertEquals(420.dp, plafond(840.dp, question = true))
        assertEquals(630.dp, plafond(840.dp, question = false))
        assertEquals(listOf(5L, 10L, 20L, 40L, 60L, 60L), (1..6).map { delaiReprise(it) / 1000 })
    }

    @Test fun folding_never_recreates_the_screen() {
        val m = File("src/main/AndroidManifest.xml").readText()
        val c = Regex("android:configChanges=\"([^\"]*)\"").find(m)!!.groupValues[1].split('|')
        assertTrue(c.containsAll(listOf("orientation", "screenSize", "smallestScreenSize", "screenLayout", "keyboard", "keyboardHidden", "uiMode", "density")))
    }

    @Test fun a_source_error_is_said_in_words() {
        assertEquals(R.string.source_error_timeout, Words.sourceError("HTTPStatusError: Server error '504 Gateway Time-out' for url 'https://example.org/feed'"))
        assertEquals(R.string.source_error_timeout, Words.sourceError("ReadTimeout: "))
        assertEquals(R.string.source_error_server, Words.sourceError("HTTPStatusError: Server error '502 Bad Gateway' for url 'https://example.org'"))
        assertEquals(R.string.source_error_refused, Words.sourceError("HTTPStatusError: Client error '403 Forbidden' for url 'https://example.org'"))
        assertEquals(R.string.source_error_rate, Words.sourceError("HTTPStatusError: Client error '429 Too Many Requests'"))
        assertEquals("a port is not a status", R.string.source_error_network, Words.sourceError("ConnectError: [Errno 111] Connection refused (example.org:443)"))
        assertEquals(R.string.source_error_format, Words.sourceError("JSONDecodeError: Expecting value: line 1 column 1 (char 0)"))
        assertEquals(R.string.source_error_other, Words.sourceError("RuntimeError: boom"))
    }

    @Test fun a_figure_that_is_not_a_number_is_not_read() {
        assertEquals("--", co.soclose.sosforge.core.Fmt.magnitude(Double.NaN))
        assertEquals("--", co.soclose.sosforge.core.Fmt.magnitude(Double.POSITIVE_INFINITY))
        assertEquals("4.2", co.soclose.sosforge.core.Fmt.magnitude(4.2))
    }

    @Test fun the_right_panel_is_half_the_window_between_380_and_520() {
        assertEquals(380.dp, largeurPanneau(752.dp))
        assertEquals(380.dp, largeurPanneau(600.dp))
        assertEquals(417.5.dp, largeurPanneau(835.dp))
        assertEquals(520.dp, largeurPanneau(1280.dp))
    }
}
