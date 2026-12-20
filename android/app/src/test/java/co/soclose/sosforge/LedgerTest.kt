package co.soclose.sosforge

import co.soclose.sosforge.core.alert.AlertContext
import co.soclose.sosforge.core.alert.AlertPrefs
import co.soclose.sosforge.core.alert.AlertRules
import co.soclose.sosforge.core.alert.Effect
import co.soclose.sosforge.core.alert.Entry
import co.soclose.sosforge.core.alert.Ledger
import co.soclose.sosforge.core.alert.LedgerState
import co.soclose.sosforge.core.alert.Level
import co.soclose.sosforge.core.alert.Seen
import co.soclose.sosforge.core.feed.FeedChange
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosEvent
import co.soclose.sosforge.core.net.SosJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

/**
 * The ledger is the memory that keeps an alarm honest: it is what makes "never twice" true across a
 * process death, and what makes "the morning still tells you" true after quiet hours. [Ledger]'s own
 * KDoc has claimed this file exists since 0.1.0; until 0.1.4 it did not, and the bound on its memory
 * was never measured.
 *
 * Everything here is a pure JVM test: the shapes come from the verbatim production capture, the rules
 * from tasks/spec-alert-rules-round3.md (rule 8 history, rule 10 quiet hours, rule 11 withdrawal,
 * rule 12 memory bounds).
 */
class LedgerTest {
    private val now = Fixtures.snapshotTime
    private val home = Place("home", "Home", 35.68, 139.76, 300)
    private val prefs = AlertPrefs()
    private val quake = Fixtures.real()

    private fun ev(
        id: String = "e:1",
        sev: String = "severe",
        revision: Int = 1,
        ongoing: Boolean = false,
        expires: String? = null,
        lat: Double = home.lat,
        lon: Double = home.lon,
    ) = quake.copy(
        id = id, clusterId = null, kind = "earthquake", severity = sev, revision = revision,
        lat = lat, lon = lon, magnitude = null, depthKm = 10.0, tsunami = false, bbox = null,
        ongoing = ongoing, expires = expires, time = Instant.ofEpochMilli(now - 300_000L).toString(),
    )

    private fun ctx(quiet: Boolean = false, places: List<Place> = listOf(home)) =
        AlertContext(places, prefs, now, now, quiet)

    private fun up(e: SosEvent) = FeedChange.Upserted(e, null, fromSnapshot = false, breaking = false)

    /** A ledger past its first full read: that one is history (rule 8) and would silence everything. */
    private fun seasoned(initial: LedgerState = LedgerState()) =
        Ledger(initial).also { it.onChanges(emptyList(), ctx(), fullRead = true) }

    private fun rang(fx: List<Effect>) = fx.filterIsInstance<Effect.Show>().count { it.alert }

    // ------------------------------------------------------------------ persistence

    @Test fun the_memory_survives_a_process_death_and_nothing_rings_twice() {
        val l = seasoned()
        val e = ev()
        assertEquals(1, rang(l.onChanges(listOf(up(e)), ctx(), fullRead = false)))
        // what the process writes to disk (AlertEngine.save), read back as another process would
        val json = SosJson.encodeToString(LedgerState.serializer(), l.state)
        val restored = SosJson.decodeFromString(LedgerState.serializer(), json)
        assertEquals(l.state, restored)
        assertTrue("the first read is not taken as history twice", restored.historyDone)
        assertEquals(1, restored.entries.size)
        assertEquals(Severity.SEVERE.rank, restored.entries.getValue("e:1").severity)

        // the new process meets the same event again: a reconnect snapshot carries it, and it is NOT news
        val after = Ledger(restored)
        val fx = after.onChanges(listOf(FeedChange.Upserted(e, null, fromSnapshot = true, breaking = false)), ctx(), fullRead = true)
        assertEquals("already rung before the restart", 0, rang(fx))
        assertEquals(1, after.state.entries.size)
    }

    @Test fun a_ledger_file_written_by_an_older_build_still_reads() {
        // 0.1.2 wrote neither `severity` nor `tsunamiRung`, and no `blocked` count
        val old = """{"entries":{"k":{"key":"k","eventId":"e:1","revision":1,"level":"SEVERE",
            "state":"POSTED","notifId":123,"at":1000}},"retired":["gone"],"historyDone":true}"""
        val s = SosJson.decodeFromString(LedgerState.serializer(), old)
        val entry = s.entries.getValue("k")
        assertEquals(0, entry.severity)
        assertFalse(entry.tsunamiRung)
        assertEquals(0, s.blocked)
        assertEquals(listOf("gone"), s.retired)
        assertTrue(s.seen.isEmpty())
    }

    // ------------------------------------------------------------------ withdrawal (rule 11)

    @Test fun a_withdrawn_alert_takes_its_notification_away_and_is_never_notified_again() {
        val l = seasoned()
        val e = ev()
        val shown = l.onChanges(listOf(up(e)), ctx(), fullRead = false).single() as Effect.Show
        val fx = l.onChanges(listOf(FeedChange.Removed(e.id, "purged")), ctx(), fullRead = false)
        assertEquals(listOf(Effect.Remove(shown.entry.notifId, "e:1")), fx)
        assertTrue("the entry is gone", l.state.entries.isEmpty())
        assertEquals(listOf("e:1"), l.state.retired)
        // the same event re-listed by the next poll (PHIVOLCS, INGV and the JMA all do this) is silent
        assertEquals(0, rang(l.onChanges(listOf(up(e.copy(revision = 2))), ctx(), fullRead = false)))
        assertTrue(l.state.entries.isEmpty())
    }

    @Test fun an_alert_that_stops_concerning_the_owner_is_cancelled_not_left_on_the_lock_screen() {
        val l = seasoned()
        l.onChanges(listOf(up(ev())), ctx(), fullRead = false)
        // the same id, now 900 km away (a revised epicentre), with no place in reach
        val moved = ev(revision = 2, lat = home.lat + 8.0)
        val fx = l.onChanges(listOf(up(moved)), ctx(), fullRead = false)
        assertEquals(1, fx.filterIsInstance<Effect.Remove>().size)
        assertEquals(listOf("e:1"), l.state.retired)
    }

    @Test fun an_alert_past_its_own_expires_is_taken_away_whatever_the_feed_still_says() {
        val l = seasoned()
        val running = ev(ongoing = true, expires = Instant.ofEpochMilli(now + 600_000L).toString())
        assertEquals(1, rang(l.onChanges(listOf(up(running)), ctx(), fullRead = false)))
        val over = running.copy(revision = 2, expires = Instant.ofEpochMilli(now - 1_000L).toString())
        assertEquals(1, l.onChanges(listOf(up(over)), ctx(), fullRead = false).filterIsInstance<Effect.Remove>().size)
    }

    // ------------------------------------------------------------------ quiet hours (rule 10)

    @Test fun release_posts_what_the_night_held_and_drops_what_no_longer_holds() {
        val l = seasoned()
        val near = ev(id = "held:near")
        val gone = ev(id = "held:gone")
        val ended = ev(id = "held:ended")
        val far = ev(id = "held:far")
        l.onChanges(listOf(up(near), up(gone), up(ended), up(far)), ctx(quiet = true), fullRead = false)
        assertEquals("a severe at 3 am is held, not rung", 4, l.heldCount)

        val feed = mapOf(
            "held:near" to near,
            "held:ended" to ended.copy(expires = Instant.ofEpochMilli(now - 1).toString()),
            "held:far" to far.copy(lat = home.lat + 8.0),
            // "held:gone" is no longer in the feed at all
        )
        val fx = l.release(ctx(quiet = false)) { feed[it] }
        assertEquals(listOf("held:near"), fx.filterIsInstance<Effect.Show>().map { it.entry.key })
        assertTrue("the night ending is what rings it", fx.filterIsInstance<Effect.Show>().all { it.alert })
        assertEquals(0, l.heldCount)
        assertEquals(Entry.State.POSTED, l.state.entries.getValue("held:near").state)
        // the three that no longer hold are retired, so a later poll never rings them either
        assertTrue(l.state.retired.containsAll(listOf("held:gone", "held:ended", "held:far")))
    }

    @Test fun release_during_quiet_hours_does_nothing_at_all() {
        val l = seasoned()
        val e = ev()
        l.onChanges(listOf(up(e)), ctx(quiet = true), fullRead = false)
        assertEquals(1, l.heldCount)
        assertTrue(l.release(ctx(quiet = true)) { e }.isEmpty())
        assertEquals("still waiting for the morning", 1, l.heldCount)
    }

    @Test fun an_extreme_at_three_in_the_morning_rings_and_clears_the_lesser_ones_waiting() {
        val l = seasoned()
        l.onChanges(listOf(up(ev(id = "held:a")), up(ev(id = "held:b"))), ctx(quiet = true), fullRead = false)
        assertEquals(2, l.heldCount)
        val fx = l.onChanges(listOf(up(ev(id = "big", sev = "extreme"))), ctx(quiet = true), fullRead = false)
        assertEquals("extreme is never held", 1, rang(fx))
        // the owner is awake and looking at the app: a morning batch would only bury what mattered
        assertEquals(0, l.heldCount)
        assertTrue(l.state.retired.containsAll(listOf("held:a", "held:b")))
    }

    // ------------------------------------------------------------------ memory bounds (rule 12)

    @Test fun the_retired_ring_is_bounded_and_keeps_the_most_recent_keys() {
        val l = seasoned()
        val c = ctx()
        for (i in 0 until Ledger.RETIRED_MAX + 50) {
            val e = ev(id = "k:$i")
            l.onChanges(listOf(up(e)), c, fullRead = false)
            l.onChanges(listOf(FeedChange.Removed(e.id, "purged")), c, fullRead = false)
        }
        assertEquals(Ledger.RETIRED_MAX, l.state.retired.size)
        assertFalse("the oldest fell off", "k:0" in l.state.retired)
        assertTrue("the newest is kept", "k:${Ledger.RETIRED_MAX + 49}" in l.state.retired)
        assertTrue(l.state.entries.isEmpty())
    }

    @Test fun the_seen_map_is_bounded_and_a_new_sighting_refreshes_its_place() {
        val l = seasoned()
        val c = ctx()
        // below the owner's floor, so nothing is ever notified: this exercises `seen` alone
        for (i in 0 until Ledger.SEEN_MAX) l.onChanges(listOf(up(ev(id = "s:$i", sev = "info"))), c, fullRead = false)
        assertEquals(Ledger.SEEN_MAX, l.state.seen.size)
        assertTrue(l.state.entries.isEmpty())
        // seeing the oldest again moves it to the hot end, so the NEXT one evicts s:1, not s:0
        l.onChanges(listOf(up(ev(id = "s:0", sev = "info", revision = 2))), c, fullRead = false)
        l.onChanges(listOf(up(ev(id = "s:new", sev = "info"))), c, fullRead = false)
        assertEquals(Ledger.SEEN_MAX, l.state.seen.size)
        assertTrue("refreshed, so still remembered", "s:0" in l.state.seen)
        assertFalse("the real oldest went instead", "s:1" in l.state.seen)
    }

    @Test fun what_is_remembered_is_the_severity_seen_and_whether_it_concerned_the_owner() {
        val l = seasoned()
        // minor, near: remembered as seen-and-matching-nothing, so an escalation still rings
        l.onChanges(listOf(up(ev(sev = "minor"))), ctx(), fullRead = false)
        assertEquals(Seen(Severity.MINOR.rank, matched = false), l.state.seen["e:1"])
        assertTrue(l.state.entries.isEmpty())
        assertEquals("the escalation the agent used to swallow", 1, rang(l.onChanges(listOf(up(ev(revision = 2))), ctx(), fullRead = false)))
        // far from every place: not remembered at all, or the map would fill with the whole world
        val l2 = seasoned()
        l2.onChanges(listOf(up(ev(id = "far", sev = "minor", lat = -40.0, lon = -70.0))), ctx(), fullRead = false)
        assertTrue(l2.state.seen.isEmpty())
    }

    @Test fun a_still_running_alert_the_feed_keeps_showing_can_never_be_evicted_and_ring_twice() {
        // THE bug this bound carried. `retired` keeps 2000 keys oldest-first and a key used to be
        // stamped only at the moment it was cancelled. A severe alert still RUNNING in the feed, whose
        // notification was taken away (the owner moved; it was downgraded and matched again), fell off
        // the ring after 2000 later retirements -- and `ongoing` makes an alert news for ever, so the
        // next poll rang it a second time for something already read and dismissed.
        val l = seasoned()
        val c = ctx()
        val running = ev(id = "running", ongoing = true)
        l.onChanges(listOf(up(running)), c, fullRead = false)
        l.onChanges(listOf(FeedChange.Removed("running", "out_of_scope")), c, fullRead = false)
        assertTrue("running" in l.state.retired)

        // two thousand and fifty other alerts come and go while it keeps being re-listed every poll
        for (i in 0 until Ledger.RETIRED_MAX + 50) {
            val e = ev(id = "noise:$i")
            l.onChanges(listOf(up(e), up(running.copy(revision = i + 2))), c, fullRead = false)
            l.onChanges(listOf(FeedChange.Removed(e.id, "purged")), c, fullRead = false)
        }
        assertEquals(Ledger.RETIRED_MAX, l.state.retired.size)
        assertTrue("the feed still shows it, so it is still remembered", "running" in l.state.retired)
        assertEquals(0, rang(l.onChanges(listOf(up(running.copy(revision = 9999))), c, fullRead = false)))
        assertTrue(l.state.entries.isEmpty())
    }

    @Test fun a_key_the_feed_stopped_showing_is_what_the_bound_forgets() {
        // The honest cost of the bound, measured rather than claimed: once a key has been out of the
        // feed for RETIRED_MAX other retirements, it IS forgotten, and an event returning under that
        // same id is judged as new. That is the intended trade -- the memory cannot grow for ever --
        // and it now only reaches events the feed has stopped carrying.
        val evicted = LedgerState(
            retired = (0 until Ledger.RETIRED_MAX).map { "other:$it" },
            historyDone = true,
        )
        val l = Ledger(evicted)
        assertFalse("e:1" in l.state.retired)
        assertEquals(1, rang(l.onChanges(listOf(up(ev())), ctx(), fullRead = false)))
    }

    // ------------------------------------------------------------------ pruning and the blocked count

    @Test fun an_old_entry_is_pruned_and_its_key_retired_so_it_never_rings_again() {
        val l = seasoned()
        val running = ev(ongoing = true)
        l.onChanges(listOf(up(running)), ctx(), fullRead = false)
        l.prune(now + Ledger.PRUNE_MS + 1)
        assertTrue(l.state.entries.isEmpty())
        assertEquals(listOf("e:1"), l.state.retired)
        assertEquals("a week-old running alert does not come back as news", 0, rang(l.onChanges(listOf(up(running)), ctx(), fullRead = false)))
        // and an entry younger than the window is left alone
        val l2 = seasoned()
        l2.onChanges(listOf(up(running)), ctx(), fullRead = false)
        l2.prune(now + Ledger.PRUNE_MS - 1)
        assertEquals(1, l2.state.entries.size)
    }

    @Test fun postedMissing_names_only_what_must_be_verified_against_the_server() {
        val l = seasoned()
        l.onChanges(listOf(up(ev(id = "a")), up(ev(id = "b"))), ctx(), fullRead = false)
        l.onChanges(listOf(up(ev(id = "c"))), ctx(quiet = true), fullRead = false)
        assertEquals(listOf("b"), l.postedMissing(setOf("a", "c")).map { it.eventId })
        assertTrue("a held entry shows nothing, so there is nothing to verify", l.postedMissing(setOf("a", "b")).none { it.eventId == "c" })
    }

    @Test fun the_blocked_count_is_the_honest_number_settings_shows() {
        val l = seasoned()
        l.countBlocked(0)
        assertEquals(0, l.state.blocked)
        l.countBlocked(2)
        l.countBlocked(3)
        assertEquals(5, l.state.blocked)
    }

    // ------------------------------------------------------------------ history (rule 8)

    @Test fun the_first_full_read_is_history_and_every_later_snapshot_is_not() {
        val l = Ledger()
        val first = l.onChanges(
            listOf(FeedChange.Upserted(ev(id = "old"), null, fromSnapshot = true, breaking = false)),
            ctx(), fullRead = true,
        )
        assertEquals("install must not ring for the state of the world", 0, first.size)
        assertTrue(l.state.historyDone)
        // a RECONNECT snapshot carries what happened during the outage: an id never seen before rings
        val second = l.onChanges(
            listOf(FeedChange.Upserted(ev(id = "during-the-outage"), null, fromSnapshot = true, breaking = false)),
            ctx(), fullRead = true,
        )
        assertEquals(1, rang(second))
    }

    @Test fun a_split_first_snapshot_is_history_across_every_one_of_its_chunks() {
        val l = Ledger()
        l.onChanges(
            listOf(FeedChange.Upserted(ev(id = "chunk1"), null, fromSnapshot = true, breaking = false)),
            ctx(), fullRead = true, complete = false,
        )
        assertFalse("not done until the last chunk", l.state.historyDone)
        val last = l.onChanges(
            listOf(FeedChange.Upserted(ev(id = "chunk2"), null, fromSnapshot = true, breaking = false)),
            ctx(), fullRead = true, complete = true,
        )
        assertEquals("the second chunk is the same history as the first", 0, last.size)
        assertTrue(l.state.historyDone)
        assertNull(l.state.entries["chunk2"])
    }

    @Test fun a_live_message_inside_the_first_snapshot_batch_is_not_history() {
        // a tick's event arriving in the same batch as the snapshot is news, snapshot or not
        val l = Ledger()
        val fx = l.onChanges(
            listOf(
                FeedChange.Upserted(ev(id = "in-the-snapshot"), null, fromSnapshot = true, breaking = false),
                FeedChange.Upserted(ev(id = "live"), null, fromSnapshot = false, breaking = true),
            ),
            ctx(), fullRead = true,
        )
        assertEquals(listOf("live"), fx.filterIsInstance<Effect.Show>().map { it.event.id })
    }

    // ------------------------------------------------------------------ the level each entry carries

    @Test fun the_entry_carries_the_place_it_concerns_and_the_level_that_rang() {
        val l = seasoned()
        val fx = l.onChanges(listOf(up(ev(sev = "extreme"))), ctx(), fullRead = false).single() as Effect.Show
        assertEquals(Level.EXTREME, fx.entry.level)
        assertEquals("Home", fx.entry.placeName)
        assertEquals(AlertRules.notifIdFor("e:1"), fx.entry.notifId)
        assertTrue("never 1 or 2: those are the service's own", fx.entry.notifId >= 100)
        assertEquals(0.0, fx.match.distanceKm, 1.0)
    }
}
