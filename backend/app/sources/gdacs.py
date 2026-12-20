"""GDACS -- multi-hazard feed (major quakes, cyclones, floods, volcanoes, fires).

This is what makes SOSForge more than an earthquake counter: GDACS aggregates
worldwide alerts with a level (Green/Orange/Red) already computed by the
European Commission + the UN.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from app.models.event import Event, Kind, Severity, severity_for_quake
from app.sources.base import Emit, Source

log = logging.getLogger(__name__)

NS = {
    "gdacs": "http://www.gdacs.org",
    "georss": "http://www.georss.org/georss",
    "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#",
}

EVENT_TYPE_TO_KIND = {
    "EQ": Kind.EARTHQUAKE,
    "TS": Kind.TSUNAMI,
    "TC": Kind.CYCLONE,
    "FL": Kind.FLOOD,
    "VO": Kind.VOLCANO,
    "DR": Kind.DROUGHT,
    "WF": Kind.WILDFIRE,
}

ALERT_TO_SEVERITY = {
    "green": Severity.MINOR,
    "orange": Severity.SEVERE,
    "red": Severity.EXTREME,
}


def _text(node: ET.Element, path: str) -> str | None:
    found = node.find(path, NS)
    return found.text.strip() if found is not None and found.text else None


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def parse_item(item: ET.Element) -> Event | None:
    event_id = _text(item, "gdacs:eventid") or _text(item, "guid")
    if not event_id:
        return None
    event_type = (_text(item, "gdacs:eventtype") or "").upper()
    alert = (_text(item, "gdacs:alertlevel") or "").lower()

    # No fallback to `now()`: an item whose two dates are both unreadable,
    # stamped with the moment we read it, is a year-old drought arriving as
    # breaking news above every live earthquake. It is dropped instead.
    time = _parse_date(_text(item, "gdacs:fromdate")) or _parse_date(_text(item, "pubDate"))
    if time is None:
        log.warning("gdacs: item %s has no readable date, dropped", event_id)
        return None
    # pubDate = latest GDACS publication. That is what freshness means: a
    # drought "ongoing" since July 2025 has a fromdate a year old but is not
    # current news.
    published = _parse_date(_text(item, "pubDate")) or time
    # A flood alert is a GloFAS FORECAST: its fromdate can sit a week ahead of
    # the publication ("Green flood alert in Mexico", from 5 Oct, published
    # 26 Sep). Dated at fromdate, the pipeline let it through (it is ongoing,
    # and an ongoing alert may legitimately start later), the feed sorted it
    # by date, and two forecasts sat pinned above every live earthquake for
    # eight days, each captioned "in 8 d". What GDACS actually did at
    # `published` is publish the alert: that is the event, so that is its time.
    if time > published:
        time = published

    lat = lon = None
    point = _text(item, "georss:point")
    if point:
        try:
            lat_s, lon_s = point.split()
            lat, lon = float(lat_s), float(lon_s)
        except ValueError:
            lat = lon = None
    if lat is None:
        try:
            lat = float(_text(item, "geo:lat") or "")
            lon = float(_text(item, "geo:long") or "")
        except (TypeError, ValueError):
            lat = lon = None

    title = _text(item, "title") or "GDACS alert"
    country = _text(item, "gdacs:country")
    kind = EVENT_TYPE_TO_KIND.get(event_type, Kind.OTHER)

    # gdacs:severity carries the numeric value in the `value` ATTRIBUTE; the
    # text ("Magnitude 5.8M, Depth:54.7km") is meant for a human. The unit
    # changes with the type: M for a quake, km/h for a cyclone, ha for a fire.
    severity_node = item.find("gdacs:severity", NS)
    severity_value: float | None = None
    severity_unit = None
    severity_text = None
    if severity_node is not None:
        severity_unit = severity_node.get("unit")
        severity_text = (severity_node.text or "").strip() or None
        try:
            severity_value = float(severity_node.get("value") or "")
        except (TypeError, ValueError):
            severity_value = None

    # The number GDACS exists to compute. It was parsed into `raw` and
    # nothing ever read it, so the one source here that estimates HOW MANY
    # PEOPLE ARE EXPOSED published a colour and a title instead.
    population = _text(item, "gdacs:population")
    population_node = item.find("gdacs:population", NS)
    exposed = None
    if population_node is not None:
        try:
            exposed = int(float(population_node.get("value") or ""))
        except (TypeError, ValueError):
            exposed = None

    # `gdacs:todate` was never read at all, although every one of the 43
    # `iscurrent=false` items of 2026-10-26 carried a past one. It is the
    # event's own stated end: an alert that has run its course now leaves on
    # its own word instead of waiting six hours for silence to notice.
    #
    # Only when GDACS states it AHEAD of its own publication, which is the
    # one reading that cannot hurt: the live red cyclone ARNAB-26 was
    # published at 01:51 with `todate` 12:00 the same day -- a real end, two
    # hours of warning. An item re-published AFTER its own `todate` is
    # contradicting itself; there `iscurrent` is the field that speaks (and
    # `select` already withdraws it when it says false), and setting an
    # expiry already in the past would retire a live alert on a stale field.
    stated_end = _parse_date(_text(item, "gdacs:todate"))
    expires = stated_end if stated_end is not None and stated_end > published else None

    return Event(
        # a GDACS event has several episodes: keep the eventid as the key so
        # successive episodes update the same entry.
        id=f"gdacs:{event_type}{event_id}",
        source="gdacs",
        source_id=f"{event_type}{event_id}",
        kind=kind,
        time=time,
        updated_at=published,
        lat=lat,
        lon=lon,
        magnitude=severity_value if kind is Kind.EARTHQUAKE else None,
        mag_type=severity_unit if kind is Kind.EARTHQUAKE else None,
        place=country or title,
        country=country,
        severity=_severity(kind, alert, severity_value, severity_text),
        # GDACS itself says whether the event is still current
        ongoing=(_text(item, "gdacs:iscurrent") or "").lower() == "true",
        expires=expires,
        alert=alert or None,
        tsunami=kind is Kind.TSUNAMI,
        title=title,
        url=_text(item, "link"),
        details={
            # the exposure estimate, and GDACS's own words for the severity
            "population_exposed": exposed,
            "source_severity_text": severity_text or population or None,
            # `severity_value` was mapped to `magnitude` for a quake and
            # DISCARDED for everything else -- so a cyclone's wind in km/h,
            # a wildfire's burnt area in hectares and a flood's magnitude all
            # vanished, with their units, on the one source that publishes
            # them in a machine-readable attribute.
            "source_severity_value": severity_value if kind is not Kind.EARTHQUAKE else None,
            "source_severity_unit": severity_unit if kind is not Kind.EARTHQUAKE else None,
            "episode": _text(item, "gdacs:episodeid"),
        },
        raw={
            "alertlevel": alert,
            "eventtype": event_type,
            "episode": _text(item, "gdacs:episodeid"),
            "iscurrent": _text(item, "gdacs:iscurrent"),
            "severity": severity_text,
            "severity_unit": severity_unit,
            "population": _text(item, "gdacs:population"),
            "published": published.isoformat(),
        },
    )


RE_GDACS_DEPTH = re.compile(r"Depth:\s*([\d.]+)\s*km", re.IGNORECASE)


def _severity(kind: Kind, alert: str, magnitude: float | None, text: str | None) -> Severity:
    """GDACS's colour, and for a quake the product's own depth rule too.

    GDACS green means "no significant humanitarian impact expected", not "a
    small quake": a green M5.8 was graded MINOR, below what every seismic
    source here gives the same event (lane Q, 2026-10-27). The colour still
    promotes (an orange M5 stays SEVERE); it no longer demotes. The depth is
    only in the human text ("Magnitude 5.8M, Depth:54.7km").
    """
    severity = ALERT_TO_SEVERITY.get(alert, Severity.INFO)
    if kind is not Kind.EARTHQUAKE:
        return severity
    match = RE_GDACS_DEPTH.search(text or "")
    by_quake = severity_for_quake(magnitude, float(match.group(1)) if match else None)
    ladder = list(Severity)
    return max(severity, by_quake, key=ladder.index)


def is_relevant(event: Event, max_age_days: float) -> bool:
    """The full GDACS feed is ~400 entries, ~344 of which are green fires plus
    droughts open for a year. Unfiltered, it drowns quakes and tsunamis in
    noise. Rule: keep everything orange/red (that is GDACS's whole point), and
    green only if it was just published.
    """
    if event.severity in (Severity.SEVERE, Severity.EXTREME):
        return True
    reference = event.updated_at or event.time
    age_days = (datetime.now(UTC) - reference).total_seconds() / 86400.0
    return age_days <= max_age_days


class GdacsSource(Source):
    name = "gdacs"
    kind = "poll"

    def __init__(
        self,
        url: str = "https://www.gdacs.org/xml/rss.xml",
        poll_seconds: float = 120.0,
        max_age_days: float = 3.0,
    ):
        super().__init__()
        self.url = url
        self.poll_seconds = poll_seconds
        self.max_age_days = max_age_days

    def select(self, items: list[ET.Element]) -> list[Event]:
        """The items this source publishes.

        An item GDACS itself marks `iscurrent=false` is over, and is withdrawn
        rather than published. `is_relevant` keeps every orange and red item
        whatever its age, and the pipeline lets a severe non-quake past the
        horizon -- so on 2026-10-26 four ORANGE droughts GDACS had closed on
        the 24th (one open since December 2025) were displayed as severe and
        ongoing, re-listed every cycle, and never swept. Measured on that
        feed (341 items): every one of the 43 `iscurrent=false` items has a
        `todate` in the past. Of the 76 the old rule published, this removes
        11 and nothing else: those four droughts, six green fires GDACS had
        closed, and the closed red M7 in China (which the pipeline then cut
        anyway, as a quake past the horizon).
        """
        events: list[Event] = []
        for item in items:
            event = parse_item(item)
            if event is None:
                continue
            if (event.raw.get("iscurrent") or "").strip().lower() == "false":
                self.expirations.append(event.id)
                continue
            if is_relevant(event, self.max_age_days):
                events.append(event)
        return events

    async def run(self, emit: Emit) -> None:
        headers = {"User-Agent": "SOSForge/1.0 (+https://soclose.co)"}
        # gdacs.org serves 1.2 MB of RSS and regularly takes 60s to respond:
        # a short timeout would fail the source on every cycle.
        async with httpx.AsyncClient(
            timeout=120.0, headers=headers, follow_redirects=True
        ) as client:
            while True:
                try:
                    resp = await client.get(self.url)
                    resp.raise_for_status()
                    root = ET.fromstring(resp.text)
                    items = root.findall(".//item")
                    events = self.select(items)
                    for event in events:
                        await emit(event)
                    await self.flush_retractions()
                    self.health.ok(len(events))
                    log.debug("gdacs: %d items, %d kept", len(items), len(events))
                except Exception as exc:
                    self.health.fail(exc)
                    log.warning("gdacs poll: %s", exc)
                await asyncio.sleep(self.poll_seconds)
