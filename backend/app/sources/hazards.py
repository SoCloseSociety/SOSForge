"""High-value non-seismic hazards: tropical cyclones and volcanic ash.

GDACS sees cyclones, but coarsely and with delay. The NHC publishes the
position, winds and category of every active storm at each advisory. And for
volcanic ash, the VAACs only publish heterogeneous text: aviation SIGMETs are
its structured operational translation, and the only machine-readable
worldwide feed that exists for this hazard.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.models.event import Event, Kind, Severity, to_utc, utcnow
from app.sources import geometry
from app.sources.base import Emit
from app.sources.regional import USER_AGENT, JsonPollSource

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- NHC


# Saffir-Simpson scale, in knots. A tropical storm is not a major hurricane:
# severity must follow the wind, not the fact that the storm has a name.
def cyclone_severity(wind_kt: float | None, classification: str) -> Severity:
    if classification in ("HU", "MH", "TY", "STY"):
        if wind_kt is not None and wind_kt >= 96:  # category 3+
            return Severity.EXTREME
        return Severity.SEVERE
    if classification in ("TS", "STS"):
        return Severity.MODERATE
    return Severity.MINOR


# --------------------------------------------------------------- forecast track
#
# CurrentStorms.json says WHERE a storm IS. The forecast track -- where the
# NHC expects it to GO, up to 5 days out -- lives in a separate ArcGIS
# service, one feature layer per storm bin (binNumber, e.g. "CP2"). Layer ids
# are not stable across the season (they shift as storms form and dissipate),
# so they must be resolved by NAME against the layer directory, not hardcoded.
NHC_ARCGIS_ROOT = (
    "https://mapservices.weather.noaa.gov/tropical/rest/services/"
    "tropical/NHC_tropical_weather/MapServer"
)

# Storm bins are reused within a season but not created/destroyed every poll:
# refreshing the layer directory this often is already generous, and it
# still gets a forced refresh whenever a bin we need is missing from it.
LAYER_CACHE_TTL = timedelta(hours=6)


def _epoch_ms_to_utc(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(value) / 1000.0, tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


def _number(value: Any) -> float | None:
    """Everything in these NHC feeds arrives as a string, including the
    numbers -- and sometimes as a real number. Neither may raise."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_valid_time(validtime: str | None, anchor: datetime | None) -> datetime | None:
    """`validtime` is "DD/HHMM" in UTC with no month or year of its own.

    `anchor` (the forecast package's own `idp_filedate`) supplies them. A
    forecast point sits between a few hours before its package and five days
    after it, never further, so the right month is simply the one that puts
    the day number NEAREST the anchor.

    Three candidates are built and the nearest wins. The previous month is
    not an afterthought: a package issued just after 00 UTC on the 1st of
    October carries a tau-0 point valid "30/2100", which belongs to
    SEPTEMBER. Rolling only forward, that came out 29 days in the future --
    and a day-31 point anchored on 1 September raised ValueError in the only
    branch that could have saved it, so the whole point degraded to the raw
    "31/2100" string.
    """
    if not validtime or anchor is None or "/" not in validtime:
        return None
    day_str, _, hm_str = validtime.partition("/")
    try:
        day = int(day_str)
        hour = int(hm_str[:2])
        minute = int(hm_str[2:4])
    except (ValueError, IndexError):
        return None

    def build(year: int, month: int) -> datetime | None:
        try:
            return datetime(year, month, day, hour, minute, tzinfo=UTC)
        except ValueError:
            # the day does not exist in that month (31 September)
            return None

    months = [
        (anchor.year, anchor.month),
        (anchor.year + 1, 1) if anchor.month == 12 else (anchor.year, anchor.month + 1),
        (anchor.year - 1, 12) if anchor.month == 1 else (anchor.year, anchor.month - 1),
    ]
    candidates = [built for year, month in months if (built := build(year, month)) is not None]
    if not candidates:
        return None
    return min(candidates, key=lambda built: abs((built - anchor).total_seconds()))


def _compass(value: Any) -> str | None:
    """A SIGMET's `dir`: a compass point, or "-" for "no movement stated"."""
    text = str(value or "").strip().upper()
    return text if text and set(text) <= set("NESW") else None


def parse_forecast_track(data: Any) -> list[dict]:
    """Forecast points GeoJSON -> compact track, sorted by lead time.

    TRAP verified on the live feed: `properties.lat`/`lon` are truncated to
    whole degrees (rounding a 20.4N fix down to 20) -- the real precision is
    only in `geometry.coordinates`. Never read position off the properties.
    """
    points: list[dict] = []
    for feature in (data or {}).get("features") or []:
        props = feature.get("properties") or {}
        # `tau` is the LEAD TIME in hours, and everything in this feed can
        # arrive as a string: sorted raw, "12" came before "3" (lexical) and
        # a mix of strings and numbers raised TypeError -- which the caller's
        # `except` then turned into the loss of the whole track.
        tau = _number(props.get("tau"))
        shape = feature.get("geometry") or {}
        coords = shape.get("coordinates") or []
        if tau is None or len(coords) < 2:
            continue
        lon, lat = coords[0], coords[1]

        wind_kt = _number(props.get("maxwind"))

        anchor = _epoch_ms_to_utc(props.get("idp_filedate"))
        valid = _resolve_valid_time(props.get("validtime"), anchor)

        points.append(
            {
                "tau": tau,
                # falls back to the raw "DD/HHMM" string if the anchor is
                # unusable -- still informative, never a hard failure
                "valid": valid.isoformat() if valid else props.get("validtime"),
                "lat": lat,
                "lon": lon,
                "wind_kt": wind_kt,
                # Saffir-Simpson category; 0 == tropical storm, per NHC
                "category": props.get("ssnum"),
            }
        )
    points.sort(key=lambda p: p["tau"])
    return points


class NhcSource(JsonPollSource):
    """National Hurricane Center: Atlantic, East and Central Pacific basins."""

    name = "nhc"
    kind = "poll"
    url = "https://www.nhc.noaa.gov/CurrentStorms.json"

    def __init__(self, poll_seconds: float = 300.0, url: str | None = None) -> None:
        super().__init__(poll_seconds=poll_seconds, url=url)
        # layer name ("CP2 Forecast Points") -> layer id, resolved once and
        # reused across polls; see LAYER_CACHE_TTL
        self._layer_ids: dict[str, int] | None = None
        self._layer_cache_time: datetime | None = None

    async def run(self, emit: Emit) -> None:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        async with httpx.AsyncClient(
            timeout=30.0, headers=headers, follow_redirects=True
        ) as client:
            while True:
                try:
                    resp = await client.get(self.build_url())
                    resp.raise_for_status()
                    data = resp.json()
                    events = self.parse_payload(data)
                    # forecast tracks are a supplementary detail on top of
                    # each storm's current position: a fetch failure here
                    # must never cost us the position itself, so it is
                    # isolated in its own try -- the storm event above is
                    # already built and will be emitted regardless.
                    try:
                        await self._attach_forecast_tracks(client, events, data)
                        self.health.feed_ok("forecast-tracks")
                    except Exception as exc:
                        # the storms are still published, without their track
                        self.health.feed_failed("forecast-tracks", exc)
                        log.warning("%s: forecast tracks failed: %s", self.name, exc)
                    for event in events:
                        await emit(event)
                    self.health.ok(len(events))
                except Exception as exc:
                    self.health.fail(exc)
                    log.warning("%s: %s", self.name, exc)
                await asyncio.sleep(self.poll_seconds)

    async def _attach_forecast_tracks(
        self, client: httpx.AsyncClient, events: list[Event], data: Any
    ) -> None:
        storms = (data or {}).get("activeStorms") or []
        events_by_id = {e.source_id: e for e in events}
        bins_needed = {s.get("binNumber") for s in storms if s.get("binNumber")}
        if not bins_needed:
            return

        try:
            await self._ensure_layer_cache(client, bins_needed)
        except Exception as exc:
            # this whole method is a supplementary detail: a failure to even
            # resolve the layer directory must not propagate any further
            log.warning("%s: layer directory fetch failed: %s", self.name, exc)
            return
        if not self._layer_ids:
            return

        for storm in storms:
            storm_id = storm.get("id")
            bin_number = storm.get("binNumber")
            event = events_by_id.get(str(storm_id)) if storm_id else None
            if event is None or not bin_number:
                continue

            layer_id = self._layer_ids.get(f"{bin_number} Forecast Points")
            if layer_id is None:
                # the bin has no forecast layer right now (storm just
                # formed, or it is a remnant with no active advisory)
                continue

            try:
                resp = await client.get(
                    f"{NHC_ARCGIS_ROOT}/{layer_id}/query",
                    params={"where": "1=1", "outFields": "*", "f": "geojson"},
                )
                resp.raise_for_status()
                track = parse_forecast_track(resp.json())
            except Exception as exc:
                log.warning("%s: forecast points for %s failed: %s", self.name, bin_number, exc)
                continue

            if track:
                event.raw["forecast_track"] = track
                # also as a first-class field: `public()` strips `raw`, so this
                # is the only copy the browser will ever see.
                #
                # Inside the guard, and that is the whole point: assigned
                # outside it, an ArcGIS layer answering with zero features set
                # the field to `[]` while a failed fetch left it `None`. Both
                # are "no forecast", `fingerprint()` serialises the field, and
                # a flapping endpoint therefore broadcast a content-free
                # `update` to every open tab on every single poll.
                event.forecast_track = track

    def _layer_cache_stale(self, bins_needed: set[str]) -> bool:
        if self._layer_ids is None or self._layer_cache_time is None:
            return True
        if utcnow() - self._layer_cache_time > LAYER_CACHE_TTL:
            return True
        # a bin that just started publishing forecasts won't be in a cache
        # built before it existed -- force one refresh rather than wait
        # up to LAYER_CACHE_TTL to notice it
        return any(f"{b} Forecast Points" not in self._layer_ids for b in bins_needed)

    async def _ensure_layer_cache(self, client: httpx.AsyncClient, bins_needed: set[str]) -> None:
        if not self._layer_cache_stale(bins_needed):
            return
        resp = await client.get(f"{NHC_ARCGIS_ROOT}/layers", params={"f": "json"})
        resp.raise_for_status()
        data = resp.json()
        self._layer_ids = {
            layer["name"]: layer["id"]
            for layer in data.get("layers") or []
            if layer.get("name") and layer.get("id") is not None
        }
        self._layer_cache_time = utcnow()

    def parse_payload(self, data) -> list[Event]:
        events: list[Event] = []
        for storm in (data or {}).get("activeStorms") or []:
            storm_id = storm.get("id")
            if not storm_id:
                continue

            # everything is a string in this feed, including the numbers
            def number(value) -> float | None:
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return None

            wind_kt = number(storm.get("intensity"))
            pressure = number(storm.get("pressure"))
            classification = (storm.get("classification") or "").upper()

            # latitude "20.4N" is a string: the *Numeric fields are the right ones
            lat = storm.get("latitudeNumeric")
            lon = storm.get("longitudeNumeric")

            time = to_utc(storm.get("lastUpdate"))
            if time is None:
                continue

            name = storm.get("name") or "unnamed"
            advisory = (storm.get("publicAdvisory") or {}).get("url")

            events.append(
                Event(
                    # `id` is stable for the whole season; `binNumber` (CP2) is
                    # recycled from one storm to the next and must never be a key
                    id=f"nhc:{storm_id}",
                    source="nhc",
                    source_id=str(storm_id),
                    kind=Kind.CYCLONE,
                    time=time,
                    lat=lat,
                    lon=lon,
                    magnitude=wind_kt,
                    mag_type="kt",
                    place=name,
                    severity=cyclone_severity(wind_kt, classification),
                    # CurrentStorms lists ONLY active storms
                    ongoing=True,
                    alert=classification.lower() or None,
                    title=f"{classification} {name} -- {wind_kt or '?'} kt",
                    url=advisory or "https://www.nhc.noaa.gov/",
                    # Promoted out of `raw`, for the reason this model states
                    # about the forecast track: a forecast the client never
                    # receives is a forecast that does not exist. The same
                    # sentence applies word for word to a storm's central
                    # pressure -- the number meteorologists rank storms by,
                    # and the one that moves first when a storm deepens --
                    # and to where it is heading and how fast.
                    details={
                        "classification": classification or None,
                        "pressure_mb": pressure,
                        "movement_dir": number(storm.get("movementDir")),
                        "movement_speed_kt": number(storm.get("movementSpeed")),
                        "basin": storm.get("binNumber"),
                    },
                    raw={
                        "classification": classification,
                        "pressure_mb": pressure,
                        "movement_dir": storm.get("movementDir"),
                        "movement_speed_kt": storm.get("movementSpeed"),
                        "basin": storm.get("binNumber"),
                    },
                )
            )
        return events


# ---------------------------------------------------------------------- ash (VA)


# Leading words of `qualifier` that are not the volcano's name. Measured on
# three captures (2026-10-25/26, 49 SIGMETs): "FUEGO", "ERUPTION MT REVENTADOR",
# "CLD MT VOLCAN PURACE", "MT VOLCAN PURACE" -- and a bare "MT" on every New
# Zealand one, whose volcano is named only in the raw text.
ASH_QUALIFIER_NOISE = {"ERUPTION", "CLD", "VA", "MT", "MOUNT"}
RE_ASH_RAW_NAME = re.compile(r"\bERUPTION\s+MT\s+(.+?)\s+(?:PSN|LOC|VA\s+CLD|OBS|FCST|SFC)\b")


def ash_volcano_name(qualifier: str | None, raw_sigmet: str | None) -> str | None:
    words = (qualifier or "").split()
    while words and words[0].upper() in ASH_QUALIFIER_NOISE:
        words.pop(0)
    if words:
        return " ".join(words).title()
    match = RE_ASH_RAW_NAME.search(" ".join((raw_sigmet or "").split()))
    return match.group(1).title() if match else None


def ash_points(coords: Any) -> list[tuple[float, float]]:
    """Every vertex of a SIGMET area, as (lat, lon).

    Two shapes are in the wild, told apart by `geom`: `"AREA"` is ONE ring, a
    list of `{lat, lon}`; `"AREAS"` is a LIST of rings. The second one took
    this source down for 15.6 hours (2026-10-25 17:21 -> 10-26 08:58 UTC,
    "'list' object has no attribute 'get'"): a Whakaari plume that AWC split
    at the antimeridian into two rings -- one of them written with lon 180.3.
    Both shapes are read, and anything else is ignored vertex by vertex.
    """
    rings = coords if coords and isinstance(coords[0], list) else [coords or []]
    points: list[tuple[float, float]] = []
    for ring in rings:
        for vertex in ring if isinstance(ring, list) else []:
            if not isinstance(vertex, dict):
                continue
            lat, lon = vertex.get("lat"), vertex.get("lon")
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                points.append((float(lat), float(lon)))
    return points


class AshSource(JsonPollSource):
    """International volcanic ash SIGMETs (Aviation Weather Center).

    A SIGMET has no event identifier: it is re-issued every six hours with a
    new serial number. The key is therefore composite (FIR + serial + start of
    validity), otherwise each re-issue would create a duplicate on the map.
    """

    name = "ash"
    kind = "poll"
    url = "https://aviationweather.gov/api/data/isigmet?format=json&hazard=VA"

    def parse_payload(self, data, now: datetime | None = None) -> list[Event]:
        now = now or utcnow()
        events: list[Event] = []
        for sigmet in data or []:
            if not isinstance(sigmet, dict):
                continue
            fir = sigmet.get("firId") or sigmet.get("icaoId")
            series = sigmet.get("seriesId") or "0"
            valid_from = sigmet.get("validTimeFrom")
            if not fir or valid_from is None:
                continue

            try:
                # this feed mixes epoch SECONDS (validTime*) and ISO Z (receiptTime)
                time = datetime.fromtimestamp(float(valid_from), tz=UTC)
            except (TypeError, ValueError, OSError):
                continue

            # the polygon gives the cloud's extent; the point is its centre
            points = ash_points(sigmet.get("coords"))
            middle = geometry.center(points)
            lat, lon = middle if middle else (None, None)
            # SIGMETs are issued for a fixed window (always 6 h on the live
            # feed): the source's own end, so a cloud is not left on the map
            # for the six hours of silence the sweep would otherwise wait.
            try:
                expires = datetime.fromtimestamp(float(sigmet["validTimeTo"]), tz=UTC)
            except (KeyError, TypeError, ValueError, OSError):
                expires = None

            event_id = f"ash:{fir}:{series}:{int(float(valid_from))}"
            if expires is not None and expires <= now:
                self.expirations.append(event_id)
                continue

            volcano = (
                ash_volcano_name(sigmet.get("qualifier"), sigmet.get("rawSigmet"))
                or "unnamed volcano"
            )
            # `top` arrives as a number on the live feed, but everything in
            # these aviation feeds is one bad day away from being a string,
            # and `(top_ft or 0) >= 25000` raises TypeError against one --
            # which, before `each`, cost the whole SIGMET cycle.
            top_ft = _number(sigmet.get("top"))
            # a plume that rises high is a dangerous plume
            severity = Severity.SEVERE if (top_ft or 0) >= 25000 else Severity.MODERATE

            events.append(
                Event(
                    id=event_id,
                    source="ash",
                    source_id=f"{fir}-{series}",
                    kind=Kind.VOLCANO,
                    time=time,
                    lat=lat,
                    lon=lon,
                    bbox=geometry.extent(points),
                    place=volcano,
                    severity=severity,
                    expires=expires,
                    alert="ash",
                    title=f"Volcanic ash -- {volcano}",
                    url="https://aviationweather.gov/gfa/#sigmet",
                    # The PLUME HEIGHT, and where the cloud is going. `top_ft`
                    # is the one number aviation reads off an ash SIGMET -- it
                    # already drives the severity above -- and it reached
                    # nobody. Feet and knots as the SIGMET writes them; nothing
                    # is converted here, because a unit this product invented
                    # would be worse than none.
                    #
                    # `dir` is a COMPASS POINT, not a bearing: measured over
                    # the 142 live SIGMETs of 2026-12-20, every one of the 119
                    # that state a direction writes "E", "NE", "ENE"... or the
                    # literal "-" for "not stated", and not one is a number.
                    # Read as degrees it was silently dropped every time.
                    # `spd` is a numeric string ("0", "5", "10").
                    details={
                        "top_ft": top_ft,
                        "base_ft": _number(sigmet.get("base")),
                        "direction": _compass(sigmet.get("dir")),
                        "speed_kt": _number(sigmet.get("spd")),
                        "fir": sigmet.get("firName"),
                    },
                    raw={
                        "fir": sigmet.get("firName"),
                        # `top` is in feet, not meters
                        "top_ft": top_ft,
                        "base_ft": sigmet.get("base"),
                        "direction": sigmet.get("dir"),
                        "speed_kt": sigmet.get("spd"),
                    },
                )
            )
        return events


# ------------------------------------------------------------------------- EONET


# EONET classifies by category; we map back to our own hazard types.
EONET_KIND = {
    "wildfires": Kind.WILDFIRE,
    "severeStorms": Kind.CYCLONE,
    "volcanoes": Kind.VOLCANO,
    "floods": Kind.FLOOD,
    "drought": Kind.DROUGHT,
    "earthquakes": Kind.EARTHQUAKE,
    "landslides": Kind.LANDSLIDE,
    "seaLakeIce": Kind.OTHER,
    "snow": Kind.STORM,
    "dustHaze": Kind.OTHER,
    "manmade": Kind.OTHER,
    "waterColor": Kind.OTHER,
    "temperatureExtremes": Kind.HEAT,
}

# EONET categories that are OBSERVATIONS OF THE ENVIRONMENT rather than
# hazards to people. Everything EONET publishes was given a flat MODERATE --
# the rung this product gives a M5 earthquake -- whatever it was. Measured on
# the live feed of 2026-08-26, that put ELEVEN drifting Antarctic icebergs
# (B22A, A76C, A81, C39, D32, D33B, D35, D33C, A83, A84, A85) at the same rank
# as a felt earthquake, in the middle of the Southern Ocean, where the nearest
# person is on a research station.
#
# They belong in the feed: this product tracks the planet, and an iceberg
# calving is a real thing that happened. They do not belong on a rung that
# means "act if you are in the area".
#
# Nothing else moves. An EONET wildfire or volcano is an event OBSERVED from
# orbit and still burning, which is exactly what `severity_for_cap` reserves
# the honest reading for -- MODERATE for an observed hazard whose exposure we
# cannot measure is the right answer, and the one this file already gave.
EONET_OBSERVATION_ONLY = {"seaLakeIce", "waterColor"}


class EonetSource(JsonPollSource):
    """NASA EONET -- ongoing natural events, observed from space.

    What it brings that nothing else here has: **wildfires** tracked as events
    (with a stable identifier and a trajectory), where FIRMS only gives hot
    pixels to cluster yourself and GDACS only sees the biggest ones. It is
    also a worldwide second opinion on storms.

    Latency: EONET aggregates sources ranging from a minute to a few hours.
    So it is not "live" in the EMSC sense, and the pipeline's `breaking` flag
    handles that by itself by looking at the event's real age.
    """

    name = "eonet"
    kind = "poll"
    # `days=14`: EONET keeps events "open" for a very long time (an unclosed
    # fire stays open for weeks after its last observation). Without this
    # bound, 250 fires, many dormant for a month, drowned the map.
    url = "https://eonet.gsfc.nasa.gov/api/v3/events?status=open&days=14&limit=200"

    def parse_payload(self, data) -> list[Event]:
        return self.each((data or {}).get("events") or [], self._build)

    def _build(self, row) -> Event | None:
        event_id = row.get("id")
        track = row.get("geometry") or []
        if not event_id or not track:
            return None

        # `geometry` is a TRAJECTORY: the last entry is the current
        # position. Taking the first would display a cyclone where it was
        # three days ago.
        last = track[-1]
        time = to_utc(last.get("date"))
        if time is None:
            return None

        coords = last.get("coordinates") or []
        lat = lon = None
        extent = None
        if last.get("type") == "Point" and len(coords) >= 2:
            lon, lat = coords[0], coords[1]
        elif coords:
            # Polygon: the point is its centre and the box is its extent,
            # BOTH through `geometry`, which knows the antimeridian. This
            # module used to average the vertices by hand -- the exact defect
            # `geometry.py` exists to close, on a feed whose bread and butter
            # is Kamchatka and the Aleutians, and a polygon spanning 179 E to
            # 179 W came out on the Greenwich meridian.
            points = geometry.coordinate_points(coords)
            middle = geometry.center(points)
            if middle:
                lat, lon = middle
            extent = geometry.extent(points)

        categories = row.get("categories") or []
        category = (categories[0] or {}).get("id") if categories else None
        kind = EONET_KIND.get(category or "", Kind.OTHER)

        magnitude = last.get("magnitudeValue")
        unit = last.get("magnitudeUnit")
        severity = Severity.INFO if category in EONET_OBSERVATION_ONLY else Severity.MODERATE
        if kind is Kind.CYCLONE and isinstance(magnitude, (int, float)):
            severity = cyclone_severity(float(magnitude), "HU" if magnitude >= 64 else "TS")

        title = row.get("title") or "EONET event"
        return Event(
            id=f"eonet:{event_id}",
            source="eonet",
            source_id=str(event_id),
            kind=kind,
            time=time,
            lat=lat,
            lon=lon,
            bbox=extent,
            magnitude=float(magnitude) if isinstance(magnitude, (int, float)) else None,
            mag_type=unit,
            place=title,
            severity=severity,
            # we query EONET with status=open: ongoing by definition
            ongoing=True,
            title=title,
            url=row.get("link"),
            raw={
                "category": category,
                "sources": [s.get("id") for s in row.get("sources") or []],
                "track_points": len(track),
            },
        )
