package co.soclose.sosforge

import co.soclose.sosforge.core.alert.AlertContext
import co.soclose.sosforge.core.alert.AlertPrefs
import co.soclose.sosforge.core.alert.AlertRules
import co.soclose.sosforge.core.alert.Decision
import co.soclose.sosforge.core.alert.Effect
import co.soclose.sosforge.core.alert.Entry
import co.soclose.sosforge.core.alert.Ledger
import co.soclose.sosforge.core.alert.Level
import co.soclose.sosforge.core.alert.Signal
import co.soclose.sosforge.core.feed.FeedChange
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.live.LinkRules
import co.soclose.sosforge.core.live.LiveClient
import co.soclose.sosforge.core.live.SocketState
import co.soclose.sosforge.core.net.Details
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosEvent
import co.soclose.sosforge.core.net.SosJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

/**
 * Round 3: the four surfaces are supposed to answer "does this concern you" the same way
 * (tasks/spec-alert-rules-round3.md). These are Android's side of that table, plus the three P0
 * honesty bugs 0.1.3 shipped with.
 *
 * Every number here is either the spec's or MEASURED on the verbatim production capture of
 * 2026-12-20 ([Fixtures.areaEvents], [Fixtures.sourcesV2], [Fixtures.placeReport]).
 */
class Round3Test {
    private val now = Fixtures.snapshotTime
    private val iso = { ms: Long -> Instant.ofEpochMilli(ms).toString() }
    private val quake = Fixtures.real()
    private val home = Place("home", "Home", 35.68, 139.76, 300)
    private val prefs = AlertPrefs()

    private fun ev(
        kind: String = "earthquake",
        sev: String = "severe",
        lat: Double? = home.lat,
        lon: Double? = home.lon,
        mag: Double? = null,
        depth: Double? = null,
        tsunami: Boolean = false,
        id: String = "test:1",
        ageMin: Long = 5,
        revision: Int = 1,
    ) = quake.copy(
        id = id, clusterId = null, kind = kind, severity = sev, lat = lat, lon = lon,
        magnitude = mag, depthKm = depth, tsunami = tsunami, revision = revision,
        time = iso(now - ageMin * 60_000L), bbox = null, expires = null, ongoing = false,
    )

    // ------------------------------------------------------------------ rule 1: reach

    @Test fun the_felt_radius_is_the_agents_formula_with_its_depth_term_and_its_cap() {
        // the values the spec prints, to the kilometre
        assertEquals(68.0, Geo.feltRadiusKm(4.0, 10.0), 1.0)
        assertEquals(109.0, Geo.feltRadiusKm(4.5, 10.0), 1.0)
        assertEquals(176.0, Geo.feltRadiusKm(5.0, 10.0), 1.0)
        assertEquals(457.0, Geo.feltRadiusKm(6.0, 10.0), 1.0)
        assertEquals(1188.0, Geo.feltRadiusKm(7.0, 10.0), 1.0)
        // the spec's own table prints 1904 for M7.5; the formula it prints beside it yields 1915.8, and
        // the formula is the contract (it is the agent's code, proximity.py:137). The printed value is
        // a typo in the prose, reported to the owner, NOT reproduced here: this asserts the formula.
        assertEquals(1915.8, Geo.feltRadiusKm(7.5, 10.0), 1.0)
        assertEquals(2000.0, Geo.feltRadiusKm(8.0, 10.0), 0.001)
        assertEquals("capped", 2000.0, Geo.feltRadiusKm(9.5, 10.0), 0.001)
        // a deep quake is felt wider: the agent's 1.4, above 70 km only
        assertEquals(457.0 * 1.4, Geo.feltRadiusKm(6.0, 71.0), 1.0)
        assertEquals(457.0, Geo.feltRadiusKm(6.0, 70.0), 1.0)
        // below the pivot the curve stops at its 10 km base, as the agent clamps it. IMO Iceland
        // publishes NEGATIVE magnitudes: without the clamp an M-0.5 reached 0.9 km here and 10 km there.
        assertEquals(10.0, Geo.feltRadiusKm(2.0, 10.0), 0.001)
        assertEquals(10.0, Geo.feltRadiusKm(0.5, 10.0), 0.001)
        assertEquals(10.0, Geo.feltRadiusKm(-0.5, 10.0), 0.001)
        // no magnitude is 0, never a guess: the owner's own radius is the floor (rule 1)
        assertEquals(0.0, Geo.feltRadiusKm(null, 10.0), 0.0)
    }

    @Test fun a_M78_at_500_km_is_no_longer_silent_on_the_phone() {
        // the spec's first measured example. 0.1.3: reach = the flat 300 km radius, so nothing.
        val far = Place("p", "Home", home.lat + 4.5, home.lon, 300) // ~500 km
        val big = ev(mag = 7.8, depth = 10.0)
        assertTrue(Geo.distanceKm(far, big)!! > 450.0)
        assertEquals(300.0, far.radiusKm.toDouble(), 0.0)
        assertNotNull("rule 1", AlertRules.match(big, listOf(far), prefs))
        // and a small one at the same distance still is silent: the radius is a floor, not a blanket
        assertNull(AlertRules.match(ev(mag = 3.0, depth = 10.0), listOf(far), prefs))
    }

    @Test fun the_hazard_reach_table_is_the_specs() {
        val p = Place("p", "P", 0.0, 0.0, 50)
        assertEquals(1000.0, Geo.reachKm(p, ev(kind = "tsunami")), 0.0)
        assertEquals(300.0, Geo.reachKm(p, ev(kind = "volcano")), 0.0)
        assertEquals(500.0, Geo.reachKm(p, ev(kind = "cyclone")), 0.0)
        assertEquals(30.0, Geo.reachKm(p, ev(kind = "avalanche")), 0.0)
        // every other kind: the owner's radius alone decides
        assertEquals(50.0, Geo.reachKm(p, ev(kind = "flood")), 0.0)
        assertEquals(50.0, Geo.reachKm(p, ev(kind = "heat")), 0.0)
        // the owner's radius is a FLOOR, never a ceiling, and never a shrink
        assertEquals(600.0, Geo.reachKm(Place("q", "Q", 0.0, 0.0, 600), ev(kind = "volcano")), 0.0)
        // An M8 that GAINS a tsunami flag keeps the WIDER of the two rules, never 1000. A reach that
        // narrows when a hazard gets worse is never right. KNOWN DIVERGENCE: the spec's table reads
        // "tsunami, or any event with tsunami: true -> 1000" and the agent returns 1000 first
        // (proximity.py:147), so for an M7.6+ quake with a tsunami flag the agent reaches 1000 km and
        // this app 2000. The difference only ever tells MORE people, and it is reported for the owner
        // to settle across the four surfaces -- if the spec stands, this line is what must change.
        assertEquals(2000.0, Geo.reachKm(p, ev(mag = 8.0, depth = 10.0, tsunami = true)), 0.0)
        // A SUBMARINE landslide that generates a wave: the tsunami flag lifts the CEILING as well
        // as the floor, or min(max(50, 1000), 60) clips the wave back to 60 km and it reaches
        // nobody. Amendment 3's principle applies to both bounds or to neither. The server
        // publishes this as `tsunami_flag_lifts_the_ceiling: true`.
        assertEquals(1000.0, Geo.reachKm(p, ev(kind = "landslide", tsunami = true)), 0.0)
        // and without the flag it is still a slope, not a region
        assertEquals(60.0, Geo.reachKm(Place("r", "R", 0.0, 0.0, 1000), ev(kind = "landslide")), 0.0)
        // below that magnitude the two agree, because 1000 is then the wider of the two
        assertEquals(1000.0, Geo.reachKm(p, ev(mag = 6.0, depth = 10.0, tsunami = true)), 0.0)
    }

    // ------------------------------------------------------------------ rule 2: bbox

    @Test fun a_box_is_an_area_and_it_wins_over_the_point_it_is_centred_on() {
        val boxed = Fixtures.areaEvents.events.filter { it.boxOf != null }
        assertEquals("production sent 30 of 300 with a bbox on 2026-12-20", 30, boxed.size)
        // every one of them parses to four degrees, south <= north
        boxed.forEach { e ->
            val b = e.boxOf!!
            assertEquals(4, b.size)
            assertTrue(e.id, b[1] <= b[3])
            assertTrue(e.hasArea)
        }
        // a place at a corner of the box: 0 km by the box, far by the centre point
        val wide = boxed.maxByOrNull { it.boxOf!![3] - it.boxOf!![1] }!!
        val b = wide.boxOf!!
        val corner = Place("c", "Corner", b[1] + 0.01, b[0] + 0.01, 50)
        assertEquals(0.0, Geo.distanceKm(corner, wide)!!, 2.0)
        val toCentre = Geo.distanceKm(corner.lat, corner.lon, wide.lat!!, wide.lon!!)
        assertTrue("the centre point is $toCentre km away", toCentre > 50.0)
    }

    @Test fun the_box_distance_wraps_the_antimeridian() {
        // a box across 180 (west > east), as sources/geometry.py and proximity.py:37-54 define it
        val box = listOf(179.0, -20.0, -179.0, -18.0)
        assertEquals(0.0, Geo.distanceToBoxKm(-19.0, 179.5, box), 0.001)
        assertEquals("just past the date line is INSIDE", 0.0, Geo.distanceToBoxKm(-19.0, -179.5, box), 0.001)
        // naive clamping would have put this one thousands of km away
        assertTrue(Geo.distanceToBoxKm(-19.0, 170.0, box) in 900.0..1000.0)
        // inside an ordinary box is 0, and north of it is the gap to its edge
        val plain = listOf(0.0, 0.0, 10.0, 10.0)
        assertEquals(0.0, Geo.distanceToBoxKm(5.0, 5.0, plain), 0.001)
        assertEquals(111.0, Geo.distanceToBoxKm(11.0, 5.0, plain), 2.0)
    }

    @Test fun an_unreadable_box_costs_the_box_and_never_the_event() {
        fun parse(json: String) = SosJson.decodeFromString(SosEvent.serializer(), json)
        val base = """{"id":"x","time":"2026-12-20T00:00:00Z","lat":1.0,"lon":2.0"""
        assertNull(parse("""$base,"bbox":[1,2,3]}""").boxOf)
        assertNull(parse("""$base,"bbox":"1,2,3,4"}""").boxOf)
        assertNull(parse("""$base,"bbox":[1,2,3,"x"]}""").boxOf)
        assertNull("inverted latitudes", parse("""$base,"bbox":[0,10,5,0]}""").boxOf)
        assertNull(parse("""$base,"bbox":null}""").boxOf)
        assertEquals(listOf(0.0, 1.0, 2.0, 3.0), parse("""$base,"bbox":[0,1,2,3]}""").boxOf)
        // and the event itself still reads, whatever the box said
        assertEquals("x", parse("""$base,"bbox":[1,2,3]}""").id)
    }

    @Test fun the_alarm_and_the_live_list_answer_near_you_the_same_way() {
        // A box with NO centre point: the server does not send one today (30 of 30 boxed events on
        // 2026-12-20 carry a point too), but the alarm reads the box and the Live list used to read
        // the point alone -- so the day one arrives, the alarm would have named an event the list hid.
        val boxOnly = SosJson.decodeFromString(
            SosEvent.serializer(),
            """{"id":"area:1","kind":"storm","severity":"severe","country_code":"JP",
               "time":"${iso(now - 300_000L)}","bbox":[139.0,35.0,140.5,36.5]}""",
        )
        assertFalse("no centre point at all", boxOnly.hasPosition)
        assertTrue(boxOnly.hasArea)
        assertEquals(0.0, Geo.distanceKm(home, boxOnly)!!, 1.0)
        assertNotNull("the alarm says it concerns the owner", AlertRules.match(boxOnly, listOf(home), prefs))
        assertTrue("and so does the list", co.soclose.sosforge.feature.common.NearMe.isNear(boxOnly, listOf(home)))
        // a box far from every place is near to neither of them
        val far = boxOnly.copy(id = "area:2", bbox = SosJson.parseToJsonElement("[0.0,0.0,1.0,1.0]"))
        assertNull(AlertRules.match(far, listOf(home), prefs))
        assertFalse(co.soclose.sosforge.feature.common.NearMe.isNear(far, listOf(home)))
    }

    // ------------------------------------------------------------------ rule 3: per-kind floors

    @Test fun each_kind_has_its_own_floor_and_the_owners_floor_only_raises_it() {
        // moderate: both kill people a few hundred metres from safety
        assertEquals(Severity.MODERATE, AlertRules.floorFor(ev(kind = "landslide"), prefs))
        assertEquals(Severity.MODERATE, AlertRules.floorFor(ev(kind = "earthquake"), prefs))
        assertEquals(Severity.SEVERE, AlertRules.floorFor(ev(kind = "flood"), prefs))
        assertEquals(Severity.SEVERE, AlertRules.floorFor(ev(kind = "storm"), prefs))
        assertEquals(Severity.EXTREME, AlertRules.floorFor(ev(kind = "drought"), prefs))
        // a backend kind this build's enum folds into OTHER keeps its OWN floor, not OTHER's
        assertEquals(Severity.EXTREME, AlertRules.floorFor(ev(kind = "cold"), prefs))
        assertEquals(Severity.EXTREME, AlertRules.floorFor(ev(kind = "air_quality"), prefs))
        // a kind invented after this build: severe, as for `other`
        assertEquals(Severity.SEVERE, AlertRules.floorFor(ev(kind = "meteor"), prefs))
        // the owner may RAISE it, never lower it
        val strict = AlertPrefs(minSeverity = Severity.EXTREME.key)
        assertEquals(Severity.EXTREME, AlertRules.floorFor(ev(kind = "earthquake"), strict))
        assertEquals(Severity.MODERATE, AlertRules.floorFor(ev(kind = "earthquake"), AlertPrefs(minSeverity = Severity.INFO.key)))
    }

    @Test fun the_per_kind_floor_is_what_it_costs_on_real_traffic() {
        // The measurement the spec demands, on the verbatim production excerpt. The number is big:
        // the floor silences every MODERATE storm, flood and volcano notice, which is 79 % of what a
        // moderate global floor let through on 2026-12-20.
        val serverNow = co.soclose.sosforge.core.net.Iso.ms(Fixtures.areaEvents.serverTime)!!
        val news = Fixtures.areaEvents.events.filter { AlertRules.isNews(it, serverNow) }
        val oldWay = news.filter { e ->
            (e.kind in prefs.kinds || (e.tsunami && "tsunami" in prefs.kinds)) && AlertRules.rankOf(e) >= prefs.floor.rank
        }
        val newWay = news.filter { AlertRules.passesPrefs(it, prefs) }
        val lost = oldWay - newWay.toSet()
        println("per-kind floor on the 2026-12-20 excerpt: ${oldWay.size} -> ${newWay.size}, lost ${lost.size}")
        lost.groupBy { it.kind to it.severity }.forEach { (k, v) -> println("  lost ${v.size} x $k") }
        assertEquals("39 of the 42 captured events are still news", 39, news.size)
        assertEquals("a single moderate floor let 34 through", 34, oldWay.size)
        assertEquals("the per-kind table lets 15 through", 15, newWay.size)
        assertTrue("nothing is GAINED by a floor", (newWay - oldWay.toSet()).isEmpty())
        // every single thing it drops is a moderate of a kind the table floors at severe
        assertTrue(lost.all { it.severityOf.rank <= Severity.MODERATE.rank })
        assertTrue(lost.none { it.kind == "earthquake" || it.kind == "tsunami" || it.tsunami })
    }

    // ------------------------------------------------------------------ rule 7: tsunami promotion

    @Test fun an_already_extreme_quake_that_gains_its_tsunami_flag_rings() {
        val l = Ledger().also { it.onChanges(emptyList(), ctx(), fullRead = true) }
        val x = ev(sev = "extreme")
        val first = l.onChanges(listOf(up(x)), ctx(), fullRead = false)
        assertTrue((first.single() as Effect.Show).alert)
        // 0.1.3: rank 4 against rank 4, so `rank > entry.severity` was false and the one line that
        // says "go to high ground" arrived as a SILENT tray update
        val withWave = x.copy(revision = 2, tsunami = true)
        val second = l.onChanges(listOf(up(withWave)), ctx(), fullRead = false)
        assertTrue("rule 7's half rung", (second.single() as Effect.Show).alert)
        // and it does not ring a third time for the same thing
        assertFalse((l.onChanges(listOf(up(withWave.copy(revision = 3))), ctx(), fullRead = false).single() as Effect.Show).alert)
    }

    @Test fun the_promoted_rank_is_the_specs_half_rung_and_an_old_ledger_reads_right() {
        assertEquals(4.0, AlertRules.promotedRank(ev(sev = "extreme")), 0.0)
        assertEquals(4.5, AlertRules.promotedRank(ev(sev = "extreme", tsunami = true)), 0.0)
        assertEquals(3.0, AlertRules.promotedRank(ev(sev = "severe")), 0.0)
        // an entry written by 0.1.2 has no flag: it rang WITHOUT one, which is what `false` says.
        // Reading it as 4.0 is what keeps an upgrade from re-ringing every posted alert at once.
        val old = Entry("k", "e", 1, Level.EXTREME, Entry.State.POSTED, 100, 0L, "Home", severity = 4)
        assertFalse(old.tsunamiRung)
        assertEquals(4.0, AlertRules.promotedRank(old), 0.0)
        assertEquals(4.5, AlertRules.promotedRank(old.copy(tsunamiRung = true)), 0.0)
    }

    @Test fun a_fall_and_a_climb_back_to_a_rank_already_announced_never_rings_twice() {
        val l = Ledger().also { it.onChanges(emptyList(), ctx(), fullRead = true) }
        l.onChanges(listOf(up(ev(sev = "extreme", tsunami = true))), ctx(), fullRead = false)
        val down = ev(sev = "severe", tsunami = true, revision = 2)
        assertFalse((l.onChanges(listOf(up(down)), ctx(), fullRead = false).single() as Effect.Show).alert)
        val back = ev(sev = "extreme", tsunami = true, revision = 3)
        assertFalse((l.onChanges(listOf(up(back)), ctx(), fullRead = false).single() as Effect.Show).alert)
    }

    // ------------------------------------------------------------------ rule 10: the quiet-hours hole

    @Test fun an_escalation_silenced_by_quiet_hours_is_HELD_so_the_morning_still_tells_the_owner() {
        val entry = Entry("k", "test:1", 1, Level.DIGEST, Entry.State.POSTED, 100, 0L, "Home", severity = Severity.MODERATE.rank)
        val risen = ev(sev = "severe", revision = 2)
        val m = AlertRules.match(risen, listOf(home), prefs)!!
        val d = AlertRules.decide(entry, risen, m, now, Signal.NONE, quiet = true, retired = false, seen = null, history = false)
        // 0.1.3 posted it silently and left it POSTED, so `release()` never looked at it again and
        // the owner was NEVER told when the night ended
        assertTrue(d is Decision.Post && !d.alert && d.hold)
        val l = Ledger().also { it.onChanges(emptyList(), ctx(), fullRead = true) }
        l.onChanges(listOf(up(ev(sev = "moderate"))), ctx(), fullRead = false)
        l.onChanges(listOf(up(risen)), ctx(quiet = true), fullRead = false)
        assertEquals("held, not swallowed", 1, l.heldCount)
        val released = l.release(ctx(quiet = false)) { risen }
        assertEquals(1, released.size)
        assertTrue((released.single() as Effect.Show).alert)
        assertEquals(Entry.State.POSTED, l.state.entries["test:1"]!!.state)
    }

    @Test fun an_extreme_escalation_at_three_in_the_morning_still_rings_at_once() {
        val entry = Entry("k", "test:1", 1, Level.SEVERE, Entry.State.POSTED, 100, 0L, "Home", severity = Severity.SEVERE.rank)
        val x = ev(sev = "extreme", revision = 2)
        val d = AlertRules.decide(entry, x, AlertRules.match(x, listOf(home), prefs)!!, now, Signal.NONE, quiet = true, retired = false, seen = null, history = false)
        assertTrue(d is Decision.Post && d.alert && !d.hold)
    }

    // ------------------------------------------------------------------ P0 1: the honest link state

    @Test fun a_socket_the_app_chose_not_to_open_says_so_and_never_Connecting() {
        // 0.1.3: Map and Sources both drew CONNECTING for ever while the app had decided not to
        // connect at all. With a v2 production that is the DEFAULT state of a user with no place.
        assertEquals(Link.NOT_WANTED, LinkRules.status(false, 0, 0, 10_000, false, true, wanted = false))
        assertEquals("not 'offline' either: nothing is being retried", Link.NOT_WANTED, LinkRules.status(false, 0, 0, 10_000, false, networkAvailable = false, wanted = false))
        assertEquals(Link.NOT_WANTED, LinkRules.status(false, 0, 0, 10_000, true, true, busy = true, wanted = false))
        // the default is unchanged, so every other caller reads as before
        assertEquals(Link.CONNECTING, LinkRules.status(false, 0, 0, 10_000, false, true))
        // a socket that is actually live is live, whatever anyone wants
        assertEquals(Link.LIVE, LinkRules.status(true, 10_000, 9_000, 12_000, true, true, wanted = false))
    }

    // ------------------------------------------------------------------ P1 9: a refusal that expires

    @Test fun one_transient_refusal_no_longer_degrades_the_socket_for_the_process_lifetime() {
        val s = SocketState(refused = "1008: bad_scope", refusedAt = 1_000_000L)
        assertTrue(s.refusedActive(1_000_000L))
        assertTrue(s.refusedActive(1_000_000L + SocketState.REFUSE_COOLDOWN_MS - 1))
        assertFalse("it expires", s.refusedActive(1_000_000L + SocketState.REFUSE_COOLDOWN_MS))
        assertFalse(SocketState().refusedActive(9_999_999L))
        // a snapshot on a socket that CARRIED the options is the server accepting them
        assertTrue(LiveClient.optionsInQuery("zones=1,2,300&min_severity=minor&kinds=flood"))
        assertTrue(LiveClient.optionsInQuery("zones=1,2,300&tick=lite"))
        assertTrue(LiveClient.optionsInQuery("zones=1,2,300&chunks=1"))
        assertFalse("zones alone is what we never drop", LiveClient.optionsInQuery("zones=1,2,300"))
        assertFalse(LiveClient.optionsInQuery(""))
    }

    // ------------------------------------------------------------------ P0 3: the real source health

    @Test fun the_server_names_every_source_and_says_which_half_is_dead() {
        val ss = Fixtures.sourcesV2.sources
        assertEquals(33, ss.size)
        // the app's own table had 29 entries for 33 sources: these five rendered as raw lowercase keys
        val missing = listOf("imo", "imo-volcano", "jma-volcano", "ncs", "usdm")
        missing.forEach { n ->
            val s = ss.first { it.name == n }
            assertNull("the fallback table never knew it", co.soclose.sosforge.core.Words.SOURCE_LABEL[n])
            assertFalse("but the SERVER names it", s.label.isNullOrBlank())
        }
        assertTrue("every source carries a label", ss.all { !it.label.isNullOrBlank() })
        // the three states, and the freshness triple `last_ok` alone cannot stand in for
        assertTrue(ss.all { it.up == (it.connected && !it.degraded) })
        assertEquals(listOf("phivolcs"), ss.filter { !it.connected }.map { it.name })
        assertTrue("a source can answer every poll and deliver nothing", ss.any { it.lastOk != null && it.lastEventAt == null })
        assertTrue(ss.any { it.newestEventTime != null })
        assertTrue(ss.any { it.lastDeliveryAt != null })
    }

    @Test fun a_degraded_source_is_amber_and_names_its_failing_feeds() {
        // production had none degraded at the moment of the capture, so the shape is asserted on a
        // payload written to the backend's own contract (sources/base.py SourceHealth.snapshot)
        val one = SosJson.decodeFromString(
            co.soclose.sosforge.core.net.SourcesReply.serializer(),
            """{"server_time":"2026-12-20T00:50:00Z","sources":[{"name":"tsunami","label":"NOAA tsunami",
               "connected":true,"degraded":true,"failed_feeds":[{"feed":"PAAQ","error":"TimeoutError: "}],
               "last_ok":"2026-12-20T00:49:00Z","last_error":"PAAQ: TimeoutError: ","events_seen":4,"errors":2}]}""",
        ).sources.single()
        assertTrue(one.connected)
        assertTrue(one.degraded)
        assertFalse("CLAUDE.md: never plain green", one.up)
        assertEquals(listOf("PAAQ"), one.failedNames)
        // a server that predates these fields keeps working, and is never called degraded by accident
        val old = Fixtures.sources.sources.first()
        assertFalse(old.degraded)
        assertTrue(old.failedFeeds.isEmpty())
        assertNull(old.label)
    }

    // ------------------------------------------------------------------ P2: the data that already arrives

    @Test fun details_are_read_tolerantly_and_an_unknown_key_is_shown_not_dropped() {
        // production does NOT serve `details` yet (0 of 300 events on 2026-12-20): this is the shape
        // backend/app/models/event.py declares, so an older server and a newer one both work
        val e = SosJson.decodeFromString(
            SosEvent.serializer(),
            """{"id":"x","time":"2026-12-20T00:00:00Z","details":{"population_exposed":124000,
               "max_wind_gust":"60 mph","cap_severity":"Severe","response_types":["Shelter","Avoid"],
               "probabilities":[{"magnitude":5,"probability":0.12},{"magnitude":6,"probability":0.01}],
               "event_motion":{"dir":"NNE","speed_kt":12},"something_new_in_2027":"kept",
               "nothing":null,"too_deep":{"a":{"b":1}}}}""",
        )
        val lines = Details.read(e.details).associateBy { it.key }
        assertEquals("124000", lines["population_exposed"]!!.value)
        assertEquals("60 mph", lines["max_wind_gust"]!!.value)
        assertEquals("Shelter, Avoid", lines["response_types"]!!.value)
        assertEquals(2, lines["probabilities"]!!.rows.size)
        assertEquals("dir: NNE · speed_kt: 12", lines["event_motion"]!!.value)
        assertTrue("an unknown key is kept", "something_new_in_2027" in lines)
        assertFalse("a null is absent, never the text 'null'", "nothing" in lines)
        assertFalse("deeper than one level is skipped, never guessed at", "too_deep" in lines)
        // nothing here ever throws, whatever arrives
        assertTrue(Details.read(null).isEmpty())
        assertTrue(Details.read(SosJson.parseToJsonElement("[1,2,3]")).isEmpty())
        assertTrue(Details.read(SosJson.parseToJsonElement("\"a string\"")).isEmpty())
    }

    @Test fun the_alert_field_is_only_a_PAGER_level_when_it_IS_one() {
        // MEASURED on production 2026-12-20: not one of 300 events carried a PAGER colour, and the
        // field held each source's own word instead. Calling those "PAGER level" on screen would be
        // this product saying something no agency said.
        val words = Fixtures.areaEvents.events.mapNotNull { it.alert }.toSet()
        assertTrue(words.isNotEmpty())
        assertTrue("none of $words is a PAGER colour", words.none { it.lowercase() in setOf("green", "yellow", "orange", "red") })
    }

    @Test fun a_country_named_without_a_code_is_no_longer_lost() {
        val e = SosJson.decodeFromString(SosEvent.serializer(), """{"id":"x","time":"2026-12-20T00:00:00Z","country":"Tajikistan"}""")
        assertNull(e.countryCode)
        assertEquals("Tajikistan", e.countryName)
        assertNull(SosJson.decodeFromString(SosEvent.serializer(), """{"id":"x","time":"2026-12-20T00:00:00Z","country":"  "}""").countryName)
    }

    // ------------------------------------------------------------------ P2 17: the place report

    @Test fun the_place_report_is_read_whole_and_keeps_the_backends_own_honesty() {
        val r = Fixtures.placeReport
        assertEquals(22, r.blocks.size)
        assertFalse("a cold read is never presented as the whole picture", r.complete)
        assertEquals(5.0, r.retryAfterS!!, 0.0)
        assertEquals(21, r.okCount)
        // every block id this build has words for, plus any the server adds later, in reading order
        val ordered = r.ordered().map { it.first }
        assertEquals(co.soclose.sosforge.core.net.PlaceReport.BLOCK_ORDER, ordered)
        // a block that could not be fetched carries the reason, in the language we asked for
        val bad = r.blocks.values.first { !it.ok }
        assertFalse(bad.ok)
        assertEquals("sea.buoy", r.blocks.entries.first { !it.value.ok }.key)
        assertEquals("no_station", bad.error?.code)
        assertNull("a value is never shown for a block that has none", bad.data)
        // a reading past its own max_age_s says so rather than passing for current
        assertEquals(listOf("history.cyclones"), r.blocks.filterValues { it.stale }.keys.toList())
        // and every ok block names its source and its licence
        r.blocks.values.filter { it.ok }.forEach { b ->
            assertFalse(b.source?.name.isNullOrBlank())
            assertNotNull(b.asOfMs)
        }
    }

    @Test fun a_place_report_this_build_has_never_seen_still_reads() {
        val r = SosJson.decodeFromString(
            co.soclose.sosforge.core.net.PlaceReport.serializer(),
            """{"api":3,"server_time":"2027-01-01T00:00:00Z","complete":true,
               "blocks":{"something.new":{"status":"ok","as_of":"2027-01-01T00:00:00Z","data":{"x":1}}}}""",
        )
        assertTrue(r.complete)
        assertNull(r.retryAfterS)
        assertEquals(1, r.blocks.size)
        val b = r.blocks["something.new"]!!
        assertTrue(b.ok)
        assertEquals("1", b.lines.single().value)
        assertEquals(listOf("something.new"), r.ordered().map { it.first })
    }

    /** A live message (never a snapshot: a snapshot's first read is history, which is its own rule). */
    private fun up(e: SosEvent) = FeedChange.Upserted(e, null, fromSnapshot = false, breaking = false)

    private fun ctx(quiet: Boolean = false) = AlertContext(listOf(home), prefs, now, now, quiet)

    @Test fun the_floor_is_measured_against_the_issuers_own_tier() {
        // A Meteoalarm ORANGE warning: the issuer calls it a warning, the server's CAP rule
        // demotes a forecast one rung and we store `moderate`. The storm floor is SEVERE, so
        // without the issuer's tier not one orange European warning could make a sound.
        // Measured on the live feed 2026-12-20: 127 of the 167 events the flat floor silenced
        // were their issuer's own warning tier.
        val prefs = AlertPrefs(kinds = setOf("storm"), minSeverity = Severity.INFO.key)
        val orange = ev(kind = "storm", sev = "moderate").copy(officialTier = "severe")
        val advisory = ev(kind = "storm", sev = "moderate").copy(officialTier = "minor")
        val plain = ev(kind = "storm", sev = "moderate")
        assertTrue("an orange warning must alarm", AlertRules.passesPrefs(orange, prefs))
        // and the noise the floor exists for stays out: the NWS calls an advisory an advisory
        assertFalse("an advisory must not", AlertRules.passesPrefs(advisory, prefs))
        assertFalse("no tier: our own severity decides, as before", AlertRules.passesPrefs(plain, prefs))
    }
}
