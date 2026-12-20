"""What each source lets us do, and the credit it requires in return.

Reading all 34 sources is free. **Redistributing them is not, and it is not
uniform.** `tasks/spec-licences-sources.md` quotes every licence verbatim with
the date it was read; this module is that audit in a form the product can
serve. The strings here are COPIED from it. Never re-derive a credit from the
agency's type -- the audit exists because the obvious answer is wrong for
several of them, and a credit that is merely plausible is a defective
attribution, which is a licence breach in its own right.

Three things this module is for:

1. **The reader.** Twelve sources require attribution. Before this existed the
   live feed showed none: `/api/sources` carried health and nothing else, while
   the place report and the climate panel both carried a proper
   "Attribution and licence" block. The feed is the product; it was the one
   surface with no credit on it.
2. **Disclosing modification.** GDACS, JMA and Meteoalarm each require that
   changes be indicated, and this product re-derives severity, dedupes across
   sources and withdraws events the agency still lists. `modified` says so per
   source, so our editorial judgement reads as ours with the agency's own
   category still visible.
3. **The paid tier.** `commercial` is the audit's verdict, unchanged. Twelve
   rows are not sellable as polled. Nothing in the product reads this field to
   gate anything yet -- it is here so that the question is answered in code
   before someone answers it from memory.

`CREDIT_UNCHANGED_SINCE` is deliberately absent: a licence is re-read, not
cached. The read dates live in the audit, next to the quotes they belong to.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# "yes"      -- commercial redistribution explicitly permitted
# "no"       -- explicitly forbidden, or permitted only for non-commercial use
# "unknown"  -- no grant and no prohibition found. Absence of a prohibition is
#               NOT a grant: the audit treats these as non-commercial until an
#               agency confirms otherwise in writing.
Commercial = Literal["yes", "no", "unknown"]


@dataclass(frozen=True)
class SourceLicence:
    """One agency's terms, as read, not as guessed."""

    licence: str
    """Short name of the instrument, e.g. "CC BY 4.0", "OGL v3",
    "US Government work (public domain)", "terms not found"."""

    credit: str | None
    """The attribution to show, verbatim where the agency publishes wording.
    `None` means no credit is required -- not that none is welcome."""

    terms_url: str
    """Where the quotes in the audit came from."""

    commercial: Commercial
    """May this be redistributed commercially? The audit's verdict."""

    modified: bool = True
    """Do we change the agency's own output? True for every feed we re-derive
    severity on, dedupe across sources, or withdraw events from -- which is
    nearly all of them. CC BY and the JMA/GDACS/Meteoalarm terms require that
    this be disclosed."""

    note: str | None = None
    """The one caveat that bites whoever ships a paid tier or a white-label."""


# -- The table. Keys are `app.sources.base.SOURCE_LABELS` keys, exactly. ------
#
# Meteoalarm's credit carries an EN DASH (U+2013), not a hyphen and not the
# em dash this project bans elsewhere. It is published that way and the audit
# says to reproduce the codepoint, so it stays.

LICENCES: dict[str, SourceLicence] = {
    "emsc": SourceLicence(
        licence="CC BY 4.0",
        credit="EMSC-CSEM SeismicPortal, https://www.seismicportal.eu",
        terms_url="https://www.seismicportal.eu/terms.html",
        commercial="yes",
        note=(
            "Per-event records are CC BY 4.0, but EMSC reserves 'the internal "
            "databases as such' against 'bulk-copying a database': a history "
            "export is not covered by the grant the live feed is."
        ),
    ),
    "felt": SourceLicence(
        licence="CC BY 4.0",
        credit="EMSC-CSEM SeismicPortal felt reports, https://www.seismicportal.eu",
        terms_url="https://www.seismicportal.eu/terms.html",
        commercial="yes",
        note=(
            "The felt-report service publishes no terms page of its own "
            "(/testimonies-ws.html is 404). It is covered by the EMSC sentence "
            "that names it: 'the data collected from felt reports and comments "
            "shared on the EMSC platforms [...] is licensed under Creative "
            "Commons Attribution 4.0 International (CC BY 4.0)'."
        ),
    ),
    "usgs": SourceLicence(
        licence="US Government work (public domain)",
        credit="Credit: U.S. Geological Survey",
        terms_url="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
        commercial="yes",
        note=(
            "Credit is asked, not imposed. The USGS identifier is trademarked: "
            "a text credit is fine, the federal logo in product chrome is not."
        ),
    ),
    "tsunami": SourceLicence(
        licence="US Government work (public domain)",
        credit=None,
        terms_url="https://www.weather.gov/disclaimer",
        commercial="yes",
    ),
    "gdacs": SourceLicence(
        licence="CC BY 4.0 (European Commission reuse decision)",
        credit="© European Union, European Commission JRC / GDACS, with changes indicated",
        terms_url="https://www.gdacs.org/About/disclaimer.aspx",
        commercial="yes",
        note=(
            "The notice covers EU-owned content (alert level, impact estimate, "
            "episode records). The third-party inputs GDACS relays are not "
            "licensed by it."
        ),
    ),
    "nws": SourceLicence(
        licence="US Government work (public domain)",
        credit=None,
        terms_url="https://www.weather.gov/disclaimer",
        commercial="yes",
        note=(
            "No credit string required, but a paid archive 'consisting "
            "predominantly of' NWS material needs the 15 U.S.C. § 403 notice. "
            "The identifying User-Agent is mandatory and NWS says it will "
            "become an API key."
        ),
    ),
    "volcano": SourceLicence(
        licence="terms not found",
        credit=(
            "USGS Hazard Notification System (HANS); volcano positions from the "
            "Smithsonian Global Volcanism Program"
        ),
        terms_url="https://volcanoes.usgs.gov/vhp/notifications.html",
        commercial="unknown",
        note=(
            "No reuse grant found for the Smithsonian GVP Holocene catalogue "
            "this joins against. Treat as non-commercial until confirmed."
        ),
    ),
    "jma": SourceLicence(
        licence="JMA website terms of use",
        credit="出典：気象庁ホームページ（当該ページのURL）",
        terms_url="https://www.jma.go.jp/jma/kishou/info/coment.html",
        commercial="yes",
        note=(
            "Editing is permitted but must be stated as such. Japan's "
            "Meteorological Service Act art. 23 governs the warnings "
            "themselves: a white-label without the JMA credit is a regulatory "
            "problem, not merely a licence one."
        ),
    ),
    "bmkg": SourceLicence(
        licence="no licence published",
        credit="Badan Meteorologi, Klimatologi, dan Geofisika (BMKG)",
        terms_url="https://www.bmkg.go.id/",
        commercial="no",
        note="Attribution alone is not enough: commercial purposes are not granted.",
    ),
    "geonet": SourceLicence(
        licence="CC BY 3.0 NZ",
        credit=(
            "We acknowledge the New Zealand GeoNet programme and its sponsors "
            "NHC, Earth Sciences NZ, LINZ, NEMA and MBIE for providing "
            "data/images used in this study."
        ),
        terms_url="https://www.geonet.org.nz/policy",
        commercial="yes",
        note=(
            "CC BY 3.0 NZ, not 4.0: 3.0 carries no explicit sui-generis "
            "database-rights grant. The copyright holder is mid-rebrand -- the "
            "live policy page says Earth Sciences New Zealand."
        ),
    ),
    "ingv": SourceLicence(
        licence="CC BY 4.0",
        credit="Istituto Nazionale di Geofisica e Vulcanologia (INGV), CC BY 4.0",
        terms_url="https://terremoti.ingv.it/",
        commercial="yes",
        note="The cleanest row in the audit: plain CC BY 4.0, no database carve-out, no NC clause.",
    ),
    "afad": SourceLicence(
        licence="terms not found",
        credit="AFAD Turkey",
        terms_url="https://deprem.afad.gov.tr/",
        commercial="unknown",
        note="No grant, no prohibition, nothing. Absence of a prohibition is not a grant.",
    ),
    "nhc": SourceLicence(
        licence="US Government work (public domain)",
        credit=None,
        terms_url="https://www.weather.gov/disclaimer",
        commercial="yes",
    ),
    "ash": SourceLicence(
        licence="US Government work (public domain) for US-issued; terms not found for the relays",
        credit="NOAA/NWS Aviation Weather Center",
        terms_url="https://aviationweather.gov/",
        commercial="unknown",
        note=(
            "What we actually ship is mostly FOREIGN-issued SIGMETs the AWC "
            "relays, and those carry no grant we could read. WMO Resolution 40 "
            "Annex 1 argues for free exchange of warnings but is not a licence."
        ),
    ),
    "geofon": SourceLicence(
        licence="CC BY 4.0",
        credit=(
            "Event locations were obtained from the GEOFON program of the GFZ "
            "Helmholtz Centre for Geosciences using data from the GEVN partner "
            "networks"
        ),
        terms_url="https://geofon.gfz.de/eqinfo/faq/",
        commercial="yes",
        note=(
            "GFZ renamed: it is 'GFZ Helmholtz Centre for Geosciences'. The old "
            "'GFZ German Research Centre for Geosciences' appears nowhere on the "
            "live site, and a stale credit is a defective attribution. GEOFON "
            "also asks for no more than one query a minute; ours is at the line."
        ),
    ),
    "eonet": SourceLicence(
        licence="NASA open data (no restriction, attribution requested)",
        credit="NASA Earth Observatory Natural Event Tracker (EONET)",
        terms_url="https://eonet.gsfc.nasa.gov/",
        commercial="yes",
        note=(
            "Branding restriction that bites a white-label: credit NASA as the "
            "source, never place the insignia or logotype in a paid UI or in "
            "marketing."
        ),
    ),
    "meteoalarm": SourceLicence(
        licence="EUMETNET MeteoAlarm terms (redistribution permitted)",
        credit="EUMETNET – MeteoAlarm",
        terms_url="https://meteoalarm.org/en/live/page/disclaimer",
        commercial="yes",
        note=(
            "We merge ~38 countries, so the multi-country credit applies; a "
            "single-country view must name that NMHS instead. The licence also "
            "imposes a hard freshness condition -- an operationally "
            "redistributed warning must reach the reader on average under five "
            "minutes and never over ten -- so a lagging poller is a breach, not "
            "merely stale data."
        ),
    ),
    "wmo": SourceLicence(
        licence="WMO Severe Weather Information Centre terms",
        credit="WMO Severe Weather Information Centre, and the issuing NMHS named on each alert",
        terms_url="https://severeweather.wmo.int/",
        commercial="no",
        note=(
            "The one permissive sentence covers display by media and other "
            "websites, not resale. The issuing service's own terms still apply "
            "underneath."
        ),
    ),
    "jma_eew": SourceLicence(
        licence="JMA terms, via the Wolfx relay",
        credit="出典：気象庁ホームページ（当該ページのURL）, relayed by Wolfx",
        terms_url="https://www.jma.go.jp/jma/kishou/info/coment.html",
        commercial="no",
        note=(
            "Showing an EEW to our own end users is the intended use; reselling "
            "the relayed stream is not. Treat as non-commercial."
        ),
    ),
    "cenc": SourceLicence(
        licence="terms not found",
        credit="China Earthquake Networks Center (CENC), relayed by Wolfx",
        terms_url="https://news.ceic.ac.cn/",
        commercial="unknown",
        note="No grant found, on top of a third-party relay we do not control.",
    ),
    "aftershock": SourceLicence(
        licence="US Government work (public domain)",
        credit="Credit: U.S. Geological Survey",
        terms_url="https://earthquake.usgs.gov/data/oaf/",
        commercial="yes",
        note="Agency-wide policy applies; no product-specific terms were found.",
    ),
    "space": SourceLicence(
        licence="US Government work (public domain)",
        credit=None,
        terms_url="https://www.swpc.noaa.gov/content/disclaimer",
        commercial="yes",
    ),
    "jma-tsunami": SourceLicence(
        licence="JMA website terms of use",
        credit="出典：気象庁ホームページ（当該ページのURL）",
        terms_url="https://www.jma.go.jp/jma/kishou/info/coment.html",
        commercial="yes",
        note=(
            "A tsunami advisory is the paradigm 警報 under art. 23: this is the "
            "row where a white-label without the JMA credit is a regulatory "
            "problem."
        ),
    ),
    "ssn": SourceLicence(
        licence="contested",
        credit="Servicio Sismológico Nacional (SSN), UNAM, Mexico",
        terms_url="http://www.ssn.unam.mx/",
        commercial="no",
        note="Treat as non-commercial until UNAM confirms otherwise in writing.",
    ),
    "nrcan": SourceLicence(
        licence="OGL Canada for the dataset record; the live FDSN service's own terms differ",
        credit="Earthquakes Canada, Natural Resources Canada",
        terms_url="https://www.earthquakescanada.nrcan.gc.ca/",
        commercial="no",
        note=(
            "Not sellable as polled: the OGL covers a dataset record, not the "
            "live service we actually read."
        ),
    ),
    "noa": SourceLicence(
        licence="attribution arguable, not confirmed",
        credit="National Observatory of Athens, Institute of Geodynamics",
        terms_url="https://bbnet.gein.noa.gr/",
        commercial="no",
        note="Not sellable until confirmed in writing.",
    ),
    "phivolcs": SourceLicence(
        licence="terms not found, with a documented adverse position",
        credit="Philippine Institute of Volcanology and Seismology (PHIVOLCS)",
        terms_url="https://earthquake.phivolcs.dost.gov.ph/",
        commercial="unknown",
    ),
    "igp": SourceLicence(
        licence="no commercial grant",
        credit="Instituto Geofísico del Perú (IGP)",
        terms_url="https://ultimosismo.igp.gob.pe/",
        commercial="no",
        note=(
            "Separately, and not a licence point: "
            "ultimosismo.igp.gob.pe/robots.txt carries Disallow: /api/, and the "
            "endpoint we poll is inside it. The operator is asking automated "
            "clients off that path."
        ),
    ),
    "geonet-volcano": SourceLicence(
        licence="CC BY 3.0 NZ",
        credit=(
            "We acknowledge the New Zealand GeoNet programme and its sponsors "
            "NHC, Earth Sciences NZ, LINZ, NEMA and MBIE for providing "
            "data/images used in this study."
        ),
        terms_url="https://www.geonet.org.nz/policy",
        commercial="yes",
        note=(
            "Separately, and not a licence point: api.geonet.org.nz/robots.txt "
            "carries Disallow: /news/, and this source polls /news/geonet. The "
            "/volcano/val path it mainly needs is not disallowed."
        ),
    ),
    "imo": SourceLicence(
        licence="CC BY 4.0",
        credit="Veðurstofa Íslands / Icelandic Meteorological Office (vedur.is) -- CC BY 4.0",
        terms_url="https://api.vedur.is/quakes/openapi.json",
        commercial="yes",
        note=(
            "PROVISIONAL. The licence is declared by the API's own OpenAPI "
            "document, but the termsOfService page it names "
            "(en.vedur.is/about-imo/the-web/conditions) could not be read on "
            "2026-12-20 -- four attempts, two timeouts and a 504 from the "
            "origin. It could add conditions on top of CC BY."
        ),
    ),
    "imo-volcano": SourceLicence(
        licence="CC BY 4.0",
        credit="Veðurstofa Íslands / Icelandic Meteorological Office (vedur.is) -- CC BY 4.0",
        terms_url="https://api.vedur.is/quakes/openapi.json",
        commercial="yes",
        note="Same grant and the same provisional flag as the quake API.",
    ),
    "jma-volcano": SourceLicence(
        licence="JMA website terms of use",
        credit="出典：気象庁ホームページ（当該ページのURL）",
        terms_url="https://www.jma.go.jp/jma/kishou/info/coment.html",
        commercial="yes",
        note="Art. 23 applies, as for the other JMA warning products.",
    ),
    "ncs": SourceLicence(
        licence="two official positions, neither a clear grant",
        credit="National Center for Seismology (NCS), Ministry of Earth Sciences, India",
        terms_url="https://riseq.seismo.gov.in/",
        commercial="no",
        note="On the conservative read a commercial SaaS must take, non-commercial only.",
    ),
    "usdm": SourceLicence(
        licence="NDMC permission statement (commercial use authorized)",
        credit=(
            "The U.S. Drought Monitor is jointly produced by the National "
            "Drought Mitigation Center at the University of Nebraska-Lincoln, "
            "the U.S. Department of Agriculture, the National Oceanic and "
            "Atmospheric Administration and NASA. Data courtesy of NDMC, via "
            "https://droughtmonitor.unl.edu."
        ),
        terms_url="https://droughtmonitor.unl.edu/About/Permission.aspx",
        commercial="yes",
        note=(
            "The only row that explicitly names commercial entities as "
            "authorized, and the only one asserting copyright in a footer. The "
            "credit is mandatory ('must'), unlike the USGS 'we ask'."
        ),
    ),
    "ukea": SourceLicence(
        licence="OGL v3",
        credit=(
            "this uses Environment Agency flood and river level data from the "
            "real-time data API (Beta)"
        ),
        terms_url="http://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
        commercial="yes",
        note=(
            "Reproduce the string exactly as published: lower-case initial 't', "
            "trailing '(Beta)'. OGL expressly allows the EPSG:27700 conversion "
            "we do."
        ),
    ),
}


def licence_for(name: str) -> SourceLicence | None:
    """The terms for one registry key, or None if the key is unknown."""
    return LICENCES.get(name)


def licence_payload(name: str) -> dict[str, object] | None:
    """What `/api/sources` serves for one source, or None for an unknown key."""
    lic = LICENCES.get(name)
    if lic is None:
        return None
    return {
        "licence": lic.licence,
        "credit": lic.credit,
        "terms_url": lic.terms_url,
        "commercial": lic.commercial,
        "modified": lic.modified,
        "note": lic.note,
    }
