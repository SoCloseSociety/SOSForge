"""Does this event concern the person sitting at this machine, right now?

The whole value of a local agent is that it can be quiet. A tracker that
notifies on everything is a tracker whose notifications get turned off, and
then it is worth less than nothing -- it is a false sense of coverage.

So the rule here is deliberately asymmetric: err toward silence for small
things, and toward speaking for the few that could actually hurt someone.

The verdict is in three parts, and they are separate because the callers need
them separately (a revision of something already announced is judged on where
it is and how bad it is, NOT on whether it is still news):

* `refusal` -- rule 6: what never alarms, on any surface.
* `is_news` -- rule 5: a backfilled three-day-old alert is not an emergency.
* `concerns` -- rules 1 to 4: reach, areas, the per-kind floor, and the
  country rule for an alert that carries no position at all.

`should_notify` is all three, in that order.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from .alert_rules import (
    ALL_CLEAR,
    CAP_REFUSED_STATUS,
    COUNTRY_WIDE_MIN_RANK,
    DEFAULT_HAZARD_REACH_KM,
    DEFAULT_MIN_SEVERITY,
    DRILL_SOURCE,
    DRILL_TITLE_PREFIX,
    FELT_BASE_KM,
    FELT_CAP_KM,
    FELT_DEEP_FACTOR,
    FELT_DEEP_KM,
    FELT_GROWTH,
    FELT_PIVOT_MAGNITUDE,
    HAZARD_REACH_KM,
    MIN_SEVERITY,
    REACH_CEILING_KM,
    NEWS_MAX_AGE_S,
    SEVERITY_RANK,
    TSUNAMI_REACH_KM,
)

# The table's own radius (`alert_rules.json`, `area.earth_radius_km`), so
# that a distance computed here is the distance the server computes.
EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a)))


def _lon_within(lon: float, west: float, east: float) -> bool:
    if west <= east:
        return west <= lon <= east
    return lon >= west or lon <= east  # the box crosses the antimeridian


def _lon_gap(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def distance_to_box_km(lat: float, lon: float, bbox: tuple[float, ...] | list[float]) -> float:
    """Great-circle distance from a point to the nearest point of an area's box
    (west, south, east, north; `west > east` crosses the antimeridian), 0
    inside it.

    The SAME rule as the server's `Zone.touches` (backend/app/scope.py), so
    the agent and a zoned app agree on what an area warning reaches: latitude
    and longitude clamped separately, which is exact across the north and
    south edges and overstates the gap to an east or west edge far from the
    equator by a few tens of km at most -- never for a box that contains you.
    """
    west, south, east, north = (float(v) for v in bbox)
    near_lat = min(max(lat, south), north)
    if _lon_within(lon, west, east):
        near_lon = lon
    else:
        near_lon = west if _lon_gap(lon, west) <= _lon_gap(lon, east) else east
    return haversine_km(lat, lon, near_lat, near_lon)


def _box(value: object) -> tuple[float, float, float, float] | None:
    """The event's `bbox` when it is four numbers, None otherwise: a box we
    cannot read must not stop the point from being judged."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        west, south, east, north = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if not (-90 <= south <= north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
        return None
    return west, south, east, north


def epoch(value: object) -> float | None:
    """An ISO timestamp as a POSIX second, or None when it cannot be read.
    Python 3.11+ (the agent's floor) reads the trailing `Z` itself."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def felt_radius_km(magnitude: float | None, depth_km: float | None = None) -> float:
    """How far away this quake is plausibly worth telling someone about.

    A fixed radius is wrong in both directions: 100 km makes a M2.5 shout at a
    city that never felt it, and makes a M7.8 silent for the coast 300 km away
    that has minutes to act. This grows with magnitude, roughly like the felt
    area does.

    Depth matters too, in the opposite way people expect: a deep quake is felt
    over a WIDER area and less strongly. We widen the radius for depth, and
    the severity ladder upstream is what keeps a deep event from screaming.

    This is the curve the round-3 spec adopted for all four surfaces. With no
    magnitude it reaches 0 -- which is NOT silence: the owner's own radius is
    the floor (rule 1), and it is wider than the 120 km this used to invent.
    """
    if magnitude is None:
        return 0.0
    # anchored on rough felt-report distances: M3 ~ 30 km, M5 ~ 200 km,
    # M6 ~ 400 km, M7 ~ 1200 km, M8 ~ 2000 km
    radius = FELT_BASE_KM * (FELT_GROWTH ** max(magnitude - FELT_PIVOT_MAGNITUDE, 0.0))
    if depth_km is not None and depth_km > FELT_DEEP_KM:
        radius *= FELT_DEEP_FACTOR
    return min(radius, FELT_CAP_KM)


def hazard_reach_km(event: dict) -> float:
    """Rule 1: how far THIS hazard reaches, before the owner's own radius."""
    kind = str(event.get("kind") or "other")
    if kind == "earthquake":
        reach = felt_radius_km(event.get("magnitude"), event.get("depth_km"))
    else:
        row = HAZARD_REACH_KM.get(kind, DEFAULT_HAZARD_REACH_KM)
        reach = DEFAULT_HAZARD_REACH_KM if row is None else row
    # The tsunami figure is a FLOOR applied on top, never a row that replaces
    # the kind's. Returned first, it NARROWED an M7.8 carrying a tsunami flag
    # from its 2000 km felt radius to 1000 -- a reach that shrinks when the
    # hazard gets worse. The ground does not stop shaking because a wave is
    # coming too.
    if event.get("tsunami") or kind == "tsunami":
        reach = max(reach, TSUNAMI_REACH_KM)
    return reach


def reach_ceiling_km(event: dict) -> float:
    """Rule 1's other bound: how far this hazard reaches AT MOST.

    The owner's radius is a statement of interest and an interest cannot
    extend a fact. Without a ceiling, `max(place_radius, hazard_reach)` means
    a reader on the 300 km default can never be given the avalanche row's
    30 km, so an avalanche bulletin in the next country rings at 03:00. Being
    in the next valley is being somewhere else.

    Only the genuinely local hazards have one. Everything else is unbounded on
    purpose: inventing a ceiling for flood or heat would SHRINK what a reader
    explicitly asked for.

    A tsunami flag lifts it, exactly as it lifts the floor: a submarine
    landslide that generates a wave is the case where clipping a landslide
    back to 60 km is wrong, and amendment 3 applies to both bounds or neither.
    """
    if event.get("tsunami"):
        return math.inf
    kind = str(event.get("kind") or "other")
    ceiling = REACH_CEILING_KM.get(kind)
    return math.inf if ceiling is None else float(ceiling)


def min_severity_for(kind: str, floor: str = "info") -> str:
    """Rule 3: the kind's own floor, raised to the owner's if they set one
    higher. Their setting can only ever make this agent quieter."""
    table = MIN_SEVERITY.get(kind, DEFAULT_MIN_SEVERITY)
    return table if SEVERITY_RANK.get(table, 3) >= SEVERITY_RANK.get(floor, 0) else floor


def severity_rank(event: dict) -> int:
    return SEVERITY_RANK.get(str(event.get("severity") or "info"), 0)


def floor_subject_rank(event: dict) -> int:
    """What rule 3's floor is measured against.

    The severity this product SHOWS is its own: the CAP rule demotes a
    forecast one rung and `certainty: Possible` one more, which is right on
    screen -- a warning that may not happen should not look like one that is
    happening. But applying that demotion to the floor as well made this agent
    quieter than the agency that issued the warning: a Met Office AMBER wind
    warning comes out `moderate` here, and the floor for a storm is `severe`,
    so the agent said nothing at all about a warning its issuer had coloured
    amber.

    So the floor reads the ISSUER'S own tier when the source published one
    (`official_tier`: the Meteoalarm colour, the NWS product word, the CAP
    `<severity>` as sent), and our re-derived severity otherwise. The colour on
    screen is untouched -- this decides only what may make a noise.

    This is `severity_floor.subject` in the vendored table, which every surface
    carries. Android implemented it on 2026-12-20 and this agent did not, so
    the two disagreed for a day while the table declared the rule to both; the
    notification drill is what saw it (scenario 05, agent_paris silent).
    """
    official = event.get("official_tier")
    if official:
        # An unknown word is not a reason to go quiet: fall back rather than
        # treat it as rank 0.
        return SEVERITY_RANK.get(str(official), severity_rank(event))
    return severity_rank(event)


@dataclass(frozen=True)
class Decision:
    notify: bool
    distance_km: float | None
    reason: str
    # the distance is to the edge of the alert's drawn AREA, not to a point
    area: bool = False


def refusal(event: dict, now: float | None = None, *, accept_drills: bool = False) -> str | None:
    """Rule 6: what never alarms, whatever the distance or the severity.

    Returns a short word for the follow-up ("Ended", "Lifted") or None. These
    are cheap and they are defence in depth: a drill is kept out of production
    by topology (the drill server is loopback-only), and the one thing that
    protection cannot survive is a mistake in the topology.
    """
    expires = epoch(event.get("expires"))
    if expires is not None and now is not None and expires <= now:
        return "Ended"
    if str(event.get("response_type") or "").strip().casefold() == ALL_CLEAR:
        return "Lifted"
    if str(event.get("status") or "").strip().casefold() in CAP_REFUSED_STATUS:
        return "Test"
    if event.get("is_training") or event.get("is_cancel"):
        return "Cancelled"
    if not accept_drills and _is_drill(event):
        return "Drill"
    return None


def _is_drill(event: dict) -> bool:
    if str(event.get("source") or "").casefold() == DRILL_SOURCE:
        return True
    if str(event.get("id") or "").casefold().startswith(f"{DRILL_SOURCE}:"):
        return True
    return str(event.get("title") or "").lstrip().startswith(DRILL_TITLE_PREFIX)


def is_news(
    event: dict,
    now: float | None = None,
    *,
    breaking: bool = False,
    escalated: bool = False,
) -> bool:
    """Rule 5: an event the server itself does not call breaking, that is not
    running and is not fresh, is not an emergency.

    The server deliberately marks a backfilled event NOT breaking
    (`pipeline.py`, a 900 s window) precisely so that clients stay quiet: the
    first cycle after a source outage, a newly enabled source or anything the
    3-day horizon carries in arrives as `action: "new"` -- a hundred alerts
    several days old. This agent used to buzz for every one of them.

    `now` is the SERVER's clock (see `Agent.server_now`), never this machine's.
    An event we cannot date is news: a missing time is a bug in whatever
    produced it, not evidence that the event is old, and the failure mode this
    agent must not have is silence.
    """
    if event.get("ongoing") or breaking or escalated:
        return True
    age = age_seconds(event, now)
    return age is None or age <= NEWS_MAX_AGE_S


def age_seconds(event: dict, now: float | None) -> float | None:
    """Age on the server's clock, clamped to 0 for an event dated in the
    future -- a warning published before its onset, which is the whole point
    of a warning."""
    then = epoch(event.get("time"))
    if then is None or now is None:
        return None
    return max(0.0, now - then)


def concerns(
    event: dict,
    home_lat: float,
    home_lon: float,
    *,
    min_severity: str = "info",
    max_distance_km: float = 300.0,
    home_country: str | None = None,
) -> Decision:
    """Rules 1 to 4: does this place care about this event, wherever it is in
    time? The reason is not decoration: when this thing wakes someone at 3
    a.m. they are owed an explanation, and when it stays silent about
    something they later hear about, we need to be able to say why."""
    kind = str(event.get("kind") or "other")
    lat, lon = event.get("lat"), event.get("lon")
    # The drawn extent, when the source published one (NWS polygons, CAP
    # areas, the UK Met Office, ash clouds). Judging such a warning by its
    # centre kept a Paris agent silent on a UK amber area reaching 232 km
    # from it, while the zoned app (same 300 km) got it (lane N's drill).
    box = _box(event.get("bbox"))

    # rule 3: the kind's own floor, never below the owner's choice
    floor = min_severity_for(kind, min_severity)
    if floor_subject_rank(event) < SEVERITY_RANK.get(floor, 3):
        return Decision(False, None, f"below the {floor} threshold for a {kind.replace('_', ' ')}")

    if (lat is None or lon is None) and box is None:
        # rule 4. A warning with no coordinates -- a national bulletin, most
        # of the WMO aggregate. It cannot be placed, so distance cannot
        # decide.
        #
        # The first version of this rule said "notify if extreme". Replaying a
        # real day of the feed from Tokyo, that rang for Saskatoon, Chesapeake
        # Bay and Potter County, Texas -- because severe zone alerts with no
        # geometry are common and the rule had no notion of WHERE. Country is
        # the only locator such an alert carries, so it is the one we use.
        if not home_country:
            return Decision(False, None, "no position and no home country to compare it to")
        if str(event.get("country_code") or "").upper() != home_country.upper():
            return Decision(False, None, f"no position, and it is not in {home_country}")
        if severity_rank(event) >= COUNTRY_WIDE_MIN_RANK:
            return Decision(True, None, f"severe alert in {home_country}, no position given")
        return Decision(False, None, "no position, not severe enough")

    if box is not None:
        distance = distance_to_box_km(home_lat, home_lon, box)
    else:
        distance = haversine_km(home_lat, home_lon, float(lat), float(lon))

    # rule 1: the owner's radius is a FLOOR. A hazard that reaches further
    # than they asked for still concerns them.
    limit = min(max(max_distance_km, hazard_reach_km(event)), reach_ceiling_km(event))

    what = "its area is " if box is not None else ""
    if distance <= limit:
        return Decision(
            True, distance, f"{what}{distance:.0f} km away, within {limit:.0f} km", box is not None
        )
    return Decision(
        False, distance, f"{what}{distance:.0f} km away, beyond {limit:.0f} km", box is not None
    )


def should_notify(
    event: dict,
    home_lat: float,
    home_lon: float,
    *,
    min_severity: str = "info",
    max_distance_km: float = 300.0,
    home_country: str | None = None,
    now: float | None = None,
    breaking: bool = False,
    escalated: bool = False,
    accept_drills: bool = False,
) -> Decision:
    """One event, one verdict, with the reason attached: rules 6, 5, then 1-4.

    `now` is the server's clock as a POSIX second. Without it the recency rule
    cannot be applied and every event is treated as news -- which is what this
    agent did for its whole life, and the reason a three-day-old backfilled
    cyclone announced itself as an emergency up to twelve times an hour.
    """
    refused = refusal(event, now, accept_drills=accept_drills)
    if refused is not None:
        return Decision(False, None, f"refused: {refused.lower()}")
    if not is_news(event, now, breaking=breaking, escalated=escalated):
        age = age_seconds(event, now)
        hours = (age or 0.0) / 3600.0
        return Decision(False, None, f"not news: {hours:.1f} h old, not running, not breaking")
    return concerns(
        event,
        home_lat,
        home_lon,
        min_severity=min_severity,
        max_distance_km=max_distance_km,
        home_country=home_country,
    )
