"""Volcanoes -- USGS HANS (alert levels) + Smithsonian catalog (coordinates).

HANS `getElevatedVolcanoes` lists the US volcanoes currently on alert with
their aviation color code and level, but **without coordinates**. The
Smithsonian (GVP) Holocene catalog provides lat/lon by `Volcano_Number`, which
is the same key as HANS's `vnum`. The catalog is loaded once at startup and
joined on.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

import httpx

from app.models.event import Event, Kind, Severity
from app.sources.base import Emit, Source

log = logging.getLogger(__name__)

HANS_URL = "https://volcanoes.usgs.gov/hans-public/api/volcano/getElevatedVolcanoes"
GVP_URL = (
    "https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows"
    "?service=WFS&version=1.0.0&request=GetFeature"
    "&typeName=GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes"
    "&outputFormat=application/json"
    "&propertyName=Volcano_Number,Volcano_Name,Latitude,Longitude,Country"
)

# aviation color code: GREEN normal, YELLOW unrest, ORANGE likely or minor
# eruption, RED major eruption ongoing or imminent
COLOR_SEVERITY = {
    "GREEN": Severity.INFO,
    "YELLOW": Severity.MODERATE,
    "ORANGE": Severity.SEVERE,
    "RED": Severity.EXTREME,
    "UNASSIGNED": Severity.INFO,
}


def _parse_sent(value: str | None) -> datetime | None:
    """No fallback to `now()`: a 2019 volcanic notice stamped with the moment
    we read it is `breaking: true` at the top of the feed, which is the feed
    lying about its own freshness. The row is dropped instead."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return None


class VolcanoSource(Source):
    name = "volcano"
    kind = "poll"

    def __init__(self, poll_seconds: float = 300.0):
        super().__init__()
        self.poll_seconds = poll_seconds
        self._catalog: dict[str, tuple[float, float, str | None]] = {}
        # Ids this source published last cycle. HANS has NO lift channel:
        # `getElevatedVolcanoes` returns the volcanoes currently on alert and
        # a volcano lowered back to GREEN simply stops being in the list.
        # With nothing watching the list shrink, an ORANGE marker sat on the
        # map for the full six hours the silence sweep waits -- on a product
        # whose rule is that the feed never lies about what is in force.
        # `jma_volcano.py` already does this properly, through `self.lifts`.
        self._listed: set[str] = set()

    async def _load_catalog(self, client: httpx.AsyncClient) -> None:
        if self._catalog:
            return
        try:
            resp = await client.get(GVP_URL, timeout=60.0)
            resp.raise_for_status()
            for feature in (resp.json() or {}).get("features") or []:
                props = feature.get("properties") or {}
                vnum = props.get("Volcano_Number")
                lat, lon = props.get("Latitude"), props.get("Longitude")
                if vnum is None or lat is None or lon is None:
                    continue
                self._catalog[str(vnum)] = (float(lat), float(lon), props.get("Country"))
            log.info("volcano catalog loaded: %d entries", len(self._catalog))
            self.health.feed_ok("gvp-catalogue")
        except Exception as exc:
            # without the catalog we lose the coordinates, not the alert itself
            # -- but every volcano then lands off the map while the source
            # shows green, so it is reported, and retried every cycle until it
            # loads (it used to be tried once, at startup, and never again).
            self.health.feed_failed("gvp-catalogue", exc)
            log.warning("volcano catalog unavailable (%s), alerts without position", exc)

    # An observatory whose volcanoes are not in the 50 states. The Smithsonian
    # catalogue says "United States" for Ahyi Seamount, and the flag showed
    # the US where the right one is the Northern Mariana Islands' (lane Q,
    # 2026-10-27). HANS names the observatory in every row.
    TERRITORY = {"nmi": ("Northern Mariana Islands", "MP")}

    def parse(self, row: dict) -> Event | None:
        vnum = str(row.get("vnum") or "")
        identifier = row.get("notice_identifier") or vnum
        if not identifier:
            return None

        time = _parse_sent(row.get("sent_utc"))
        if time is None:
            log.warning("volcanoes: notice %s has no readable time, dropped", identifier)
            return None

        color = (row.get("color_code") or "UNASSIGNED").upper()
        level = (row.get("alert_level") or "").upper()
        name = row.get("volcano_name") or "unknown volcano"
        lat, lon, country = self._catalog.get(vnum, (None, None, None))
        country_code = None
        territory = self.TERRITORY.get(str(row.get("obs_abbr") or "").strip().lower())
        if territory:
            country, country_code = territory

        return Event(
            # Key = the VOLCANO, not the bulletin. Each new bulletin for the
            # same volcano must update the existing entry: otherwise bulletins
            # piled up as stacked markers, and since a volcanic alert is
            # "ongoing" (never cut off by the horizon), the old ones never
            # left.
            id=f"volcano:{vnum or identifier}",
            source="volcano",
            source_id=vnum or identifier,
            kind=Kind.VOLCANO,
            time=time,
            lat=lat,
            lon=lon,
            place=name,
            country=country,
            country_code=country_code,
            severity=COLOR_SEVERITY.get(color, Severity.INFO),
            # getElevatedVolcanoes only returns volcanoes currently on alert
            ongoing=True,
            alert=color.lower(),
            title=f"{name} -- alert {level or color} ({row.get('obs_abbr', '').upper()})",
            url=row.get("notice_url"),
            # The aviation colour code and the ground alert level, as fields
            # rather than as words inside a title string. These are the two
            # numbers an airline and a resident respectively act on, and the
            # only way to read either was to parse our own sentence.
            details={
                "color_code": color,
                "alert_level": level or None,
                "observatory": row.get("obs_fullname"),
                "notice_type": row.get("notice_type_cd"),
            },
            raw={
                "notice": identifier,
                "color_code": color,
                "alert_level": level,
                "observatory": row.get("obs_fullname"),
                "notice_type": row.get("notice_type_cd"),
            },
        )

    async def run(self, emit: Emit) -> None:
        headers = {"User-Agent": "SOSForge/1.0 (+https://soclose.co)"}
        async with httpx.AsyncClient(
            timeout=30.0, headers=headers, follow_redirects=True
        ) as client:
            while True:
                # a no-op once loaded
                await self._load_catalog(client)
                try:
                    resp = await client.get(HANS_URL)
                    resp.raise_for_status()
                    rows = resp.json() or []
                    events = self.each(rows, self.parse)
                    self.lift_absent({event.id for event in events})
                    for event in events:
                        await emit(event)
                    await self.flush_retractions()
                    self.health.ok(len(events))
                except Exception as exc:
                    self.health.fail(exc)
                    log.warning("volcanoes: %s", exc)
                await asyncio.sleep(self.poll_seconds)

    def lift_absent(self, listed: set[str]) -> None:
        """A volcano that has left the elevated list is back to normal.

        This is the ONLY statement HANS makes about a de-escalation, so it
        has to be read from the list itself -- and only once the list has
        actually been read: a cycle that returned nothing never reaches here,
        because a failed fetch is not the USGS saying every volcano is calm.
        """
        for event_id in self._listed - listed:
            self.lifts.append(event_id)
        self._listed = listed
