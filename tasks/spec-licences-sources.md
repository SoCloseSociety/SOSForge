# spec-licences-sources -- may we SELL this?

Lane T, round 3, read 2026-12-20. Every licence below was read from the
rights-holder's own page **this session**. Nothing here is inferred from the
organisation's type: "it is a government agency, so it must be public domain"
is exactly the reasoning that gets a company sued, and it is wrong for at
least five rows in this table.

## Why this file exists

The owner asked about monetisation. Two peer sessions established that there is
no fleet credit system and that this is the owner's decision. Selling the API,
selling the history and shipping a white-label all do the same thing legally --
they **resell the data** -- so the only honest basis for that conversation is
how many of the live sources permit commercial reuse.

Scope: the 33 sources enabled by default. `backend/app/sources/registry.py`
registers 34; UKEA ships off, so it is listed at the end, outside the count.

## The number

**20 of the 33 are sellable. 13 are not.**

"Sellable" is defined narrowly and on purpose: *the terms we read permit
commercial redistribution of the data as we actually poll it, with at most an
attribution condition.* Anything that needs prior written permission, anything
non-commercial, and anything whose terms could not be found is **not**
sellable. "No prohibition found" is not a grant.

**The 13 that are NOT sellable:**

| source | why |
|---|---|
| `volcano` | Smithsonian GVP terms unreadable (HTTP 403 from every route tried); GVP is the only coordinate source for the US alert levels |
| `bmkg` | commercial use, repackaging AND third-party integration each need written permission from BMKG |
| `afad` | no terms of any kind exist, on an undocumented `apiv2` path |
| `ash` | the SIGMETs we actually ship are foreign-issued and relayed; AWC licenses nothing about relayed content |
| `wmo` | WMO's own copyright page withholds the right to "resell, redistribute, compile" |
| `jma_eew` | Wolfx requires prior permission to redistribute `jma_eew`, however obtained |
| `cenc` | CEIC publishes no grant at all, under a statutory unified-release regime |
| `ssn` | UNAM's Aviso Legal says "con fines no lucrativos"; its own Terms of Free Use say the opposite |
| `nrcan` | the polled URLs invoke canada.ca terms: commercial redistribution needs prior written permission |
| `noa` | the one CC BY line is unscoped and on a different host; the institute's catalogue site says reuse is "permitted after approval" |
| `phivolcs` | PHIVOLCS's own data policy: "Redistribution or charging for access to DOST-PHIVOLCS data is prohibited" |
| `igp` | IGP licenses its seismic products CC BY-**NC-ND** 4.0, and our path sits inside its `Disallow: /api/` |
| `ncs` | two official Government of India pages contradict each other; the restrictive one is titled "Terms of Use" |

**Four of those 13 are one email away from green**, and that email is cheap:
AFAD, NRCan, NOA and PHIVOLCS have no adverse *copyright* finding, only an
absent or contradictory statement. NRCan is the easiest -- its own
`open.canada.ca` dataset record already says Open Government Licence.

**Six of the 13 are not fixable by asking**: BMKG (a non-tax state revenue
regime), CEIC (statutory), IGP (a published NC-ND licence), SSN (a published
non-profit clause), WMO (a published no-resale clause), and Wolfx's `jma_eew`
(permission is possible but it is a single-person relay with no SLA).

**Every one of the 20 sellable sources carries conditions.** Fourteen carry a
MANDATORY credit string, reproduced verbatim below. None may be used in a way
that implies the issuer endorses the product, and none permits the issuer's
logo in product chrome.

**Three conditions bite the product shape, not just the footer:**

1. **EMSC reserves the database as such.** Per-event records are CC BY 4.0, but
   "bulk-copying a database" needs prior written permission. A *history resale*
   tier is precisely that. API resale is fine; selling the archive is not.
2. **Meteoalarm and the Met Office both impose a hard freshness condition**: an
   operationally redistributed warning must reach the reader on average under
   five minutes and never over ten. That is a licence term, so a paused or
   lagging poller is a licence breach, not just stale data. It happens to be
   the product's own first rule as well.
3. **Several sources require that modification be disclosed.** GDACS (CC BY
   "indicate changes"), JMA (a separate 編集・加工 statement) and Meteoalarm
   (the unmodified original must travel with the modified copy). SOSForge
   re-derives severity, dedupes across sources and withdraws events the agency
   still lists -- all modification. Our editorial judgement must read as ours,
   with the agency's own category still visible.

---

## The table

Columns: the endpoint we poll; the terms, quoted verbatim, with the URL and the
read date; the verdict; what breaks if the verdict is wrong.

### 1. `emsc` -- EMSC / seismicportal.eu

- **Endpoint**: `wss://www.seismicportal.eu/standing_order/websocket`; felt reports via `https://www.seismicportal.eu/testimonies-ws/api/search`
- **Terms** (`https://www.seismicportal.eu/terms.html`, read 2026-12-20):
  > "Datasets and products downloaded from our data services are provided under the Creative Commons Attribution 4.0 International (CC BY 4.0) license, which permits reuse, including commercial use, as long as there is attribution."

  > "The website itself (including its design, text, software and layout), the data services, and the internal databases as such are not covered by the CC BY 4.0 license and remain protected by copyright. Reproducing or redistributing them in whole or in substantial part, for example mirroring the site or bulk-copying a database, requires prior written permission from EMSC-CSEM."

  > "the data collected from felt reports and comments shared on the EMSC platforms [...] is licensed under Creative Commons Attribution 4.0 International (CC BY 4.0)."

  (`https://www.seismicportal.eu/realtime.html`, read 2026-12-20) > "Data received via the websocket protocol is distributed under the CC BY 4.0 license."
- **Verdict**: `attribution required` -- **`Credit: EMSC-CSEM SeismicPortal, https://www.seismicportal.eu`**. Commercial use explicitly permitted for the records. **Bulk history resale is NOT covered.** The felt-report service has no separate terms page (`/testimonies-ws.html` is 404); it is covered by the sentence above.
- **If we are wrong**: a mirror-grade API or a "full EMSC history" download is substantial reproduction of a database EMSC has reserved in writing; the takedown costs both the archive tier and live access.

### 2. `usgs` -- USGS earthquake feed

- **Endpoint**: `https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_hour.geojson` (and `all_day` for the startup backfill)
- **Terms**: the feed pages carry none. Agency-wide (`https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits`, read 2026-12-20):
  > "USGS-authored or produced data and information are considered to be in the U.S. Public Domain."

  > "When using information from USGS information products, publications, or websites, we ask that proper credit be given."

  (`https://www.usgs.gov/information-policies-and-instructions/acknowledging-or-crediting-usgs`, read 2026-12-20) > "Most U.S. Geological Survey (USGS) information resides in the Public Domain and may be used without restriction."
- **Verdict**: `commercial OK`. Credit is asked, not imposed; ship `Credit: U.S. Geological Survey` anyway. The USGS identifier "is trademarked and must be used in accordance with the rules outlined in the Visual Identity System" -- text credit yes, federal logo in product chrome no.
- **Residual**: the feed is ComCat output, which "contains earthquake source parameters and related products contributed by seismic networks around the world" (`https://earthquake.usgs.gov/data/comcat/`, read 2026-12-20). The public-domain statement covers USGS-*authored* material; no per-contributor terms page was found.
- **If we are wrong**: the whole earthquake backbone goes, and with it the `properties.ids` alias-withdrawal logic.

### 3. `tsunami` -- NOAA/NWS tsunami warning centres

- **Endpoint**: `https://www.tsunami.gov/events/xml/PAAQAtom.xml`, `.../PHEBAtom.xml`
- **Terms**: tsunami.gov carries no data-use text; its footer links `weather.gov/disclaimer`. (`https://www.weather.gov/disclaimer`, read 2026-12-20):
  > "The information on National Weather Service (NWS) Web pages are in the public domain, unless specifically noted otherwise, and may be used without charge for any lawful purpose so long as you do not: 1) claim it is your own (e.g., by claiming copyright for NWS information -- see below), 2) use it in a manner that implies an endorsement or affiliation with NOAA/NWS, or 3) modify its content and then present it as official government material. You also cannot present information of your own in a way that makes it appear to be official government information."
  The Atom documents declare no `<rights>` element (fetched 2026-12-20).
- **Verdict**: `commercial OK`.
- **If we are wrong**: tsunami messages are the one feed a customer would most plausibly act on; losing them removes what justifies calling this an emergency tracker.

### 4. `gdacs` -- GDACS (European Commission JRC with the UN)

- **Endpoint**: `https://www.gdacs.org/xml/rss.xml`
- **Terms**: GDACS's own "Terms of use (March 2025)" (`https://www.gdacs.org/documents/2025/GDACS_Terms_of_use_Mar_25.pdf`, read 2026-12-20) is **eight numbered points of disclaimer and contains no reuse, licence, copyright or attribution clause at all**. Point 2 matters for the relay question:
  > "GDACS products are the result of models, whereby data from scientific institutions and information from authoritative domains (such as official meteorological bulletins) are used to calculate, through (semi)automatic algorithms, the possible impact of sudden-onset disasters"
  The grant is inherited from the Commission (`https://commission.europa.eu/legal-notice_en`, read 2026-12-20):
  > "Unless otherwise indicated (e.g. in individual copyright notices), content owned by the EU on this website is licensed under the Creative Commons Attribution 4.0 International (CC BY 4.0) licence. This means that reuse is allowed, provided appropriate credit is given and changes are indicated."

  > "To use or reproduce content that is not owned by the EU, you may need to seek permission directly from the rightholders."
- **Verdict**: `attribution required` -- **`© European Union, <year>` crediting European Commission JRC / GDACS, with changes indicated** -- for EU-owned content (the alert level, the impact estimate, the episode records). The relayed third-party inputs of point 2 are **not** licensed by that notice.
- **If we are wrong**: we resell GDACS severity as ours without the "changes are indicated" notice CC BY requires, over bulletins whose rights the EC notice expressly declines to license.

### 5. `nws` -- NWS api.weather.gov

- **Endpoint**: `https://api.weather.gov/alerts/active?status=actual&message_type=alert&severity=Extreme,Severe`, plus `https://api.weather.gov/zones/...`
- **Terms** (`https://www.weather.gov/documentation/services-web-api`, read 2026-12-20):
  > "All of the information presented via the API is intended to be open data, free to use for any purpose."

  > "A User Agent is required to identify your application."
  Plus the `weather.gov/disclaimer` grant quoted in row 3, and:
  > "As required by 17 U.S.C. § 403, third parties producing copyrighted works consisting predominantly of the material appearing in NWS Web pages must provide notice with such work(s) identifying the NWS material incorporated and stating that such material is not subject to copyright protection."
- **Verdict**: `commercial OK`. No credit string required. **Conditional duty**: a paid archive "consisting predominantly of" NWS material needs the § 403 notice. The identifying User-Agent is mandatory (and NWS says it "will be replaced with an API key in the future" -- a breaking change to plan for).
- **If we are wrong**: we would assert our own copyright over material we are forbidden to claim as our own, on the exact dataset the paid API is made of.

### 6. `volcano` -- USGS HANS + Smithsonian GVP

- **Endpoint**: `https://volcanoes.usgs.gov/hans-public/api/volcano/getElevatedVolcanoes` joined on `vnum` to `https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows` (`Smithsonian_VOTW_Holocene_Volcanoes`)
- **Terms**: HANS is USGS-authored and falls under the agency-wide public-domain statement in row 2 (the HANS resources page itself **could not be read: HTTP 403 for the whole `volcanoes.usgs.gov` host**, 2026-12-20). The Smithsonian side is the problem: `https://volcano.si.edu/gvp_termsofuse.cfm`, `/gvp_cite.cfm`, `https://www.si.edu/termsofuse` and `https://naturalhistory.si.edu/about/terms-use` **all returned HTTP 403** on 2026-12-20. The only licence-shaped text readable from the endpoint we poll is the WFS capabilities document (`?request=GetCapabilities`, read 2026-12-20), which reports `Fees: NONE` and `AccessConstraints: NONE` -- **that is GeoServer's default boilerplate in an unconfigured service-identification block, not a grant, and it must not be relied on.**
- **Verdict**: **`terms not found`** -- operationally **treat as non-commercial only**. This is the single highest-risk row: GVP is the one source here that is not a federal work, and the Smithsonian actively maintains a terms page we could not read.
- **If we are wrong**: every volcano marker loses its position. The join exists purely for lat/lon, so the HANS alert text survives and the markers do not.
- **Action**: read `https://volcano.si.edu/gvp_termsofuse.cfm` and `/gvp_cite.cfm` in a browser, or from the hub egress. Until then the volcano layer has no licensed coordinate source. **GVP appears a second time in the place report** (`backend/app/place/` on origin/main calls `volcano.si.edu`), so one reading settles two features.

### 7. `jma` -- Japan Meteorological Agency

- **Endpoint**: `https://www.jma.go.jp/bosai/quake/data/list.json`
- **Terms** (`https://www.jma.go.jp/jma/kishou/info/coment.html`, read 2026-12-20):
  > 「気象庁ホームページで公開している情報（以下「コンテンツ」といいます。）は、権利表記の記載がない限り「公共データ利用規約（第1.0版）」に準拠した利用条件の下で、利用することができます。」
  ("Information published on the JMA website may, unless a rights notice states otherwise, be used under terms conforming to the Public Data License (Version 1.0).")
  > 「コンテンツを編集・加工等して利用する場合は、上記出典とは別に、編集・加工等を行ったことを記載してください。」
  ("If you edit or process the Content before use, state that you have edited or processed it, separately from the source credit.")
  The upstream licence (`https://www.digital.go.jp/resources/open_data/public_data_license_v1.0`, read 2026-12-20):
  > 「商用利用も可能です。」 ("Commercial use is also possible.")
  > 「本利用ルールは、クリエイティブ・コモンズ・ライセンスの表示4.0 国際ライセンスに規定される著作権利用許諾条件（以下「CC BY」といいます。）と互換性があります。」
- **Verdict**: `attribution required` -- **`出典：気象庁ホームページ（当該ページのURL）`** (English: `Source: Japan Meteorological Agency website` plus the page URL), **plus a separate statement that the data was edited or processed**, which SOSForge unavoidably does.
- **Statutory layer, separate from copyright.** Meteorological Service Act Art. 23 (`https://www.jma.go.jp/jma/kishou/info/ml-23.html`, read 2026-12-20):
  > 「気象庁以外の者は、気象、地象、津波、高潮、波浪及び洪水の警報をしてはならない。」
  ("No person other than the JMA shall issue warnings for weather, land phenomena, tsunami, storm surge, waves or floods.") Relaying JMA's warning *attributed to JMA* is not issuing one. A white-label that strips the credit and presents the warning as the product's own is what Art. 23 reaches. Art. 17(1) requires a 許可 to *conduct forecasting services*, which only bites if we start producing forecasts rather than relaying.
- **If we are wrong**: a white-label tsunami or volcano feed without the 気象庁 credit turns a licence question into a regulatory one with the JMA Director-General, in a market where our customer is the publisher.
- **Not a licence point, but fatal to a paid SLA**: the `bosai` endpoints are undocumented display JSON, not a sanctioned machine feed, and JMA reserves the right to change or delete them without notice. The sanctioned high-volume channel is the paid 気象業務支援センター.

### 8. `bmkg` -- BMKG Indonesia

- **Endpoint**: `https://data.bmkg.go.id/DataMKG/TEWS/` (`autogempa.json`, `gempaterkini.json`, `gempadirasakan.json`)
- **Terms** (`https://www.bmkg.go.id/ketentuan-penggunaan`, page self-dated 2026-03-02). **Access caveat, stated plainly: every `*.bmkg.go.id` host returned HTTP 403 to our fetcher on 2026-12-20.** The verbatim Indonesian below came from the search index's read of the live page, not a first-hand fetch:
  > "Pengemasan ulang, integrasi ke aplikasi pihak ketiga, atau penggunaan data untuk tujuan komersial wajib melalui izin tertulis resmi dari BMKG."
  ("Repackaging, integration into third-party applications, or use of the data for commercial purposes requires official written permission from BMKG.")
  > "Konten yang berasal dari situs web layanan publik BMKG wajib dicantumkan atribusi berupa \"Sumber: BMKG\"."
- **Verdict**: `non-commercial only` without a licence. Attribution alone is not enough: commercial purpose, repackaging and third-party integration each independently require **izin tertulis resmi**. SOSForge does all three. With permission the credit is `Sumber: BMKG` and the logo/watermark must not be stripped. Request route: `ptsp.bmkg.go.id`; BMKG frames API cooperation under its **PNBP** (non-tax state revenue) regulations.
- **If we are wrong**: the remedy is not only a takedown but a state revenue claim for data we sold.
- **Action**: re-verify first-hand from a browser or the hub egress before this row goes in any contract.

### 9. `geonet` -- GeoNet New Zealand

- **Endpoint**: `https://api.geonet.org.nz/quake?MMI=3`
- **Terms** (`https://api.geonet.org.nz/` and `https://www.geonet.org.nz/policy`, read 2026-12-20):
  > "GeoNet content is copyright Earth Sciences New Zealand" ... "is licensed under a Creative Commons Attribution 3.0 New Zealand License"

  > "Users are requested to acknowledge the GeoNet programme sponsors as the source of the data or images. A suggested text to acknowledge GeoNet and its sponsors is:"
  > "We acknowledge the New Zealand GeoNet programme and its sponsors NHC, Earth Sciences NZ, LINZ, NEMA and MBIE for providing data/images used in this study."
  Confirmed against the GNS metadata record for the earthquake catalogue (DOI 10.21420/0S8P-TZ38, read 2026-12-20): same CC BY 3.0 NZ constraint string.
- **Verdict**: `attribution required` -- the sponsor string above. It is CC BY, **not** BY-NC.
- **Note**: CC BY **3.0 NZ**, not 4.0 -- 3.0 has no explicit sui-generis database-rights grant. Copyright holder is mid-rebrand: the live policy page says "Earth Sciences New Zealand", the metadata still says "GNS Science"; follow the live page.
- **If we are wrong**: nothing, provided the sponsor credit ships in the product rather than in a buried repo file.

### 10. `ingv` -- INGV Italy

- **Endpoint**: `https://webservices.ingv.it/fdsnws/event/1/query?format=geojson&limit=200&orderby=time`
- **Terms** (`https://terremoti.ingv.it/en/webservices_and_software`, read 2026-12-20):
  > "Data and results published on this website by Istituto Nazionale di Geofisica e Vulcanologia are licensed under a Creative Commons Attribution 4.0 International License."
  (`https://data.ingv.it/docs/legal-notes.html`, read 2026-12-20):
  > "Unless otherwise indicated, the data and documents published on this website are made available under the Creative Commons Attribution 4.0 International (CC BY 4.0) license"

  > "the contents of this site are freely distributable and reusable, as long as the source is always cited and - where possible - the web address of the original page is reported."
- **Verdict**: `attribution required` -- **`Istituto Nazionale di Geofisica e Vulcanologia (INGV)`, CC BY 4.0, plus the original event-page URL where possible**. The cleanest row in the table: plain CC BY 4.0, no database carve-out, no NC clause.
- **If we are wrong**: disputes are venued at the Civil Court of Rome by the same legal notes.

### 11. `afad` -- AFAD Turkey

- **Endpoint**: `https://deprem.afad.gov.tr/apiv2/event/filter`
- **Terms**: **terms not found.** `https://deprem.afad.gov.tr/` is an Angular SPA; its compiled bundle and the AFAD footer link exactly one legal document, `https://afad.gov.tr/kisisel-verilerin-korunmasi-kanunu-aydinlatma-metni` (read 2026-12-20), headed:
  > "T.C. İÇİŞLERİ BAKANLIĞI WEB SİTESİ GİZLİLİK VE ÇEREZ POLİTİKASI"
  ("REPUBLIC OF TURKEY MINISTRY OF INTERIOR WEBSITE PRIVACY AND COOKIE POLICY") -- a personal-data and cookie notice about site visitors. It says nothing about reuse, redistribution or licensing. No `robots.txt` exists.
- **Verdict**: `terms not found`. No grant, no prohibition, nothing. Absence of a prohibition is not a grant.
- **If we are wrong**: we resell Turkish state earthquake data under no licence at all, from an undocumented path AFAD never published and owes us nothing about.
- **Action**: one email to `deprem@afad.gov.tr`.

### 12. `nhc` -- NOAA National Hurricane Center

- **Endpoint**: `https://www.nhc.noaa.gov/CurrentStorms.json`
- **Terms**: no product-specific licence. `https://www.nhc.noaa.gov/aboutnhcprod.shtml` and `/gis/` (read 2026-12-20) carry no licence, copyright, redistribution or attribution text; both link only `weather.gov/disclaimer`, quoted in row 3. The payload carries no `license`, `rights` or `copyright` field and no licence `Link` header (fetched 2026-12-20).
- **Verdict**: `commercial OK`.
- **If we are wrong**: hurricane tracking is the most visible paid tier and the one most likely to carry NHC branding, so a defect here surfaces in marketing rather than in a log file.

### 13. `ash` -- Aviation Weather Center international SIGMETs

- **Endpoint**: `https://aviationweather.gov/api/data/isigmet?format=json&hazard=VA`
- **Terms** (`https://aviationweather.gov/data/api/`, read 2026-12-20) are purely operational:
  > "All requests are rate limited to 100 requests per minute." / "Cross-origin resource sharing is not permitted at this time."
  The footer links `weather.gov/disclaimer`, whose grant covers the US agency's own work. **The foreign-relay question is not addressed anywhere.** Grepping the live HTML of `/data/api/`, `/help/` and `/help/data/` for "Resolution 40", "licen", "redistribut", "attribut" and "public domain" on 2026-12-20 returned **zero hits**. AWC confirms the content is foreign in origin (`https://aviationweather.gov/help/data/`):
  > "Ocean regions also have FIRs where SIGMETs are issued by adjacent countries. The US issues international SIGMETs for Alaska and for oceanic areas off the east coast of the US, the Gulf and a large part of the central northern Pacific."
  And the disclaimer it links pushes the question away from itself (`https://www.weather.gov/disclaimer`, read 2026-12-20):
  > "Third-party information and imagery are used under license by the individual third-party provider. [...] Please contact the third-party provider for information on your rights to further use these data/products."
- **Verdict**: `commercial OK` for the SIGMETs the US itself issues; **`terms not found` for the foreign-issued relays, which is what we actually ship.** WMO Resolution 40 Annex 1 is titled "DATA AND PRODUCTS TO BE EXCHANGED WITHOUT CHARGE AND WITH NO CONDITIONS ON USE" and item (7) is "Severe weather warnings and advisories for the protection of life and property targeted upon end-users" (`https://weather.gov/media/im/wmo_827_enCG-XII-Res40.pdf`, read 2026-12-20) -- good supporting evidence, but it is an inference from a WMO instrument between Members, **not a statement by AWC**, and Res 40 confers nothing on a commercial third party. Not counted as green.
- **If we are wrong**: the Whakaari ash plume path is the one AWC capability we ship, so a New Zealand MetService objection removes volcanic-ash coverage for every FIR outside US airspace.

### 14. `geofon` -- GEOFON / GFZ

- **Endpoint**: `https://geofon.gfz.de/eqinfo/list.php?fmt=geojson&nmax=100`
- **Terms** (`https://geofon.gfz.de/eqinfo/faq/`, read 2026-12-20):
  > "Earthquake products (event locations including depths and magnitudes) produced by GEOFON are released with the Creative Commons Attribution 4.0 International (CC-BY-4.0) Licence. Please give proper credit! For example: Event locations were obtained from the GEOFON program of the GFZ Helmholtz Centre for Geosciences using data from the GEVN partner networks."
  (`https://geofon.gfz.de/imprint`, read 2026-12-20) > "Parametric data (earthquake locations, depths, magnitudes etc.) generated by GEOFON are also available with CC-BY-4.0 Licence." / "Waveform data are distributed under different terms, licensed by the data set providers."
- **Verdict**: `attribution required` -- **`Event locations were obtained from the GEOFON program of the GFZ Helmholtz Centre for Geosciences using data from the GEVN partner networks`**. We use only parametric events, which is the licensed class; we touch no waveforms.
- **ACTION, cheap and real**: every live page now says **"GFZ Helmholtz Centre for Geosciences"**. The old "GFZ German Research Centre for Geosciences" appears nowhere. If our footer or `/api/sources` still prints the old name, the required CC BY attribution is defective, which is a licence breach.
- **Operational**: > "We generally recommend querying the event information no more often than about once per minute [...] querying faster than this may find you blocked by our firewalls". Our 60 s is exactly at the line.

### 15. `eonet` -- NASA EONET

- **Endpoint**: `https://eonet.gsfc.nasa.gov/api/v3/events?status=open&days=14&limit=200`
- **Terms**: EONET publishes no licence. `https://eonet.gsfc.nasa.gov/docs/v3` (read 2026-12-20) has no licence, attribution or rate-limit text; its only policy sentence is "all metadata contained within EONET is subject to our disclaimer", and the disclaimer is about accuracy, not rights. NASA-wide (`https://science.data.nasa.gov/about/license`, read 2026-12-20):
  > "There are no restrictions on the usage of these data." (CC0, for NASA-led mission data)

  > "NASA may not be the original source of data" / "users are encouraged to validate the source and associated usage rights of the data."
  (`https://www.nasa.gov/nasa-brand-center/images-and-media/`, read 2026-12-20):
  > "NASA content used in a factual manner that does not imply endorsement may be used without needing explicit permission." / "it must not explicitly or implicitly convey NASA's endorsement of commercial goods or services." / "The NASA Insignia, Logotype, identifiers, and imagery are not in the public domain."
- **Verdict**: `commercial OK` for the event metadata, with a **branding restriction that bites a white-label**: credit NASA as source, never place the insignia or logotype in a paid UI or in marketing.
- **Caveat recorded**: EONET is an aggregator; each event carries `sources` pointing at third parties, and NASA's own text tells you to validate upstream rights. Reselling EONET-derived text does not clear the upstream provider.

### 16. `meteoalarm` -- EUMETNET MeteoAlarm

- **Endpoint**: `https://feeds.meteoalarm.org/api/v1/warnings/feeds-{country}`
- **Terms** (`https://www.meteoalarm.org/en/live/page/terms-and-conditions`, document self-dated 15/03/2024, read 2026-12-20 from the CMS endpoint the SPA fetches, `https://cms-visualization.meteoalarm.org/api/v1/content-pages/terms-and-conditions`), section 5:
  > "All Information on the MeteoAlarm Website may be used and redistributed under terms equivalent to the Creative Commons Attribution 4.0 International License (CC BY 4.0), along with the following additional requirements:"
  > "- If the Information being redistributed is modified in any way, it must be redistributed along with the same Information without any material change or modification."
  > "- If the Information being redistributed spans more than one country, the source of the Information must always be displayed as \"EUMETNET – MeteoAlarm\"."
  > "- If the Information being redistributed spans a single country, the name of the relevant MeteoAlarm Participant (National Meteorological and Hydrological Service) must always be displayed."
  > "- The time of issue of the Information being redistributed [...] must be included in any redistribution."
  > "- Any Information being redistributed through internet applications must include a link to the following URL: www.meteoalarm.org."
  > "- Any Information being operationally redistributed must always be made available to users in real-time, with the delay [...] being on average less than five minutes and never longer than ten minutes."
  > "- All redistributors must publish the following disclaimer: \"Time delays between this website and the www.meteoalarm.org website are possible. For the most up-to-date awareness information as published by the participating National Meteorological and Hydrological Services, please refer to www.meteoalarm.org.\""
  And the definitions, which bound the grant:
  > "\"Information\" refers to the awareness information provided by the MeteoAlarm Participants within the required elements of the warning, as specified in the MeteoAlarm CAP Profile."
  > "\"Content\" refers to all data on the MeteoAlarm Website, except for Information. This includes, but is not limited to, text, icons, design, layout, maps, software, and downloadable data."
- **Verdict**: `attribution required` -- commercial redistribution explicitly permitted. We merge ~38 countries, so the multi-country rule applies: **`EUMETNET – MeteoAlarm`** (the separator is an EN DASH, U+2013, as published; reproduce the codepoint), plus the time of issue, plus the meteoalarm.org link, plus the verbatim delay disclaimer. A single-country view must name that NMHS instead.
- **Bounded**: only the CAP-Profile *required warning elements* are licensed. Icons, map styling and layout are "Content", owned by EUMETNET, outside the grant -- a white-label must not lift MeteoAlarm's severity icons or map look.
- **Commercially safer route**: `https://api.meteoalarm.org/` (read 2026-12-20) tiers access and describes "MeteoAlarm Direct APIs: Token-based access for approved re-users [...] built for organizations that redistribute warnings at scale". A paid resale product is exactly that; request the token rather than scraping the public feed host.
- **If we are wrong**: this is the largest hazard source in the product (28k+ area blocks, all of Europe) and a breach makes it unlicensed copying of 38 national services' warnings.
- **UK sub-case (the only feed with real polygons)**: the Met Office NSWWS Open Licence (`https://www.metoffice.gov.uk/api/assets/file/NSWWSOpenLicencepdf`, read 2026-12-20) is itself expressly commercial:
  > "exploit the Information commercially and non-commercially"
  > "the source of the Information must always be displayed as: \"Met Office Weather Warnings\""
  > "If the Information is redistributed outside the UK, the following attribution statement must be displayed: \"© British Crown copyright [year of first publication], Met Office\"."
  The restrictive Met Office terms people remember are **DataPoint / WeatherDataHub**, a different product we do not consume. Do not conflate them.

### 17. `wmo` -- WMO Severe Weather Information Centre

- **Endpoint**: `https://severeweather.wmo.int/json/wmo_all.json`
- **Terms**: the SWIC's only reuse sentence (`https://severeweather.wmo.int/note.html`, read 2026-12-20):
  > "The information is free for re-use by media or other websites. When doing so, it should be indicated that they are issued by the respective Tropical Cyclone RSMCs, TCWCs or NMHSs."
  Resolution 40 is cited nowhere on the site (grepped `/`, `/note.html`, `/about.html`, `/sources.html`, `/cap.html` on 2026-12-20: one hit total, the sentence above). The footer's own legal links contradict it (`https://wmo.int/copyright`, read 2026-12-20):
  > "You may freely download and copy the WMO material contained on this website for your personal, non-commercial use, without any right to resell, redistribute, compile or create derivative works therefrom"

  > "if you wish to use WMO news on your Website or in conjunction with any commercial purpose, please contact us directly."
  And at least one relayed issuer forbids it outright (`https://www.bom.gov.au/copyright`, read 2026-12-20):
  > "You must not supply it to any other person or use it for any commercial purpose."
- **Verdict**: `non-commercial only`. The one permissive sentence covers *display by media or other websites with attribution* and nothing more. A paid API is compilation plus redistribution, which the copyright page expressly withholds.
- **On Resolution 40**: `https://community.wmo.int/resolution-40` (read 2026-12-20) defines "without charge" as "at no more than the cost of reproduction and delivery" and preserves Members' right to place "conditions on their re-export for commercial purposes". It is an undertaking **between WMO Members**, not a public licence. Its successor, Resolution 1 (Unified Data Policy), states it "does not impose obligations on private companies" -- which equally means it confers no rights on us.
- **This contradicts a round-1 decision, and it should be re-decided explicitly.** `CLAUDE.md` reasons that "BOM STAYS in the top tier: those are public-safety warnings WMO relays for redistribution". That holds for a free public-safety display. It does **not** hold for a paid API, history or white-label: BOM bars commercial supply to third parties regardless of the channel the content arrived through.
- **Still owed**: the other NMHSs we consume through the aggregate (IDEAM, DWD, the Meteoalarm relays) each need their own pass.

### 18. `jma_eew` -- Wolfx relay of the JMA Earthquake Early Warning

- **Endpoint**: `https://api.wolfx.jp/jma_eew.json`
- **Terms** (`https://wolfx.jp/en/legal/terms/`, last updated 2026-11-30, read 2026-12-20):
  > "You may use the services for commercial or noncommercial purposes."
  Section 2 restricts redistribution of `jma_eew` specifically, **"regardless of how it is obtained"**, to the operator's prior permission, with a carve-out that displaying information or sending notifications to end users "do not in themselves constitute this redistribution and require no individual permission". Section 5:
  > "Third-party data and content remain subject to their rights holders' rights and applicable terms."
- **Verdict**: for the resale use case, effectively `non-commercial only`. Showing an EEW to our own end users is fine; exposing it on our websocket or API for other people's apps is precisely the restricted act, and **our websocket fan-out is exactly that**.
- **If we are wrong**: a single-person relay can enforce by IP block instantly, taking the EEW dark for every paying customer with no notice and no contractual remedy.
- **Action**: one email to `contact@wolfx.jp`. Cheapest fix in this file. Until it lands, gate EEW out of any API or white-label tier and keep it display-only. The terms changed 20 days ago; re-read them before each release.

### 19. `cenc` -- China Earthquake Networks Center, via Wolfx

- **Endpoint**: `https://api.wolfx.jp/cenc_eqlist.json`, relaying `https://news.ceic.ac.cn/`
- **Terms**: **terms not found.** Attempted 2026-12-20: `news.ceic.ac.cn` fails TLS (**certificate expired**); `www.ceic.ac.cn` serves no footer, no 版权 notice, no ICP filing and no link to 版权声明 or 使用条款; `www.cenc.ac.cn` returns HTTP 403. Searches in Chinese for 版权声明 / 免责声明 / 转载授权 / 商业用途 on `ceic.ac.cn` returned nothing from the site itself. Wolfx's section 2 restriction names only `jma_eew`, so Wolfx does not block the relay -- but its section 5 hands the question to CENC, where there is no grant.
  On top of copyright there is a statutory layer (防震减灾法, read 2026-12-20 at `https://zh.wikisource.org/wiki/中华人民共和国防震减灾法`), Art. 52(2):
  > 「地震震情、灾情和抗震救灾等信息按照国务院有关规定实行归口管理，统一、准确、及时发布。」
  ("Information on earthquake situation, disaster situation and earthquake relief shall be subject to centralised administration [...] and released in a unified, accurate and timely manner.") The CENC event list is 震情信息, so this is the provision that reaches it. (Art. 29's ban on disseminating 地震预报意见 reaches forecasts, which we do not republish.)
- **Verdict**: `terms not found`; with no grant found, the working assumption is no reuse right, on top of a statutory unified-release regime.
- **Recommendation**: take CENC out of any paid tier now. Japan and Indonesia already cover most of what it adds, and this is the kind of exposure a due-diligence review finds immediately.

### 20. `aftershock` -- USGS Operational Aftershock Forecast

- **Endpoint**: `https://earthquake.usgs.gov/fdsnws/event/1/query` plus `https://earthquake.usgs.gov/earthquakes/feed/v1.0/detail/{id}.geojson`
- **Terms**: no product-level terms exist (`https://earthquake.usgs.gov/data/oaf/` and `/data/oaf/background.php`, read 2026-12-20, carry no terms, licence, redistribution or attribution text). Operative terms are the USGS agency pages quoted in row 2. Service limits (`https://earthquake.usgs.gov/fdsnws/event/1/`, read 2026-12-20):
  > "The service limits queries to 20000, and any that exceed this limit will generate a HTTP response code \"400 Bad Request\"." / "automated applications should use Real-time GeoJSON Feeds for displaying earthquake information whenever possible."
- **Verdict**: `commercial OK` under the agency-wide policy; **product-specific terms: none found**. The forecast is a USGS-authored model product, which is the class the public-domain sentence covers.
- **If we are wrong**: the aftershock-probability panel goes. The 20000 cap and the "use the feeds, not the query service" sentence also mean a history-resale product must not be built on `fdsnws` polling.

### 21. `space` -- NOAA Space Weather Prediction Center

- **Endpoint**: `https://services.swpc.noaa.gov/products/noaa-scales.json`, `.../alerts.json`, `.../noaa-planetary-k-index-forecast.json`
- **Terms**: `https://www.swpc.noaa.gov/content/data-access` (read 2026-12-20) is purely technical -- no licence, charge, redistribution or attribution clause anywhere; its footer links `weather.gov/disclaimer`, quoted in row 3. No licence header and no rights field on the payloads (verified 2026-12-20).
- **Verdict**: `commercial OK`.
- **If we are wrong**: the cheapest row to replace, but it still invalidates any G-scale history sold.

### 22. `jma-tsunami` -- JMA tsunami advisories

- **Endpoint**: `https://www.jma.go.jp/bosai/tsunami/data/list.json`
- **Terms / verdict**: identical to row 7. `attribution required` -- `出典：気象庁ホームページ（当該ページのURL）` plus the edited/processed statement. Art. 23 applies with full force here: a tsunami advisory is the paradigm 警報.
- **If we are wrong**: this is the row where a white-label without the JMA credit is a regulatory problem, not a licence one.

### 23. `ssn` -- SSN UNAM Mexico

- **Endpoint**: `http://www.ssn.unam.mx/rss/ultimos-sismos.xml` (**plain HTTP only -- port 443 refuses connection**, verified 2026-12-20)
- **Terms** (`http://www.ssn.unam.mx/aviso-legal/`, read 2026-12-20). **One page, two contradictory halves.** Aviso Legal:
  > "La información de la página web, portal o sitio electrónico del Servicio Sismológico Nacional (SSN) [...] está disponible para ser consultada, utilizada, difundida o reproducida con fines no lucrativos, siempre y cuando no se mutile o tergiverse su sentido original, se cite la fuente completa y su dirección electrónica. De otra forma, se requiere permiso previo por escrito de la institución."
  ("...available to be consulted, used, disseminated or reproduced **for non-profit purposes** [...] Otherwise, prior written permission from the institution is required.")
  Términos de Libre Uso, same page:
  > "Accesibles: Los datos están disponibles para la gama más amplia de usuarios, para cualquier propósito; De libre uso: Citan la fuente de origen como único requerimiento"
  ("...available to the widest range of users, **for any purpose**; citing the source is the only requirement.")
  Also: > "La UNAM es titular de las bases de datos que se encuentran disponibles por este medio" (database ownership asserted), and an explicit endorsement ban and logo ban.
- **Verdict**: contested -- **treat as `non-commercial only`** until UNAM confirms in writing. The Aviso Legal's "fines no lucrativos" governs "la información de la página web, portal o sitio electrónico", and the RSS is served from that portal; the Libre Uso clause governs "Datos Sísmicos". Our poll is plausibly both. Do not bet a paid product on winning that reading.
- **Mandatory citation if used**: `SSN (año): Universidad Nacional Autónoma de México, Instituto de Geofísica, Servicio Sismológico Nacional, México. Dirección electrónica: http://www.ssn.unam.mx` plus the separate agradecimientos string.
- **If we are wrong**: UNAM asserts database ownership under the Ley Federal del Derecho de Autor with an explicit non-profit clause and a Mexican venue clause we have already accepted by use.

### 24. `nrcan` -- Earthquakes Canada

- **Endpoint**: `https://www.earthquakescanada.nrcan.gc.ca/fdsnws/event/1/query` (and the page `/recent/index-en.php`, which **returned HTTP 403 to non-browser clients -- Cloudflare bot challenge**; read instead from the origin host `origin2.earthquakescanada.nrcan.gc.ca`, HTTP 200, 2026-12-20)
- **Terms**: the polled pages' footers link exactly two documents, and **neither is the OGL**: `https://www.canada.ca/en/transparency/terms.html` and `/privacy.html`. From the former (read 2026-12-20):
  > "Unless otherwise specified, you may not reproduce materials on this site, in whole or in part, for the purposes of commercial redistribution without prior written permission from the copyright administrator."
  Separately, the dataset record `https://open.canada.ca/data/en/dataset/4cedd37e-0023-41fe-8eff-bea45385e469` ("Earthquakes in Canada", publisher Natural Resources Canada) states its licence as Open Government Licence - Canada, which (read 2026-12-20) grants:
  > "a worldwide, royalty-free, perpetual, non-exclusive licence to use the Information, including for commercial purposes"
  with the required wording **`Contains information licensed under the Open Government Licence – Canada.`** (en dash before "Canada", as published).
- **Verdict**: **not sellable as polled.** The OGL covers a *dataset record*; the live FDSN service's own pages invoke the canada.ca default, under which commercial redistribution needs prior written permission. One email converts this from amber to green.
- **If we are wrong**: a takedown of the Canada coverage, where 87% of NRCan's events exist nowhere else in this feed.
- **Action**: `earthquakeinfo-infoseisme@nrcan-rncan.gc.ca`, quoting the dataset record.

### 25. `noa` -- National Observatory of Athens

- **Endpoint**: `https://eida.gein.noa.gr/fdsnws/event/1/query`
- **Terms**: three live pages from one institute say three different things, all read 2026-12-20. The host root (`https://eida.gein.noa.gr/`) is the only grant:
  > "The content shared from our services is licensed under a Creative Commons Attribution 4.0 International License."
  A single unscoped sentence that never defines "our services", on what is primarily a waveform archive. The event service's own root (`/fdsnws/event/1/`) carries **no licence at all**. The catalogue page (`https://bbnet.gein.noa.gr/HL/seismicity/catalogues/real-time-catalogue`) carries only `Copyright © 2026 Institute of Geodynamics - National Observatory of Athens`. And `https://www.gein.noa.gr/services/cat.html` asserts terms exist --
  > "Using this web site indicates that you accept the \"terms of use\""
  -- while that link (`../Templates/lic-en.htm`) **returns HTTP 404 live**. The only text it ever pointed at (archived 2012, read 2026-12-20) said:
  > "The contents of the Webpage of the Institute of Geodynamics are a copyright of National Observatory of Athens. The use of these contents is permitted after approval."
- **Verdict**: **not sellable until confirmed in writing.** Attribution-required is arguable for the EIDA host; `bbnet` is `terms not found`.
- **If we are wrong**: the weakest legal footing in the table -- reselling a national observatory's catalogue on a one-line CC BY claim made on a waveform-archive landing page, while the institute's own catalogue site tells users reuse is "permitted after approval".
- **Action**: `eida@noa.gr`, asking whether the CC BY 4.0 line covers the FDSNWS event catalogue. 96% of NOA's events exist nowhere else in this feed, so it is worth the email.

### 26. `phivolcs` -- PHIVOLCS Philippines

- **Endpoint**: `https://earthquake.phivolcs.dost.gov.ph/` (**we scrape the HTML table; there is no API**)
- **Terms**: the scraped page has no `robots.txt` (404) and a full sweep of its HTML on 2026-12-20 found zero occurrences of "copyright", "terms", "disclaimer" or any legal link. The one data policy PHIVOLCS does publish, "DATA POLICY FOR THE USE OF DOST-PHIVOLCS VOLCANO DATA" (updated 2020-07-01), is adverse. `https://volcano.phivolcs.dost.gov.ph/user/policy` **could not be read: TLS failure, "unable to verify the first certificate"**; the identical document was read from the sibling host with valid TLS, `https://wovodat.phivolcs.dost.gov.ph/user/policy` (HTTP 200, 2026-12-20):
  > "DOST-PHIVOLCS data that are labeled \"public\" are shared by DOST-PHIVOLCS to the national and international scientific communities for free. Such usage includes, but may not limited to scientific research, responses to volcanic crises and education."
  > "DOST-PHIVOLCS data users need to register."
  > "Data source should be cited as DOST-PHIVOLCS."
  > "**Redistribution or charging for access to DOST-PHIVOLCS data is prohibited.**"
- **Verdict**: `terms not found` for the earthquake table strictly, with a **documented adverse position** from the same agency. Treat as no-redistribution until PHIVOLCS says otherwise in writing.
- **If we are wrong**: a paid API and history resale is the literal activity that policy names as prohibited, so a complaint arrives pre-argued and the "we did not know" defence is gone the moment anyone finds the page.
- **Note for lane B1**: the broken TLS chain we hit on `volcano.phivolcs.dost.gov.ph` is the same class of defect as the production outage on `earthquake.phivolcs.dost.gov.ph`. See `deploy/PHIVOLCS-CERT-CHAIN.md`.

### 27. `igp` -- Instituto Geofísico del Perú

- **Endpoint**: `https://ultimosismo.igp.gob.pe/api/ultimo-sismo/ajaxb`
- **Terms**: no terms on the endpoint or its parent SPA (shell and compiled bundle contain no `términos`, `licencia`, `derechos` or `aviso legal`). IGP does state a licence on its own seismic output: its institutional repository record for the Boletín Sísmico Mensual (`https://repositorio.igp.gob.pe/server/api/core/items/e3d946cb-b5d0-4120-b442-2e5216eec743`, read 2026-12-20) carries
  > `dc.rights.uri = https://creativecommons.org/licenses/by-nc-nd/4.0/`
  -- **CC BY-NC-ND 4.0**, NonCommercial *and* NoDerivatives, asserted by IGP itself. (`https://www.gob.pe/terminos-y-condiciones` returned HTTP 418 and is not quoted. IGP nowhere claims participation in `datosabiertos.gob.pe` for this feed.)
- **Verdict**: `non-commercial only`.
- **Separate and more serious than the licence**: `https://ultimosismo.igp.gob.pe/robots.txt` reads `User-Agent: *` / `Allow: /` / **`Disallow: /api/`** / `Crawl-delay: 1`. **Our polled path sits inside the disallowed `/api/`.** An undocumented endpoint IGP tells automated clients not to touch, polled for a commercial product, is what turns a licence argument into a computer-misuse argument. Worth raising with lane B1 regardless of monetisation.
- **If we are wrong**: NC blocks the paid product and ND blocks our normalised, deduplicated feed as a derivative work, so both the resale and the transformation the product is built on are infringing.

### 28. `geonet-volcano` -- GeoNet volcanic alert levels

- **Endpoint**: `https://api.geonet.org.nz/volcano/val` plus `https://api.geonet.org.nz/news/geonet`
- **Terms / verdict**: identical to row 9. Verified independently against the GNS metadata record for Volcanic Alert Levels (DOI 10.21420/we5s-1n52, read 2026-12-20), which returns the same CC BY 3.0 NZ constraint string as the earthquake catalogue. `attribution required` -- the GeoNet sponsor string.
- **Flag for lane B1, not a licence point**: `https://api.geonet.org.nz/robots.txt` contains **`Disallow: /news/`**, and `geonet_volcano.py` polls `/news/geonet`. The VAL path itself is not disallowed. The operator is asking automated clients off that one path.

### 29. `imo` -- Icelandic Met Office, earthquakes

- **Endpoint**: `https://api.vedur.is/quakes/events`
- **Terms**: read from the API's own OpenAPI document, served by the publisher's own host (`https://api.vedur.is/quakes/openapi.json`, spec version `2026-08-06`, read 2026-12-20):
  > `"license": {"name": "Attribution 4.0 International (CC BY 4.0)", "url": "https://creativecommons.org/licenses/by/4.0/"}`, `"termsOfService": "https://en.vedur.is/about-imo/the-web/conditions"`
- **Verdict**: `attribution required` -- **`Veðurstofa Íslands / Icelandic Meteorological Office (vedur.is) -- CC BY 4.0`** with a link to the licence and an indication that we modified the data. CC BY 4.0 mandates no fixed wording and IMO publishes none we could read.
- **Unreadable page, stated plainly**: the declared `termsOfService` URL could **not** be read this session. Four attempts on 2026-12-20: two WebFetch timeouts, then `HTTP 504 Gateway Time-out` from the origin, then a 35 s timeout with 0 bytes; the whole `en.vedur.is` host is unresponsive from this egress while `api.vedur.is` answers normally. Nothing was quoted from a cache or a search result. **The credit string is provisional** until that page is read -- it could add conditions on top of CC BY 4.0.
- **Correction to a widespread claim**: several third-party wrappers say IMO data is CC BY-**SA** 4.0. IMO's own machine-readable declaration says CC BY 4.0, no ShareAlike.
- **Action**: re-fetch `https://en.vedur.is/about-imo/the-web/conditions` from the hub egress before Iceland enters a signed contract.

### 30. `imo-volcano` -- Icelandic Met Office, volcanoes

- **Endpoint**: `https://api.vedur.is/volcanoes/volcanoes`
- **Terms**: `https://api.vedur.is/volcanoes/openapi.json` (spec version `2026-06-04`, read 2026-12-20) declares the **identical** licence and `termsOfService` values, byte for byte, as row 29. (A third, `/cap/openapi.json`, matches as well.)
- **Verdict**: `attribution required`, same string, same provisional flag. The quake API and the volcano API do carry the same licence -- that was worth checking rather than assuming.

### 31. `jma-volcano` -- JMA volcanic warnings

- **Endpoint**: `https://www.jma.go.jp/bosai/volcano/data/warning.json` joined to `https://www.jma.go.jp/bosai/volcano/const/volcano_list.json`
- **Terms / verdict**: identical to row 7. `attribution required` -- `出典：気象庁ホームページ（当該ページのURL）` plus the edited/processed statement. Art. 23 applies.

### 32. `ncs` -- National Center for Seismology, India

- **Endpoint**: `https://riseq.seismo.gov.in/` (**we scrape `data-json` attributes out of a 630 KB home page; there is no API**)
- **Terms**: `riseq.seismo.gov.in` carries **no footer and no terms, copyright, disclaimer or licence text at all**; its `robots.txt` is 404. The parent site footer reads `Copyright © 2026 - All Rights Reserved - Official website of National Center for Seismology, Ministry of Earth Sciences, Government of India`. **Two official policy pages contradict each other, and that is the finding** (both read 2026-12-20):
  - `https://seismo.gov.in/copyright-policy`: material "may be reproduced free of charge in any format on media without requiring specific permission", provided it is accurate, not derogatory or misleading, and "the source must be prominently acknowledged". It says nothing at all about commercial reproduction.
  - `https://seismo.gov.in/terms-use`, under "Copyright and Legal Notice Policies": "no modification or further reproduction of the content is permitted", with downloads limited to **personal, non-commercial use** and reproduction without formal permission allowed only "for non-commercial research, private study, review, and news reporting".
  **GODL-India does not rescue this.** GODL would grant what we need, but `https://www.data.gov.in/government-open-data-license-india` and the gazette PDF both returned **HTTP 403** (so GODL's text was not read first-hand), and more importantly **nothing on `seismo.gov.in` or `riseq.seismo.gov.in` invokes GODL, NDSAP or any open licence**. NCS supplies seismicity reports "on payment basis after seeking approval of competent authority". A body that charges for its data and gates it on approval has not placed it under GODL by implication; inferring otherwise from "it is a Government of India science agency" is the forbidden reasoning.
- **Verdict**: `non-commercial only`, on the conservative read a commercial SaaS must take. Two official pages in conflict is not a green light, and the restrictive one is the page literally titled "Terms of Use".
- **If we are wrong**: we resell a scrape held together by an undocumented HTML attribute, under the more permissive of two conflicting official policies.

### 33. `usdm` -- US Drought Monitor

- **Endpoint**: `https://droughtmonitor.unl.edu/data/json/usdm_current.json`
- **Terms** (`https://droughtmonitor.unl.edu/About/Permission.aspx`, read 2026-12-20):
  > "The U.S. Drought Monitor map and associated data are available and authorized for use by third parties, including by commercial and non-commercial entities."
  > "Credit must be properly attributed using the following:"
  > "The U.S. Drought Monitor is jointly produced by the National Drought Mitigation Center at the University of Nebraska-Lincoln, the U.S. Department of Agriculture, the National Oceanic and Atmospheric Administration and NASA. [Map / Data] courtesy of NDMC, via https://droughtmonitor.unl.edu."
  Footer: `©2026 - National Drought Mitigation Center`.
- **Verdict**: `attribution required` -- the string above, verbatim. **The only row that explicitly names commercial entities as authorized**, and the only one asserting copyright in a footer. The credit is mandatory ("must"), unlike USGS's "we ask".
- **Defect found while checking, for lane B1**: `backend/app/sources/usdm.py`'s module docstring carries an **out-of-date credit string**. It has "the United States Department of Agriculture, [...] and the National Aeronautics and Space Administration. Map courtesy of NDMC." The page today says "the U.S. Department of Agriculture" and "and NASA", and -- the part actually missing -- "**via https://droughtmonitor.unl.edu**". On the one source that mandates its credit, the stored credit is currently wrong.
- **If we are wrong**: `usdm.py` is the only drought source with D3/D4 regions, so paid US drought coverage disappears.

---

## Registered but OFF by default (outside the 33)

### `ukea` -- Environment Agency, England flood warnings

- **Endpoint**: `https://environment.data.gov.uk/flood-monitoring/id/floods` and `.../id/floodAreas/{id}`
- **Terms** (`https://environment.data.gov.uk/flood-monitoring/doc/reference`, read 2026-12-20):
  > "These APIs are provided as open data under the Open Government Licence with no requirement for registration. If you make use of this data please acknowledge this with the following attribution statement: this uses Environment Agency flood and river level data from the real-time data API (Beta)"
  Confirmed machine-readable on the live endpoints themselves (both fetched 2026-12-20): `"licence": "http://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"`. OGL v3 (read 2026-12-20) grants the right to "exploit the Information commercially and non-commercially".
- **Verdict**: `attribution required` -- **`this uses Environment Agency flood and river level data from the real-time data API (Beta)`**, exactly as published (lower-case initial `t`, trailing `(Beta)`), plus a link to the licence. The EPSG:27700 envelope conversion in `ukea.py` is an adaptation OGL expressly allows.
- **Would be sellable if enabled.** Note OGL exempts "third party rights the Information Provider is not authorised to license": if the EA ever ships an OS-derived boundary rather than an envelope, that clause is the one to re-read.

---

## Appendix A -- not audited, and still owed

These are consumed by the product but are outside the 33 source modules. Each
needs the same pass before any paid tier, and two of them matter now:

- **`backend/app/place/` (the place report, live on production today)** calls
  `api.met.no` (MET Norway), `volcano.si.edu` **again**, `wri-rw.carto.com`
  (WRI Aqueduct), `firms.modaps.eosdis.nasa.gov` (NASA FIRMS),
  `drought.emergency.copernicus.eu` / `gwis.jrc.ec.europa.eu` /
  `maps.effis.emergency.copernicus.eu` (Copernicus EMS, EFFIS, GWIS),
  `drmkc.jrc.ec.europa.eu`, `www.ngdc.noaa.gov`, `www.ndbc.noaa.gov`,
  `www.ncei.noaa.gov`, `coastwatch.noaa.gov` and `www.isc.ac.uk` (ISC, which is
  a membership-funded body and the one most likely to be restrictive).
  **MET Norway and GVP are the two to read first.**
- **Open-Meteo: already handled correctly, and worth recording so nobody
  "fixes" it.** `place/om.py` uses `https://openmeteo.s3.amazonaws.com/data`,
  the bucket, with the module docstring noting "This is the bucket, not
  Open-Meteo's free API (non-commercial only)". That distinction is real and
  the code has it right. Open-Meteo's **data** is CC BY 4.0
  (`https://open-meteo.com/en/licence`, read 2026-12-20: "API data are offered
  under Attribution 4.0 International (CC BY 4.0)") while the **free endpoint**
  is contractually non-commercial (`https://open-meteo.com/en/terms`, read
  2026-12-20: "You may only use the free API services for non-commercial
  purposes", with "Websites or apps that have subscriptions or display
  advertisements" named as commercial use). The data is licensed; the *service*
  is conditioned. A paid SaaS may not call `api.open-meteo.com` at all, but may
  use the bucket, and a paid plan would unlock the endpoint without changing
  the data licence. Required credit if the data is displayed:
  `<a href="https://open-meteo.com/">Weather data by Open-Meteo.com</a>`.
- **`backend/app/climate.py`**: Copernicus Climate Pulse / ECMWF, NOAA GML,
  NSIDC, CPC. Not audited.
- Measured earlier this session and recorded here so nobody re-evaluates them:
  **IOC sea level** is non-commercial ("may not be used for any commercial
  purposes"); **WHO Disease Outbreak News** is non-commercial ("not for sale or
  for use in conjunction with commercial purposes"); **WAQI** forbids
  redistribution and paid use; **Blitzortung** is non-commercial. None is wired
  into the product, and on these findings none should be.

## Appendix B -- what to do next, cheapest first

1. **Read the Smithsonian GVP terms** in a browser or from the hub egress
   (`https://volcano.si.edu/gvp_termsofuse.cfm`, `/gvp_cite.cfm`). It gates
   both the volcano layer's coordinates and a place-report block. Highest value
   per minute in this file.
2. **Fix the GEOFON credit string** to "GFZ Helmholtz Centre for Geosciences".
   A defective CC BY attribution is a licence breach, and this one is a
   find-and-replace.
3. **Fix the USDM credit string** in `usdm.py` (add `via
   https://droughtmonitor.unl.edu`, "U.S. Department of Agriculture", "NASA").
   The only mandatory credit we are currently getting wrong.
4. **Four emails**: Wolfx (`contact@wolfx.jp`), NRCan
   (`earthquakeinfo-infoseisme@nrcan-rncan.gc.ca`), NOA (`eida@noa.gr`), AFAD
   (`deprem@afad.gov.tr`). Each could move a source from red to green.
5. **Stop polling IGP's `/api/` path** -- it is inside that site's `Disallow`,
   and the source is CC BY-NC-ND anyway.
6. **Re-verify BMKG and CEIC first-hand** from the hub egress; both 403'd or
   failed TLS from here, and a licence conclusion resting on a search engine's
   read of a 403 page is not signable.
7. **Re-decide BOM in the WMO aggregate explicitly.** The round-1 reasoning
   holds for a free display and not for a paid product.

## What this does NOT decide

Nothing here says whether to monetise. It says what a paid tier could be built
on: 20 sources, every one with conditions, three of which (EMSC's database
reservation, the 5/10-minute freshness rule, and the duty to disclose
modification) constrain the product's shape and not merely its footer. Alerts
stay free until the owner says otherwise.
