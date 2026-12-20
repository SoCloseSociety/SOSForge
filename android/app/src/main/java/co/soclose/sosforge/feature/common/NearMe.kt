package co.soclose.sosforge.feature.common

import co.soclose.sosforge.LiveUrl
import co.soclose.sosforge.core.Here
import co.soclose.sosforge.core.alert.AlertRules
import co.soclose.sosforge.core.feed.isEnded
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.geo.Place
import co.soclose.sosforge.core.net.Severity
import co.soclose.sosforge.core.net.SosEvent

/**
 * The Live "near me" view, pure (NearMeTest). Owner, 2026-10-27: by default Live shows what is near the
 * person (their position, their places); with no position granted and no place, the world's latest.
 * And a severe event elsewhere never vanishes: its count stays on screen in the near view.
 */
object NearMe {
    /** The points "near me" is measured from: the places, plus where the person is (if granted). */
    fun points(places: List<Place>, here: Here?): List<Place> = LiveUrl.zonePlaces(places, here)

    /** The default view: near when there is anything to be near to, the world otherwise. */
    fun defaultNear(points: List<Place>): Boolean = points.isNotEmpty()

    /**
     * Somewhere (a box or a point): inside a point's reach, the box measured as the AREA it is
     * (rule 2, [Geo.distanceKm] prefers it over the centre). Nowhere: issued for a point's country
     * (that place said yes).
     *
     * [SosEvent.hasArea], not `hasPosition`: the alert engine matches on the box
     * ([AlertRules.match]), so keying this on the point alone would let an alarm name an event the
     * Live list then hides -- the alarm and the screen must answer "near you" the same way. Today
     * every boxed event production sends also carries a point (30 of 30 on 2026-12-20), so this
     * changes nothing in the field yet; it is what keeps the two from parting the day one does not.
     */
    fun isNear(e: SosEvent, points: List<Place>): Boolean =
        if (e.hasArea) points.any { p -> (Geo.distanceKm(p, e) ?: Double.MAX_VALUE) <= Geo.reachKm(p, e) }
        else e.countryCode != null && points.any { it.countryWide && it.countryCode.equals(e.countryCode, ignoreCase = true) }

    fun near(events: List<SosEvent>, points: List<Place>): List<SosEvent> = events.filter { isNear(it, points) }

    /** Severe, extreme or tsunami, still current, and NOT near: what the near view must keep counting. */
    fun elsewhereSevere(events: List<SosEvent>, points: List<Place>, serverNow: Long): List<SosEvent> =
        events.filter { !it.isEnded(serverNow) && AlertRules.rankOf(it) >= Severity.SEVERE.rank && !isNear(it, points) }
            .distinctBy { it.clusterKey }
}
