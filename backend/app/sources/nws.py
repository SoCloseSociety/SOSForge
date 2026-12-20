"""NWS api.weather.gov -- official US alerts, all hazards.

This is the most reactive alert source of the lot: it publishes within about a
second (5s cache on the NWS side), and covers what the seismic feeds ignore --
tornadoes, flash floods, violent winds, extreme heat, and the US-side Tsunami
Warnings.

The NWS requires an identifying User-Agent: without it, we get blocked.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path

import httpx

from app.models.event import Event, Kind, severity_for_cap, to_utc
from app.sources import geometry
from app.sources.base import Emit, Source
from app.sources.nws_zones import ZoneResolver

log = logging.getLogger(__name__)

URL = (
    "https://api.weather.gov/alerts/active?status=actual&message_type=alert&severity=Extreme,Severe"
)

# Order matters: the first pattern found wins ("Tsunami" before "Flood").

# Matching: substring ABOVE a length floor, whole word below it.
#
# The three possible rules were measured on the real feeds (2190 WMO alerts,
# 335 NWS alerts), and the result settled it:
#
# - substring everywhere: "Flash Flood" becomes a VOLCANIC alert, because
#   "Flash" contains "ash";
# - whole words everywhere: the false positive disappears, but **621 real
#   alerts are lost** -- "Forestfire", "Thunderstorms", "Rainstorm" are
#   compound or inflected forms that no whole word finds. Fixing a
#   classification problem by shrinking detection is a bad trade;
# - length floor: **zero loss**, and the 22 "Flash Flood" reclassified
#   correctly. This is the rule.
#
# A short pattern ("ash", "ice", "hot") is the kind that hides inside other
# words: it therefore requires a whole word. A pattern of four letters or more
# is specific enough to be searched as a substring.
MIN_SUBSTRING = 4


def _matches(text: str, words: set[str], patterns: tuple[str, ...]) -> bool:
    return any((p in text) if len(p) >= MIN_SUBSTRING else (p in words) for p in patterns)


KIND_PATTERNS: list[tuple[tuple[str, ...], Kind]] = [
    (("tsunami",), Kind.TSUNAMI),
    (("volcano", "volcanic", "ash", "ashfall"), Kind.VOLCANO),
    # BEFORE the cyclone rule. "Hurricane Force Wind Warning" is the NWS
    # marine product for a NON-tropical low with hurricane-force winds (the
    # tropical one is "Hurricane Warning"). Read on the word "hurricane", two
    # Alaskan gale centres were published as EXTREME tropical cyclones on
    # 2026-10-26 -- a cyclone marker in the Bering Sea in October.
    (("hurricane force",), Kind.STORM),
    (("hurricane", "tropical", "typhoon", "surge"), Kind.CYCLONE),
    (("flood", "flooding"), Kind.FLOOD),
    (("fire", "wildfire", "flag"), Kind.WILDFIRE),
    (("earthquake",), Kind.EARTHQUAKE),
    (("heat",), Kind.HEAT),
    (
        (
            "tornado",
            "thunderstorm",
            "wind",
            "blizzard",
            "winter",
            "ice",
            "snow",
            "rain",
            "freeze",
            "freezing",
            "frost",
            "gale",
            # The marine "Storm Warning" (48-63 kt) and "Storm Watch", and the
            # "Dust Storm Warning": none of them matched, and the 21 live
            # Storm Warnings of 2026-10-26 sat in OTHER at SEVERE. Tropical
            # Storm and Storm Surge are caught by the cyclone rule above first.
            "storm",
        ),
        Kind.STORM,
    ),
    # A Kind of its own since Meteoalarm brought avalanches in; NWS issues
    # Avalanche Warning / Watch / Advisory and they were filed under OTHER.
    (("avalanche",), Kind.AVALANCHE),
    (("drought",), Kind.DROUGHT),
]


# The NWS names its own tier in the product name, and that word is the one
# thing our normalized severity cannot recover: CAP `severity` is exactly what
# our forecast demotion already moved, so reading it back would be circular.
# Measured on the live feed 2026-12-20: of 43 NWS products normalized to
# `moderate`, 42 are their issuer's own WARNING tier (High Wind, Winter Storm,
# Heavy Freezing Spray, Red Flag, Freeze, Flood, Coastal Flood) and one is a
# Watch. The flat alarm floor was silencing all 42.
#
# Order matters: "Severe Thunderstorm Warning" contains both words, and the
# product tier is the LAST one. Checked most severe first.
PRODUCT_TIER: tuple[tuple[str, str], ...] = (
    ("emergency", "extreme"),
    ("warning", "severe"),
    ("watch", "moderate"),
    ("advisory", "minor"),
    ("statement", "minor"),
)


def official_tier(event_name: str) -> str | None:
    """The tier the issuing office itself gave this product, or None.

    None is the honest answer for a product that names no tier: the caller
    then falls back to our own severity rather than inventing a rung.
    """
    text = (event_name or "").lower()
    for word, tier in PRODUCT_TIER:
        if word in text:
            return tier
    return None


def classify(event_name: str) -> Kind:
    text = (event_name or "").lower()
    words = set(re.findall(r"[a-z]+", text))
    for patterns, kind in KIND_PATTERNS:
        if _matches(text, words, patterns):
            return kind
    return Kind.OTHER


def _points(feature_geometry: dict | None) -> list[tuple[float, float]]:
    """(lat, lon) of every vertex of a GeoJSON geometry, any nesting depth."""
    return geometry.coordinate_points((feature_geometry or {}).get("coordinates"))


def _parse_time(value: str | None) -> datetime | None:
    """No fallback to `now()`, deliberately.

    A timestamp this parser cannot read, dated to the moment we read it,
    makes a bulletin issued last week arrive as `breaking: true` and sort
    above everything else on the page -- the feed lying about its own
    freshness, which is the one thing this product forbids itself. An alert
    whose `sent` cannot be read is dropped instead (`usgs.py`, `fdsn.py`,
    `regional.py` and `eew.py` all already do exactly this).
    """
    return to_utc(value)


def _parameter(parameters: dict | None, name: str) -> str | None:
    """One value out of `properties.parameters`.

    CAP `<parameter>` repeats, so the GeoJSON rendering gives every entry as
    a LIST -- `{"maxWindGust": ["60 MPH"]}` -- and a consumer that reads it
    as a string gets `['60 MPH']` on screen. Measured on the live feed of
    2026-12-20 (47 active alerts), every one of the eight parameter names
    present was a list of one.
    """
    values = (parameters or {}).get(name)
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return None
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def impact_tags(props: dict) -> dict[str, str | None]:
    """The NWS impact-based-warning tags, out of `properties.parameters`.

    This block was downloaded on every single poll and parsed by nobody. It
    is the richest unexposed data in the backend and it is the operational
    heart of a convective warning: `tornadoDetection` says RADAR INDICATED
    or OBSERVED (a spotter has seen it on the ground), `maxWindGust` and
    `maxHailSize` are the numbers the forecaster is warning about, and the
    `*Threat` tags are the CONSIDERABLE / CATASTROPHIC ladder that drives
    Wireless Emergency Alerts on American phones.

    `NWSheadline` is on 100% of the live feed (47 of 47 on 2026-12-20) and
    says the whole thing in one line: "WINTER STORM WARNING IN EFFECT UNTIL
    11 AM MST SUNDAY".
    """
    parameters = props.get("parameters")
    return {
        "max_wind_gust": _parameter(parameters, "maxWindGust"),
        "max_hail_size": _parameter(parameters, "maxHailSize"),
        "tornado_detection": _parameter(parameters, "tornadoDetection"),
        "thunderstorm_damage_threat": _parameter(parameters, "thunderstormDamageThreat"),
        "hail_threat": _parameter(parameters, "hailThreat"),
        "wind_threat": _parameter(parameters, "windThreat"),
        "flash_flood_damage_threat": _parameter(parameters, "flashFloodDamageThreat"),
        "nws_headline": _parameter(parameters, "NWSheadline"),
        "event_motion": _parameter(parameters, "eventMotionDescription"),
    }


def parse_feature(feature: dict, zones: ZoneResolver | None = None) -> Event | None:
    props = feature.get("properties") or {}
    alert_id = props.get("id") or feature.get("id")
    if not alert_id:
        return None

    event_name = props.get("event") or "alert"
    kind = classify(event_name)
    vertices = _points(feature.get("geometry"))
    middle = geometry.center(vertices)
    lat, lon = middle if middle else (None, None)
    extent = geometry.extent(vertices)
    affected = props.get("affectedZones") or []
    if (lat is None or lon is None) and zones is not None:
        # The alert did not draw itself, but it said which zones it covers.
        for zone in affected:
            known = zones.known(zone)
            if known:
                lat, lon = known
                break
    if extent is None and zones is not None and affected:
        # Its extent is the union of those zones -- and only once EVERY one is
        # known: a box over half the zones is not a smaller truth, it is a
        # wrong one, and the reader falls back to the centre meanwhile.
        boxes = [zones.extent(zone) for zone in affected]
        if all(box is not None for box in boxes):
            extent = geometry.union(boxes)
    # The NWS publishes all three CAP axes on every alert and only `severity`
    # was read. Measured on the live feed of 2026-08-26: a "Fire Weather Watch"
    # (Severe, but urgency Future and certainty Possible -- the forecaster is
    # saying conditions MAY become favourable the day after tomorrow) carried
    # the same rank as a M6.5 earthquake. Three of the three alerts the feed
    # served at Severe that day were fire-weather or heat products.
    #
    # Tsunami is the one exception, and it is about consistency rather than
    # calibration: `tsunami.py` already ranks a Warning EXTREME and an Advisory
    # or Watch SEVERE, and the NWS relays THE SAME bulletins as CAP alerts.
    # Reading one copy as a forecast and the other as a fact would publish one
    # wave at two ranks depending on which feed reached us first.
    severity = severity_for_cap(
        props.get("severity"),
        props.get("urgency"),
        props.get("certainty"),
        observed=kind is Kind.TSUNAMI,
    )

    # `/alerts/active` returns, by construction, only alerts in force: every
    # feature it serves is ongoing. Saying so is what lets the horizon keep it
    # and, above all, what puts it in reach of the sweep -- which only ever
    # looks at ongoing events. Left at its default False, a tornado warning was
    # treated exactly like a three-day-old quake.
    # `ends` is when the ALERT stops; `expires` is when the MESSAGE announcing
    # it stops being valid. They are not the same thing and the difference is
    # not academic: measured on the live feed of 2026-08-18, 82 of 295 active
    # alerts had `expires` already in the past while `ends` was still hours
    # ahead. Purging on `expires` would have erased 28% of the running US
    # warnings. `ends` first, `expires` only for the 23 that publish no `ends`.
    end_of_alert = props.get("ends") or props.get("expires")
    expires = _parse_time(end_of_alert) if end_of_alert else None

    time = _parse_time(props.get("sent") or props.get("effective"))
    if time is None:
        log.warning("nws: alert %s has no readable time, dropped", alert_id)
        return None

    return Event(
        id=f"nws:{str(alert_id).rsplit(':', 1)[-1]}",
        source="nws",
        source_id=str(alert_id),
        kind=kind,
        time=time,
        lat=lat,
        lon=lon,
        bbox=extent,
        place=props.get("areaDesc") or "unspecified area",
        country="United States",
        severity=severity,
        official_tier=official_tier(event_name),
        ongoing=True,
        expires=expires,
        tsunami=kind is Kind.TSUNAMI,
        alert=(props.get("urgency") or "").lower() or None,
        title=props.get("headline") or event_name,
        url=props.get("@id") or f"https://api.weather.gov/alerts/{alert_id}",
        # The three fields this parser used to download and drop. Measured on
        # the 1631 alerts NWS published at Severe or Extreme between
        # 2026-08-21 and 2026-08-26: `description` 100%, `response` 99.9%,
        # `instruction` 85.2% (it is absent from Watches by design -- a watch
        # says "conditions are favourable", it has nothing to instruct yet).
        instruction=props.get("instruction"),
        description=props.get("description"),
        # CAP `responseType`, called `response` in the GeoJSON rendering. On
        # that same sample: Shelter 1006, Avoid 421, Monitor 93, Prepare 60,
        # Execute 46, Evacuate 4.
        response_type=props.get("response"),
        details={
            **impact_tags(props),
            # The CAP triplet in the agency's own words, next to our reading
            # of it -- the same promise made to the WMO and Meteoalarm feeds.
            "cap_severity": props.get("severity"),
            "cap_urgency": props.get("urgency"),
            "cap_certainty": props.get("certainty"),
            # `onset` is when the hazard STARTS, which is not `sent` (when
            # the message went out) and not `ends`. For a warning published
            # hours in advance -- which is the whole point of a warning --
            # it is the only field that says when. Never read until now.
            "onset": props.get("onset"),
            # Alert / Update / Cancel: whether this message creates the
            # alert or revises one. Also never read.
            "message_type": props.get("messageType"),
            "issuer": props.get("senderName"),
        },
        raw={
            "event": event_name,
            "urgency": props.get("urgency"),
            "certainty": props.get("certainty"),
            "expires": props.get("expires"),
            "sender": props.get("senderName"),
        },
    )


class NwsSource(Source):
    name = "nws"
    kind = "poll"

    def __init__(self, poll_seconds: float = 20.0, url: str = URL, zone_cache: Path | None = None):
        super().__init__()
        self.poll_seconds = poll_seconds
        self.url = url
        # 89% of live alerts arrive with no geometry, and every one of them
        # names zones that have one. Without this they cannot be mapped, cannot
        # be ranked by distance, and cannot answer "is that near me".
        self.zones = ZoneResolver(zone_cache)

    async def run(self, emit: Emit) -> None:
        headers = {
            "User-Agent": "SOSForge/1.0 (contact: ops@soclose.co)",
            "Accept": "application/geo+json",
        }
        async with httpx.AsyncClient(
            timeout=25.0, headers=headers, follow_redirects=True
        ) as client:
            while True:
                try:
                    resp = await client.get(self.url)
                    resp.raise_for_status()
                    features = (resp.json() or {}).get("features") or []

                    # Learn a few unknown zones per cycle, starting with the
                    # alerts that need them. NWS republishes its active list
                    # every cycle, so anything not placed this time is placed
                    # on the next -- and the fingerprint now includes the
                    # position, so the fix reaches open tabs as a revision.
                    wanted = [
                        zone
                        for feature in features
                        if not feature.get("geometry")
                        for zone in ((feature.get("properties") or {}).get("affectedZones") or [])
                    ]
                    if wanted:
                        # ...and the resolver reports its own health: it owns
                        # the position of nine alerts in ten, and when it
                        # stops answering this source used to stay plain
                        # green with every one of them unplaced.
                        await self.zones.resolve(client, wanted, self.health)

                    kept = 0
                    for feature in features:
                        # One malformed feature must cost that feature only:
                        # an out-of-range coordinate raises in the model's own
                        # validator, and it used to take the whole cycle --
                        # every other active US warning included -- with it.
                        try:
                            event = parse_feature(feature, self.zones)
                        except Exception as exc:
                            log.warning("nws: unusable alert skipped (%s)", exc)
                            continue
                        if event:
                            kept += 1
                            await emit(event)
                    self.health.ok(kept)
                except Exception as exc:
                    self.health.fail(exc)
                    log.warning("nws: %s", exc)
                await asyncio.sleep(self.poll_seconds)
