"""ONE alerting rule, four surfaces -- the source of truth.

`tasks/spec-alert-rules-round3.md` is the specification; this module is its
only implementation of record. The server, the desktop agent, the web and the
Android app each answer "does this concern you", and audited on 2026-12-20
they disagreed on twenty-seven rules. A divergence no test can see is a
divergence that gets worse, so the table lives here, is published as
`backend/app/data/alert-rules.json` and at `GET /api/alert-rules`, and every
surface asserts its own implementation against the same bytes.

**Plain data and pure functions only.** No I/O, no clock, no settings, no
store, no network. The one import from the rest of the app is the severity
enum, so that the ladder here can never drift from the ladder events are
stamped with. Everything else a client needs is in the table.

Clients **vendor** the JSON and may refresh from the API, preferring a higher
`VERSION`. They must never wait for the network before alarming: an alarm
that depends on a fetch is an alarm that does not fire on a dead link, which
is exactly when it is needed.
"""

from __future__ import annotations

import json
import math
from typing import Any

from app.models.event import Severity

# Bumped whenever any value below changes. A client prefers a HIGHER version
# than the one it shipped with and falls back to its vendored copy on any
# failure.
VERSION = 1

# ------------------------------------------------------------------ severity

# info 0 - minor 1 - moderate 2 - severe 3 - extreme 4. Built from the enum so
# the two can never disagree.
SEVERITIES: tuple[str, ...] = tuple(s.value for s in Severity)
RANKS: dict[str, int] = {name: index for index, name in enumerate(SEVERITIES)}
MODERATE_RANK = RANKS[Severity.MODERATE.value]
SEVERE_RANK = RANKS[Severity.SEVERE.value]
EXTREME_RANK = RANKS[Severity.EXTREME.value]


def severity_rank(severity: str | Severity | None) -> int:
    """Rank of a severity name. An unknown name is 0, never an exception: a
    surface must not stop alarming because a feed invented a word."""
    if severity is None:
        return 0
    value = severity.value if isinstance(severity, Severity) else str(severity)
    return RANKS.get(value, 0)


# --------------------------------------------------------------- rule 1 reach

# The owner's own choice, and it decides only INSIDE the hazard's band.
PLACE_RADIUS_CHOICES_KM: tuple[float, ...] = (50.0, 100.0, 300.0, 600.0, 1000.0)
DEFAULT_PLACE_RADIUS_KM = 300.0

# **A floor, plus a ceiling only where the hazard is genuinely local** (spec
# amendment 1, corrected 2026-12-20 after Android measured it).
#
#   reach_km = min(max(place.radius_km, hazard_reach_km), reach_ceiling_km)
#
# The owner's radius is a FLOOR the hazard can raise and, for two local
# kinds, a CEILING can cut. The two quantities are different in nature: the
# place radius is how much of the world the owner wants to WATCH (a statement
# of interest), `hazard_reach_km` is how far the hazard can ARRIVE (a
# statement of fact). An interest cannot shrink a fact -- someone who asked
# for 50 km must still be told about a tsunami, because the wave does not
# care what they asked for -- and an interest cannot extend one either:
# someone in Grenoble who asked for 300 km has not thereby made an avalanche
# in the Austrian Alps able to reach them.
#
# The ceiling is what fixes that second half. With the floor alone,
# `max(300, 30)` is 300, so `avalanche: 30` could never bind for anybody on
# the default radius and a bulletin in the next country rang a phone at 03:00
# (lane A's drill). Being in the next valley is being somewhere else.
#
# **Only the local kinds get a ceiling.** An intermediate version of this
# table gave every kind a floor as well (flood 100, heat 150, volcano 100,
# ...). Those numbers were reasoned, not measured, and they WIDEN what alarms
# for an owner who explicitly asked for less: a 50 km reader would have
# started getting flood alarms at 100 km because the table decided on their
# behalf that the hazard "really" reaches that far. That is the opposite of
# this round's purpose, so every invented floor is gone and the kinds not
# named below are decided by the owner's radius alone.
HAZARD_REACH_KM: dict[str, float] = {
    # filled in by `hazard_reach_km` from `felt_radius_km`, not from here
    "earthquake": 0.0,
    # the wave crosses basins; a 50 km setting must not hide it
    "tsunami": 1000.0,
    "volcano": 300.0,  # ash travels, the vent does not
    "cyclone": 500.0,  # a cyclone's wind field is genuinely that wide
    # a valley at a time. Also its own ceiling, below: this row is what the
    # owner cannot lower, the ceiling is what they cannot raise
    "avalanche": 30.0,
}
# Every other kind: 0, so the owner's radius alone decides.
DEFAULT_HAZARD_REACH_KM = 0.0

# A ceiling exists only where the hazard is genuinely LOCAL. Everything else
# is unbounded on purpose: see the note above on invented floors.
REACH_CEILING_KM: dict[str, float] = {
    "avalanche": 30.0,  # the next valley is somewhere else
    "landslide": 60.0,  # a slope, not a region
}
DEFAULT_REACH_CEILING_KM = math.inf

# `felt_radius_km`. The agent's formula, kept as measured: continuous (no
# M < 4 special case) and carrying the depth term the web's
# `10 ** (0.55M - 0.6)` lacks -- a deep quake is felt far wider than a shallow
# one of the same magnitude. The cap is 2000 km, not the web's 1500: an M8+ is
# felt beyond 1500 km.
FELT_BASE_KM = 10.0
FELT_GROWTH = 2.6
FELT_PIVOT_MAGNITUDE = 2.0
FELT_DEEP_KM = 70.0
FELT_DEEP_FACTOR = 1.4
FELT_MAX_KM = 2000.0

# What the formula yields, published with it: a surface can check its own port
# without the full matrix. (magnitude, depth_km or null, km rounded to 1).
# The spec's prose rounds M7.5 to 1904; the formula gives 1915.8 and the
# formula is what every surface runs, so the formula is what is published.
# Worked reach cases, published so a surface can check its own port against
# the table instead of re-deriving the rule. Two rows carry the decisions
# that were got wrong once each: `avalanche` at 1000 km is 30 because a
# ceiling is the only thing that can make 30 mean 30, and `flood` at 50 km
# is 50 because no invented floor may widen what an owner asked to narrow.
REACH_MATRIX: tuple[dict[str, Any], ...] = (
    # the ceilings, which is the whole of the correction
    {"place_radius_km": 300.0, "kind": "avalanche"},
    {"place_radius_km": 1000.0, "kind": "avalanche"},
    {"place_radius_km": 300.0, "kind": "landslide"},
    {"place_radius_km": 1000.0, "kind": "landslide"},
    # and the kinds that have NO ceiling and no floor: the owner decides,
    # which is what the invented floors would have taken away
    {"place_radius_km": 50.0, "kind": "flood"},
    {"place_radius_km": 50.0, "kind": "heat"},
    {"place_radius_km": 600.0, "kind": "volcano"},
    {"place_radius_km": 50.0, "kind": "volcano"},
    {"place_radius_km": 300.0, "kind": "cyclone"},
    {"place_radius_km": 50.0, "kind": "cyclone"},
    {"place_radius_km": 50.0, "kind": "tsunami"},
    {"place_radius_km": 50.0, "kind": "space_weather"},
    {"place_radius_km": 300.0, "kind": "earthquake", "magnitude": 3.0, "depth_km": 10.0},
    {"place_radius_km": 50.0, "kind": "earthquake", "magnitude": 7.0},
    {"place_radius_km": 300.0, "kind": "earthquake", "magnitude": 5.0},
    {"place_radius_km": 300.0, "kind": "earthquake"},
    {"place_radius_km": 300.0, "kind": "earthquake", "magnitude": 4.0, "tsunami": True},
    {"place_radius_km": 300.0, "kind": "earthquake", "magnitude": 7.8, "tsunami": True},
    {"place_radius_km": 50.0, "kind": "earthquake", "magnitude": 7.8, "tsunami": True},
    # a submarine landslide that makes a wave is not a 60 km event
    {"place_radius_km": 50.0, "kind": "landslide", "tsunami": True},
)


FELT_CHECKPOINTS: tuple[tuple[float, float | None, float], ...] = (
    (4.0, None, 67.6),
    (4.5, None, 109.0),
    (5.0, None, 175.8),
    (6.0, None, 457.0),
    (7.0, None, 1188.1),
    (7.5, None, 1915.8),
    (8.0, None, 2000.0),
    (6.0, 600.0, 639.8),
    (3.0, 10.0, 26.0),
)


def felt_radius_km(magnitude: float | None, depth_km: float | None = None) -> float:
    """How far a quake of this size is felt. 0 when the magnitude is unknown
    -- an unknown size cannot justify a reach, and the place radius still
    applies."""
    if magnitude is None:
        return 0.0
    radius = FELT_BASE_KM * FELT_GROWTH ** (float(magnitude) - FELT_PIVOT_MAGNITUDE)
    if depth_km is not None and float(depth_km) > FELT_DEEP_KM:
        radius *= FELT_DEEP_FACTOR
    return min(radius, FELT_MAX_KM)


def hazard_reach_km(
    kind: str | None,
    magnitude: float | None = None,
    depth_km: float | None = None,
    tsunami: bool = False,
) -> float:
    """How far this hazard arrives by its own nature, whatever the owner
    asked for. A FLOOR under the owner's radius, never a replacement for it.

    The rows are not exclusive and the result is the WIDER of the rows that
    apply: an earthquake carrying the tsunami flag keeps the greater of its
    felt radius and the 1000 km wave. An M7.8 whose tsunami flag cut its
    reach from 2000 km to 1000 km would be the table read backwards, and a
    reach that narrows when the hazard worsens is never right.
    """
    by_kind = HAZARD_REACH_KM.get(kind or "", DEFAULT_HAZARD_REACH_KM)
    if kind == "earthquake":
        # 0 when the magnitude is unknown: a reach invented from nothing
        # would widen every unlabelled quake into a continental alarm. The
        # owner's radius then decides alone, as it does for every other kind
        # with no hazard row.
        by_kind = felt_radius_km(magnitude, depth_km)
    if tsunami:
        by_kind = max(by_kind, HAZARD_REACH_KM["tsunami"])
    return by_kind


def reach_ceiling_km(kind: str | None, tsunami: bool = False) -> float:
    """The furthest this hazard can reach, whatever the owner asked for. The
    mirror of `hazard_reach_km`'s floor, and for almost every kind there is
    none -- only the genuinely LOCAL hazards get one.

    A tsunami flag lifts it, for the same reason the flag raises the floor: a
    submarine landslide that generates a wave is not a 60 km event, and a
    ceiling that survived the flag would narrow a reach exactly when the
    hazard got worse.
    """
    if tsunami:
        return DEFAULT_REACH_CEILING_KM
    return REACH_CEILING_KM.get(kind or "", DEFAULT_REACH_CEILING_KM)


def reach_km(
    place_radius_km: float | None,
    kind: str | None,
    magnitude: float | None = None,
    depth_km: float | None = None,
    tsunami: bool = False,
) -> float:
    """`min(max(place.radius_km, hazard_reach_km), reach_ceiling_km)` -- rule 1."""
    radius = DEFAULT_PLACE_RADIUS_KM if place_radius_km is None else float(place_radius_km)
    floor = hazard_reach_km(kind, magnitude, depth_km, tsunami)
    return min(max(radius, floor), reach_ceiling_km(kind, tsunami))


# ---------------------------------------------------------- rule 2 area events

EARTH_RADIUS_KM = 6371.0088


def great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine. The same constant and the same formula as
    `app/scope.py`, repeated here on purpose: this module has no app imports
    beyond the severity enum, so a client can port it from one file."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a)))


def _lon_within(lon: float, west: float, east: float) -> bool:
    if west <= east:
        return west <= lon <= east
    return lon >= west or lon <= east  # the box crosses the antimeridian


def _lon_gap(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def distance_to_box_km(lat: float, lon: float, bbox: tuple[float, float, float, float]) -> float:
    """Distance from a place to the nearest point of `(west, south, east,
    north)`; 0 when the place is inside. `west > east` crosses the
    antimeridian -- the Aleutians, Fiji, Tonga and the Kermadecs all sit on
    it, so this is not a corner case.

    Latitude and longitude are clamped separately. That is exact across the
    north and south edges and slightly overstates the gap to an east or west
    edge far from the equator (a parallel is not a great circle): tens of km
    at the largest radius, and never a box that contains the place.
    """
    west, south, east, north = bbox
    near_lat = min(max(lat, south), north)
    if _lon_within(lon, west, east):
        near_lon = lon
    else:
        near_lon = west if _lon_gap(lon, west) <= _lon_gap(lon, east) else east
    return great_circle_km(lat, lon, near_lat, near_lon)


def distance_km(
    place_lat: float,
    place_lon: float,
    lat: float | None = None,
    lon: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> float | None:
    """How far this event is from the place, or None when it carries no
    position at all (rule 4 then decides).

    When both a box and a point exist the BOX WINS: the box is the warned
    area, the point is only its centre, and the centre of a warning drawn
    over 800 km of coast is 400 km from places it covers.
    """
    if bbox is not None:
        return distance_to_box_km(place_lat, place_lon, bbox)
    if lat is not None and lon is not None:
        return great_circle_km(place_lat, place_lon, lat, lon)
    return None


# -------------------------------------------------------- rule 3 severity floor

# An event below its kind's floor never alarms, whatever the distance. The
# web's table, the only one of the four that reasoned per kind: the agent and
# Android apply a single global floor, which is why a moderate drought 200 km
# away wakes the laptop while a moderate landslide can be missed.
#
# The owner may RAISE a floor. This is the default and the minimum
# granularity, never a ceiling.
SEVERITY_FLOOR: dict[str, int] = {
    # a few hundred metres decides, and nobody is warned in advance
    "earthquake": MODERATE_RANK,
    "tsunami": MODERATE_RANK,
    "landslide": MODERATE_RANK,
    "avalanche": MODERATE_RANK,
    # warned ahead of time, and routinely published at every tier
    "volcano": SEVERE_RANK,
    "cyclone": SEVERE_RANK,
    "flood": SEVERE_RANK,
    "storm": SEVERE_RANK,
    "wildfire": SEVERE_RANK,
    "other": SEVERE_RANK,
    # slow, wide, and never a reason to wake anyone below the top tier
    "heat": EXTREME_RANK,
    "cold": EXTREME_RANK,
    "drought": EXTREME_RANK,
    "space_weather": EXTREME_RANK,
    "air_quality": EXTREME_RANK,
}
# A kind this table does not name is treated as `other`: a new hazard must
# not arrive silently alarming at `info`.
DEFAULT_SEVERITY_FLOOR = SEVERE_RANK


# **The floor is read on the ISSUER'S tier** (spec amendment 2, 2026-12-20),
# and this is the serious half of the amendment. This product maps a
# Meteoalarm ORANGE to `moderate`; the floor for `storm` and `flood` is
# `severe`; so no orange European warning could alarm on any surface -- and
# orange is the tier most of Europe spends most of its severe weather in.
# Lane A found it as a failing drill (a UK Met Office orange) and was right
# to refuse to recolour the drill.
#
# A flat floor cannot work, because our normalized `moderate` holds two
# different things: an ADVISORY, which the issuer itself put below its
# warning tier, and a WARNING WE DEMOTED one rung for being a forecast. A
# single number cannot tell them apart, so it must either wake people for
# advisories or silence real warnings -- and it has been doing the second.
#
# `official_tier` is what the issuing service called it, carried unmodified
# and NEVER mapped onto our palette. The demotion still governs what COLOUR
# appears on screen: this decides only what is allowed to make a noise, so
# the CAP rule and the never-contradict-an-official-colour rule both stand.
#
# Which field each issuer publishes it from, so that a source and a client
# cannot derive it differently:
OFFICIAL_TIER_SOURCES: dict[str, dict[str, str]] = {
    # the harmonized European colour, the one scale the ten countries share
    "meteoalarm": {
        "field": "awareness_level colour",
        "green": "info",
        "yellow": "minor",
        "orange": "severe",
        "red": "extreme",
    },
    # the NWS names its own tier in the event name, and it is the only issuer
    # that reliably separates an advisory from a warning in words
    "nws": {
        "field": "the event name's own word",
        "advisory": "minor",
        "watch": "moderate",
        "warning": "severe",
        "emergency": "extreme",
    },
    # every other CAP reader: the element as published, BEFORE our demotion
    "cap": {
        "field": "<severity>, as published",
        "unknown": "info",
        "minor": "minor",
        "moderate": "moderate",
        "severe": "severe",
        "extreme": "extreme",
    },
}


def severity_floor(kind: str | None) -> int:
    return SEVERITY_FLOOR.get(kind or "", DEFAULT_SEVERITY_FLOOR)


def floor_subject(
    severity: str | Severity | None, official_tier: str | Severity | None = None
) -> int:
    """The rank the floor is applied to: the issuer's own tier where the
    issuer publishes one, our normalized severity only as a fallback."""
    if official_tier is not None:
        return severity_rank(official_tier)
    return severity_rank(severity)


def passes_floor(
    kind: str | None,
    severity: str | Severity | None,
    official_tier: str | Severity | None = None,
) -> bool:
    return floor_subject(severity, official_tier) >= severity_floor(kind)


# --------------------------------------------------- rule 4 positionless events

# `country_wide`: alarm for an event with neither point nor box when its
# country is one of the place's, it is at least severe, and it passes its
# kind's floor.
#
# **Shipped OFF, and that is a measurement, not a guess.** The spec asked for
# the agent's "63 false alarms from Los Angeles" to be re-run against the
# per-kind floor before enabling. Re-run on a real production capture
# (`backend/data/events-2026-10-26.jsonl`, 1199 distinct events, 30 min, all
# sources): 262 events carry no position, 35 of them pass this gate, and 23
# of those 35 are stamped `US`. All 23 are NWS marine zone products in the
# Bering Sea and the Aleutians -- "Bering Sea Offshore", "Seguam to Adak
# Bering Side", "Saint Matthew Island Waters" -- 21 `other/severe` and 2
# `cyclone/extreme`. A Los Angeles reader would be woken by a gale 5000 km
# away because the only locator the alert carries is "US". The per-kind floor
# does NOT close it: `other` and `cyclone` both floor at severe, and two of
# them are extreme.
#
# So the agent's default stands, and it is per PLACE: a reader in a small
# country can turn it on and get the national warnings it was written for
# (8 German and 2 Spanish orange/red storm warnings passed the same gate in
# the same capture, every one of them real).
COUNTRY_WIDE_DEFAULT = False
COUNTRY_WIDE_MIN_RANK = SEVERE_RANK


def country_wide_alarms(
    country_code: str | None,
    place_country_codes: tuple[str, ...] | list[str] | frozenset[str] | None,
    severity: str | Severity | None,
    kind: str | None = None,
    enabled: bool = COUNTRY_WIDE_DEFAULT,
    official_tier: str | Severity | None = None,
) -> bool:
    """Rule 4, for an event whose `distance_km` is None.

    Its own `severe` gate reads the ISSUER'S tier for the same reason the
    per-kind floor does (amendment 2): it is a second floor in disguise, and
    most of Meteoalarm is positionless, so leaving it on our normalized
    severity would silence the orange tier here exactly where amendment 2
    just un-silenced it.
    """
    if not enabled or not country_code or not place_country_codes:
        return False
    if country_code.upper() not in {c.upper() for c in place_country_codes}:
        return False
    subject = floor_subject(severity, official_tier)
    return subject >= COUNTRY_WIDE_MIN_RANK and passes_floor(kind, severity, official_tier)


# ------------------------------------------------------------- rule 5 recency

# What counts as news. The web's and Android's figure; the agent has no
# recency rule at all and announces a three-day-old backfilled alert as an
# emergency, up to twelve times an hour.
NEWS_SECONDS = 3600.0
# Ages are computed on the SERVER clock (`clockSkew`), never the browser's.
AGE_CLOCK = "server"


def clamp_age_seconds(event_age_seconds: float | None) -> float | None:
    """A LOWER bound of 0 on an event's age, and nothing else.

    A warning published BEFORE its onset legitimately carries a future time
    -- that advance notice is the whole point of a warning -- so its raw age
    is negative, and every "is this recent" test it meets answers no. Clamped
    it is 0 seconds old, which is what an alert that has not started yet is.

    Only the negative side is clamped. An `ongoing` alert that has genuinely
    been running for three days keeps its real age: GDACS hands over a
    hundred of them on the first cycle, and they must appear on the map
    without blinking or sounding as if they had just landed.
    """
    if event_age_seconds is None:
        return None
    return max(0.0, float(event_age_seconds))


def is_news(
    event_age_seconds: float | None,
    ongoing: bool = False,
    breaking: bool = False,
    escalated: bool = False,
) -> bool:
    """`ongoing or breaking or escalated or age <= 3600`."""
    if ongoing or breaking or escalated:
        return True
    age = clamp_age_seconds(event_age_seconds)
    return age is not None and age <= NEWS_SECONDS


# ------------------------------------------------------------ rule 6 refusals

# What never alarms, on any surface. Today only Android refuses `expires` and
# `AllClear`, and no surface refuses a drill -- the protection there is
# topological (a drill server is loopback-only), not logical. Defence in
# depth is cheap here.
REFUSE_RESPONSE_TYPES: tuple[str, ...] = ("allclear",)
# CAP `status` values that mean "not a real alert", lowercased.
REFUSE_CAP_STATUS: tuple[str, ...] = ("test", "exercise", "draft", "system")
REFUSE_SOURCES: tuple[str, ...] = ("drill",)
DRILL_TITLE_PREFIX = "[DRILL]"


def refused(
    expires_in_seconds: float | None = None,
    response_type: str | None = None,
    source: str | None = None,
    title: str | None = None,
    cap_status: str | None = None,
    is_training: bool = False,
    is_cancel: bool = False,
) -> str | None:
    """The reason this event never alarms, or None.

    `expires_in_seconds` is `expires - now` on the SERVER clock; <= 0 means
    the warning is over. A string is returned rather than a bool so a surface
    can log WHY it stayed silent -- silence with no reason is the one thing
    this product cannot audit.
    """
    if expires_in_seconds is not None and expires_in_seconds <= 0:
        return "expired"
    if response_type and response_type.strip().lower() in REFUSE_RESPONSE_TYPES:
        return "all_clear"
    if source and source.strip().lower() in REFUSE_SOURCES:
        return "drill"
    if title and title.strip().upper().startswith(DRILL_TITLE_PREFIX):
        return "drill"
    if cap_status and cap_status.strip().lower() in REFUSE_CAP_STATUS:
        return "cap_status"
    if is_training:
        return "training"
    if is_cancel:
        return "cancelled"
    return None


# ---------------------------------------------------------- rule 7 escalation

# The web's +0.5, and it closes the Android hole where an already EXTREME
# quake gaining its tsunami flag produced a silent tray update: the one line
# that says "go to high ground" arrived with no sound. The server must apply
# it too -- `pipeline.py` counted the tsunami flag only inside the 900 s
# breaking window, and BMKG routinely sets `Potensi` later than that.
TSUNAMI_PROMOTION = 0.5


def promoted_rank(severity: str | Severity | None, tsunami: bool = False) -> float:
    return promoted_rank_of(severity_rank(severity), tsunami)


def promoted_rank_of(rank: int, tsunami: bool = False) -> float:
    """The same, from a rank already computed -- what the store keeps in its
    peaks table."""
    return rank + (TSUNAMI_PROMOTION if tsunami else 0.0)


def escalated(
    severity: str | Severity | None,
    tsunami: bool,
    announced_severity: str | Severity | None,
    announced_tsunami: bool,
) -> bool:
    """Re-alarm iff the promoted rank is strictly above the highest already
    announced. A fall and a climb back to a rank already announced is not
    news (the Geysers swarm: nine alarms for one swarm against the previous
    version, two against the peak)."""
    return promoted_rank(severity, tsunami) > promoted_rank(announced_severity, announced_tsunami)


# ------------------------------------------------------- rule 8 first read

# The first complete snapshot after a connection, a launch, or a newly armed
# place is HISTORY: it populates the "already seen" memory and alarms for
# nothing. The agent and Android do this; the web does not, so pressing "Use
# my location" in a region with running severe warnings delivers one
# notification per event with no rate limit.
FIRST_READ_IS_HISTORY = True

# ------------------------------------------------------- rule 9 rate limit

# The agent's figure. Beyond it alarms are COALESCED into one digest ("4 more
# alerts near Lyon"), never dropped silently.
MAX_ALARMS_PER_WINDOW = 12
RATE_WINDOW_SECONDS = 3600.0
# An extreme is never coalesced and never held: it is the one tier where the
# product's whole reason to exist is at stake.
NEVER_COALESCED_RANK = EXTREME_RANK


def coalesces(alarms_in_window: int, severity: str | Severity | None) -> bool:
    """True when this alarm belongs in the digest instead of its own
    notification."""
    if severity_rank(severity) >= NEVER_COALESCED_RANK:
        return False
    return alarms_in_window >= MAX_ALARMS_PER_WINDOW


# ------------------------------------------------------ rule 10 quiet hours

# Opt-in. A held alarm is RELEASED when the window ends, never discarded --
# Android posts an escalation silently during quiet hours and leaves the
# entry POSTED, so it is never released and the owner is never told.
QUIET_HOURS_DEFAULT_ENABLED = False
QUIET_HOURS_START = "23:00"
QUIET_HOURS_END = "07:00"
QUIET_HOURS_RELEASE_ON_END = True
NEVER_HELD_RANK = EXTREME_RANK


def held_by_quiet_hours(
    inside_window: bool,
    severity: str | Severity | None,
    enabled: bool = QUIET_HOURS_DEFAULT_ENABLED,
) -> bool:
    if not enabled or not inside_window:
        return False
    return severity_rank(severity) < NEVER_HELD_RANK


# ------------------------------------------------------- rule 11 withdrawal

# When the server purges an event, a surface that alarmed for it closes or
# cancels its notification and records the id as retired. A retired id NEVER
# alarms again, even if the source re-lists it: the measured JMA-tsunami
# pattern is a purge and a re-add every five minutes, and the web and the
# agent both forget the id on a purge, so each cycle produces one "Ended"
# follow-up AND one fresh "take cover".
WITHDRAWAL_REASONS: tuple[str, ...] = ("cancelled", "stale", "lifted", "out_of_scope", "expired")
RETIRED_NEVER_ALARMS_AGAIN = True

# ---------------------------------------------------- rule 12 memory bounds

# A still-running alert must not fall out of memory and ring again. Eviction
# is by EVENT TIME, not insertion: a backfilled old alert inserted last must
# leave first. The web's cap is 500 and the agent's judged-set is unbounded.
MEMORY_BOUNDS: dict[str, int] = {
    "alarmed": 2000,
    "retired": 2000,
    "seen_below_threshold": 3000,
}
MEMORY_PRUNE_DAYS = 7
MEMORY_EVICT_BY = "event_time"


# ------------------------------------------------------------------- export


def table() -> dict[str, Any]:
    """The whole table, as the JSON every surface reads. Keys are stable:
    a client pins to them, so renaming one is a VERSION bump."""
    return {
        "version": VERSION,
        "spec": "tasks/spec-alert-rules-round3.md",
        "generated_from": "backend/app/alert_rules.py",
        "severity": {
            "ladder": list(SEVERITIES),
            "ranks": dict(RANKS),
        },
        "reach": {
            "formula": "min(max(place.radius_km, hazard_reach_km), reach_ceiling_km)",
            "place_radius_is_a_floor_the_hazard_may_raise": True,
            "place_radius_choices_km": list(PLACE_RADIUS_CHOICES_KM),
            "default_place_radius_km": DEFAULT_PLACE_RADIUS_KM,
            # How far the hazard arrives by its own nature. `earthquake`
            # carries null: its row IS `felt_radius_km`. A kind absent from
            # this map has no hazard reach and the owner's radius decides it
            # alone -- there are deliberately NO invented floors here, because
            # a floor widens what alarms for an owner who asked for less.
            "hazard_reach_km": {
                kind: (None if kind == "earthquake" else km) for kind, km in HAZARD_REACH_KM.items()
            },
            "hazard_reach_default_km": DEFAULT_HAZARD_REACH_KM,
            "earthquake_hazard_reach": (
                "felt_radius_km, which is 0 for a null magnitude so the "
                "owner's radius decides alone"
            ),
            # The owner cannot raise these, and only the genuinely LOCAL
            # hazards have one. Every other kind is unbounded: `null`.
            "reach_ceiling_km": dict(REACH_CEILING_KM),
            "reach_ceiling_default_km": None,
            "tsunami_flag_reach_km": HAZARD_REACH_KM["tsunami"],
            "rows_combine": "max of the hazard rows that apply",
            "tsunami_flag_raises_never_narrows": True,
            "matrix": [
                {
                    "place_radius_km": row["place_radius_km"],
                    "kind": row["kind"],
                    "magnitude": row.get("magnitude"),
                    "depth_km": row.get("depth_km"),
                    "tsunami": bool(row.get("tsunami", False)),
                    "reach_km": round(
                        reach_km(
                            row["place_radius_km"],
                            row["kind"],
                            row.get("magnitude"),
                            row.get("depth_km"),
                            bool(row.get("tsunami", False)),
                        ),
                        1,
                    ),
                }
                for row in REACH_MATRIX
            ],
            "felt_radius": {
                "formula": "min(base_km * growth ** (M - pivot_magnitude), max_km), "
                "times deep_factor when depth_km > deep_km",
                "base_km": FELT_BASE_KM,
                "growth": FELT_GROWTH,
                "pivot_magnitude": FELT_PIVOT_MAGNITUDE,
                "deep_km": FELT_DEEP_KM,
                "deep_factor": FELT_DEEP_FACTOR,
                "max_km": FELT_MAX_KM,
                "null_magnitude_km": 0.0,
                "checkpoints": [
                    {"magnitude": m, "depth_km": d, "km": km} for m, d, km in FELT_CHECKPOINTS
                ],
            },
        },
        "area": {
            "box_wins_over_point": True,
            "inside_box_distance_km": 0.0,
            "wrap_antimeridian": True,
            "earth_radius_km": EARTH_RADIUS_KM,
            "nearest_point": "clamp latitude and longitude separately",
        },
        "severity_floor": {
            "by_kind": dict(SEVERITY_FLOOR),
            "default": DEFAULT_SEVERITY_FLOOR,
            "owner_may_raise": True,
            # amendment 2: the floor is applied to the issuer's own tier where
            # there is one, and to our normalized severity only as a fallback
            "subject": "official_rank if official_tier is not null else severity_rank",
            "official_tier": OFFICIAL_TIER_SOURCES,
            "official_tier_never_changes_the_colour_on_screen": True,
        },
        "country_wide": {
            "default_enabled": COUNTRY_WIDE_DEFAULT,
            "min_rank": COUNTRY_WIDE_MIN_RANK,
            "applies_when": "distance_km is null",
            "measured": (
                "events-2026-10-26.jsonl, 1199 distinct events over 30 min: 262 positionless, "
                "35 past this gate, 23 of them stamped US and every one an NWS Bering Sea or "
                "Aleutian marine zone product (21 other/severe, 2 cyclone/extreme). The "
                "per-kind floor does not close the Los Angeles false alarms, so it ships off."
            ),
        },
        "recency": {
            "news_seconds": NEWS_SECONDS,
            "clock": AGE_CLOCK,
            # a lower bound only: a future-dated warning is 0 s old, an
            # ongoing alert running for three days keeps its real age
            "age_clamped_to_zero_below": 0.0,
            "is_news": "ongoing or breaking or escalated or age_seconds <= news_seconds",
        },
        "refusals": {
            "expired": "expires is not null and expires <= now",
            "response_types": list(REFUSE_RESPONSE_TYPES),
            "cap_status": list(REFUSE_CAP_STATUS),
            "sources": list(REFUSE_SOURCES),
            "title_prefix": DRILL_TITLE_PREFIX,
            "flags": ["is_training", "is_cancel"],
        },
        "escalation": {
            "promoted_rank": "severity_rank + tsunami_promotion if tsunami else severity_rank",
            "tsunami_promotion": TSUNAMI_PROMOTION,
            "compare_against": "the highest promoted rank ever announced for this event",
            "strictly_greater": True,
        },
        "first_read_is_history": FIRST_READ_IS_HISTORY,
        "rate_limit": {
            "max_per_window": MAX_ALARMS_PER_WINDOW,
            "window_seconds": RATE_WINDOW_SECONDS,
            "beyond_limit": "coalesce into one digest, never drop silently",
            "never_coalesced_rank": NEVER_COALESCED_RANK,
        },
        "quiet_hours": {
            "default_enabled": QUIET_HOURS_DEFAULT_ENABLED,
            "start": QUIET_HOURS_START,
            "end": QUIET_HOURS_END,
            "release_on_window_end": QUIET_HOURS_RELEASE_ON_END,
            "never_held_rank": NEVER_HELD_RANK,
        },
        "withdrawal": {
            "reasons": list(WITHDRAWAL_REASONS),
            "retired_never_alarms_again": RETIRED_NEVER_ALARMS_AGAIN,
        },
        "memory": {
            "bounds": dict(MEMORY_BOUNDS),
            "prune_days": MEMORY_PRUNE_DAYS,
            "evict_by": MEMORY_EVICT_BY,
        },
    }


def table_json() -> str:
    """The exact bytes of `app/data/alert-rules.json`, newline included.

    Sorted keys and a fixed indent: the file is committed and vendored into
    three clients, so a regeneration that reorders keys would show up as a
    diff in four repositories for no change at all.
    """
    return json.dumps(table(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_table(path: str | None = None) -> str:
    """Writes the JSON next to this module (`app/data/alert-rules.json` by
    default) and returns where. The only I/O in this file, and it runs from
    `make alert-rules`, never from the server."""
    from pathlib import Path

    target = Path(path) if path else Path(__file__).with_name("data") / "alert-rules.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(table_json(), encoding="utf-8")
    return str(target)


if __name__ == "__main__":  # pragma: no cover -- `make alert-rules`
    import sys

    print(write_table(sys.argv[1] if len(sys.argv) > 1 else None))
