package co.soclose.sosforge.core.geo

import co.soclose.sosforge.core.net.SosEvent
import kotlinx.serialization.Serializable
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * A place the owner watches. It lives on THIS device only: it is sent to the server solely as a zone
 * of a scoped socket or poll (lane B), and never stored there.
 */
@Serializable
data class Place(
    val id: String,
    val name: String,
    val lat: Double,
    val lon: Double,
    val radiusKm: Int = DEFAULT_RADIUS_KM,
    /** "here" (the phone's position, once) or "search" (a geocoded name). */
    val origin: String = "search",
    /** ISO alpha-2 of the place's country, when known (geocoder): what positionless warnings match on. */
    val countryCode: String? = null,
    /**
     * Country-wide warnings: events WITHOUT a position (Meteoalarm, most of them) matched by country,
     * severe and above only. Explicit and per place, with its live count next to the switch (lesson 24:
     * "same country" rang 63 times a day for Los Angeles; a country the size of Greece is another story).
     */
    val countryWide: Boolean = true,
) {
    val valid: Boolean get() = lat in -90.0..90.0 && lon in -180.0..180.0 && radiusKm in MIN_RADIUS_KM..MAX_RADIUS_KM

    companion object {
        const val DEFAULT_RADIUS_KM = 300
        const val MIN_RADIUS_KM = 10
        // the server's own bound on a zone (backend/app/scope.py MAX_RADIUS_KM)
        const val MAX_RADIUS_KM = 2000
        /** The radii the owner picks from: a valley, a city, a region, a country, a sea. */
        val RADII = listOf(50, 100, 300, 600, 1000)
        /** At most this many places: the server takes ten zones per socket. */
        const val MAX_PLACES = 10
    }
}

object Geo {
    private const val EARTH_RADIUS_KM = 6371.0088

    /** Great-circle distance, the same formula as backend/app/scope.py and frontend/src/arrival.ts. */
    fun distanceKm(aLat: Double, aLon: Double, bLat: Double, bLon: Double): Double {
        val dLat = Math.toRadians(bLat - aLat)
        val dLon = Math.toRadians(bLon - aLon)
        val p1 = Math.toRadians(aLat)
        val p2 = Math.toRadians(bLat)
        val h = sin(dLat / 2) * sin(dLat / 2) + cos(p1) * cos(p2) * sin(dLon / 2) * sin(dLon / 2)
        return 2 * EARTH_RADIUS_KM * asin(min(1.0, sqrt(h)))
    }

    /**
     * How far the event is from the place, or null when it says nowhere (rule 2 of
     * tasks/spec-alert-rules-round3.md). An event may carry a BOX instead of, or as well as, a point:
     * the box is the warned area, the point only its centre, so **the box wins**. Positionless events
     * (most of Meteoalarm, most of the WMO aggregate) are null here and matched by country (rule 4).
     */
    fun distanceKm(place: Place, event: SosEvent): Double? {
        event.boxOf?.let { return distanceToBoxKm(place.lat, place.lon, it) }
        return if (!event.hasPosition) null else distanceKm(place.lat, place.lon, event.lat!!, event.lon!!)
    }

    /** Is [lon] inside the span [west]..[east]? `west > east` means the box crosses the antimeridian. */
    private fun lonWithin(lon: Double, west: Double, east: Double): Boolean =
        if (west <= east) lon in west..east else lon >= west || lon <= east

    private fun lonGap(a: Double, b: Double): Double {
        val d = ((a - b + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
        return kotlin.math.abs(d)
    }

    /**
     * Great-circle distance from a point to the nearest point of an area's box
     * `[west, south, east, north]`, 0 inside it. A port of the agent's `proximity.distance_to_box_km`
     * (agent/sosforge_agent/proximity.py:37-54), which is itself the server's `Zone.touches` rule, so
     * the four surfaces agree on what an area warning reaches. The antimeridian is handled: a Whakaari
     * plume written with lon 180.3 took a source down for 15.6 h once, and a box clamped naively puts
     * the Bering Sea south-east of Greenland.
     */
    fun distanceToBoxKm(lat: Double, lon: Double, bbox: List<Double>): Double {
        val (west, south, east, north) = bbox
        val nearLat = lat.coerceIn(min(south, north), maxOf(south, north))
        val nearLon = if (lonWithin(lon, west, east)) lon else if (lonGap(lon, west) <= lonGap(lon, east)) west else east
        return distanceKm(lat, lon, nearLat, nearLon)
    }

    /**
     * How far an event reaches a place, in km (rule 1 of tasks/spec-alert-rules-round3.md):
     *
     *     reach_km = max(place.radius_km, hazard_reach_km(event))
     *
     * The owner's radius is a FLOOR, never a ceiling: a hazard that reaches further than they asked
     * for still concerns them. Until 0.1.3 this was the flat radius with one tsunami exception, so a
     * **M7.8 at 500 km rang the laptop and the browser and was silent on the phone** -- the phone being
     * the device in the pocket. That was the single largest miss in the product.
     */
    fun reachKm(place: Place, event: SosEvent): Double =
        min(maxOf(place.radiusKm.toDouble(), hazardReachKm(event)), reachCeilingKm(event))

    /**
     * The furthest this hazard can reach, whatever the owner asked for. A CEILING, the mirror of
     * [hazardReachKm]'s floor, and for almost every kind there is none.
     *
     * Why it exists: the owner's radius is an expression of INTEREST, and an interest cannot extend
     * a FACT. With the floor alone, someone on the 300 km default could never be given an avalanche
     * reach of 30 km -- `max(300, 30)` is 300 -- so an avalanche bulletin in the next country rang a
     * phone in the small hours. Being in the next valley is being somewhere else, and no setting
     * makes a slope's snow reach three hundred kilometres.
     *
     * Only the hazards that are genuinely LOCAL get one. Everything else is left unbounded on
     * purpose: raising a floor for flood or heat would WIDEN what alarms for someone who explicitly
     * asked for less, and no measurement supports doing that.
     */
    fun reachCeilingKm(e: SosEvent): Double {
        // A tsunami flag lifts the ceiling as well as the floor. A SUBMARINE
        // landslide that generates a wave is precisely the case where clipping
        // a landslide back to 60 km is wrong, and amendment 3's principle --
        // a tsunami flag only ever widens -- applies to both bounds or to
        // neither. Without this, min(max(50, 1000), 60) is 60 and the wave
        // reaches nobody.
        if (e.tsunami) return Double.POSITIVE_INFINITY
        return ceilingForKind(e)
    }

    private fun ceilingForKind(e: SosEvent): Double = when (e.kindOf) {
        co.soclose.sosforge.core.net.Kind.AVALANCHE -> AVALANCHE_REACH_KM
        co.soclose.sosforge.core.net.Kind.LANDSLIDE -> LANDSLIDE_CEILING_KM
        else -> Double.POSITIVE_INFINITY
    }

    /**
     * How far this hazard reaches by its own nature, whatever the owner asked for. The spec's table.
     *
     * A tsunami flag is taken as the MAXIMUM of the two rules rather than as a row that replaces the
     * kind's: an M8 that gains a tsunami flag must not see its reach shrink from 2000 km to 1000 km.
     * A reach that narrows when a hazard gets worse is never right.
     */
    fun hazardReachKm(e: SosEvent): Double {
        val byKind = when (e.kindOf) {
            co.soclose.sosforge.core.net.Kind.EARTHQUAKE -> feltRadiusKm(e.magnitude, e.depthKm)
            co.soclose.sosforge.core.net.Kind.TSUNAMI -> TSUNAMI_REACH_KM
            co.soclose.sosforge.core.net.Kind.VOLCANO -> VOLCANO_REACH_KM
            co.soclose.sosforge.core.net.Kind.CYCLONE -> CYCLONE_REACH_KM
            co.soclose.sosforge.core.net.Kind.AVALANCHE -> AVALANCHE_REACH_KM
            // every other kind: the place radius alone decides
            else -> 0.0
        }
        return if (e.tsunami) maxOf(byKind, TSUNAMI_REACH_KM) else byKind
    }

    /**
     * How far an earthquake of magnitude [m] at depth [depthKm] is felt, in km. The desktop agent's
     * formula, chosen over the web's `10 ** (0.55M - 0.6)` because it is continuous (no M<4 special
     * case) and carries a DEPTH term the web lacks: a deep quake is felt far wider than a shallow one
     * of the same magnitude. M4 -> 68 km, M4.5 -> 109, M5 -> 176, M6 -> 457, M7 -> 1188, M7.5 -> 1904,
     * M8+ -> 2000 (the cap; an M8+ is felt beyond the web's 1500).
     *
     * No magnitude is 0, never a guess: a reach invented from nothing would widen every unlabelled
     * event into a continental alarm.
     */
    fun feltRadiusKm(m: Double?, depthKm: Double?): Double {
        if (m == null) return 0.0
        // The exponent is clamped at 0, exactly as the agent clamps it
        // (proximity.py:137, `max(magnitude - FELT_PIVOT_MAGNITUDE, 0.0)`): below the pivot the curve
        // stops at the 10 km base instead of collapsing towards zero. Not theoretical -- IMO Iceland
        // publishes NEGATIVE magnitudes with six decimals (CLAUDE.md), and without the clamp an M-0.5
        // reached 0.9 km here against the agent's 10 km, which is the four surfaces disagreeing.
        var r = 10.0 * Math.pow(2.6, maxOf(m - 2.0, 0.0))
        if (depthKm != null && depthKm > DEEP_KM) r *= DEEP_FACTOR
        return min(r, MAX_FELT_KM)
    }

    /**
     * The radius to ASK the server for, so its zone filter never drops what [reachKm] would keep.
     *
     * [everything] is the FOREGROUND socket, which asks for no severity floor at all: there the zones
     * stay close to what the owner chose (plus the tsunami basin), because the screens show the zone
     * and a 2000 km unfiltered zone is a feed no phone should fetch. The world and the severe events
     * elsewhere arrive over REST on that path, so nothing is hidden.
     *
     * A FILTERED socket (the background Watch: `min_severity` is set) widens to [QUAKE_SCOPE_KM] when
     * earthquakes are watched, because rule 1's reach runs to 2000 km and a severe quake is rare:
     * the filter, not the radius, is what keeps that feed small.
     */
    fun scopeRadiusKm(place: Place, tsunamiWatched: Boolean, quakesWatched: Boolean = false, everything: Boolean = false): Int {
        var r = place.radiusKm.toDouble()
        if (tsunamiWatched) r = maxOf(r, TSUNAMI_REACH_KM)
        if (quakesWatched && !everything) r = maxOf(r, QUAKE_SCOPE_KM)
        return min(r, Place.MAX_RADIUS_KM.toDouble()).toInt()
    }

    // A slope, not a region. The ceiling, not a floor: see [reachCeilingKm].
    const val LANDSLIDE_CEILING_KM = 60.0
    const val TSUNAMI_REACH_KM = 1000.0
    const val VOLCANO_REACH_KM = 300.0
    const val CYCLONE_REACH_KM = 500.0

    /** A valley at a time: being in the next valley is being somewhere else (the web's figure and reason). */
    const val AVALANCHE_REACH_KM = 30.0

    /** The cap on [feltRadiusKm]. */
    const val MAX_FELT_KM = 2000.0
    const val DEEP_KM = 70.0
    const val DEEP_FACTOR = 1.4

    /** What a FILTERED socket asks for when earthquakes are watched (the server's own zone cap). */
    const val QUAKE_SCOPE_KM = 2000.0

    fun isTsunami(e: SosEvent): Boolean = e.tsunami || e.kind == "tsunami"

    /** A point of the circle around a place, for drawing its radius on the map (a polygon ring). */
    fun circle(lat: Double, lon: Double, radiusKm: Double, steps: Int = 72): List<Pair<Double, Double>> {
        val d = radiusKm / EARTH_RADIUS_KM
        val la = Math.toRadians(lat)
        val lo = Math.toRadians(lon)
        return (0..steps).map { i ->
            val brg = 2 * Math.PI * i / steps
            val lat2 = asin(sin(la) * cos(d) + cos(la) * sin(d) * cos(brg))
            val lon2 = lo + kotlin.math.atan2(sin(brg) * sin(d) * cos(la), cos(d) - sin(la) * sin(lat2))
            var lonDeg = Math.toDegrees(lon2)
            if (lonDeg > 180) lonDeg -= 360
            if (lonDeg < -180) lonDeg += 360
            Math.toDegrees(lat2) to lonDeg
        }
    }
}
