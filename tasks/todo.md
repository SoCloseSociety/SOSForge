# SOSForge -- todo

Real-time tracker (live to the second) for earthquakes, tsunamis and other
disasters. SuiteForge product: FastAPI backend, React 19 + Vite + TS + Zustand
frontend. **In production at <https://sosforge.soclose.co>** (helper VPS).

## Principle

"Live to the second" does NOT come from hammering one API: it comes from a
fan-in of heterogeneous sources (one websocket push + fast polling), normalized
into a single feed, then a websocket fan-out to browsers.

## Status

| | |
|---|---|
| Sources | 19/19 online |
| Tests | 95 backend + 77 frontend |
| Types | mypy clean (26 files), tsc clean |
| Languages | 5 (en, fr, es, ja, id) |
| Deployment | helper VPS, docker compose behind host nginx, TLS |

## Done

- Normalized `Event` model shared by every source, with cross-source dedup
- In-memory ring buffer + JSONL journal (retention 7 days), no database in v1
- Websocket hub: snapshot on connect, deltas, one-second heartbeat
- 19 sources, each verified against its real API before being called done
- Ingestion horizon, `ongoing` flag, stale-alert sweep, future-timestamp rejection
- Map with severity-coded markers and live P/S wave fronts
- Time window, area search, deep links, remembered filters, five languages
- Country flags resolved server-side, never approximate
- Live views near an event (webcams, satellite imagery)
- SEO: English metadata, canonical, Open Graph, JSON-LD, robots, sitemap, and a
  `noscript` block that actually describes the product
- Deployed, TLS, security headers, HTTP to HTTPS redirect

## Backlog, verified but not wired

Endpoints proven to work, kept out on purpose for now:

- **JTWC** (western Pacific invests): text parsing, and the ash SIGMETs already
  cover named storms
- **Environment Canada CAP**: partly covered by the WMO aggregate; would be worth
  it via AMQP rather than by walking dated directories
- **NASA FIRMS**, **EFFIS**: about 3 h of NRT latency, no event identifier
- **GloFAS / Copernicus EMS**: API key required, GDACS republishes the essentials
- **BOM Australia**: works, but its own payload forbids reuse

## Next

- Browser notifications and a subscription to an area (an emergency product
  should be able to reach someone who does not have the tab open)
- Offline mode (PWA): networks are exactly what fails during a disaster
- Full keyboard navigation on the map
- Export (GeoJSON/CSV) of the current view

---

# Audit 4 -- remediation plan

## Read first: the audit does not describe this repository

The master prompt lists a batch of fixes as "already done and committed". **None
of them are in this repository.** Verified, not assumed:

| Claimed done | Actual state here |
|---|---|
| `/readyz` in `main.py` | absent (0 occurrences) |
| `React.lazy` on MapView, entry chunk 235 kB | absent -- entry chunk is **1277 kB** |
| `ErrorBoundary` in `main.tsx` | absent |
| Coordinate/datetime validators in `models/event.py` | absent |
| `.dockerignore` | absent |
| `prefers-reduced-motion` block | absent |
| `npm ci` with lockfile in the Dockerfile | absent |
| dedupe early-break removal, ring replay try/finally, USGS cursor, nginx headers | absent |

Conversely, two items the audit reports as MISSING are already shipped here: the
PWA manifest and service worker (its 5.7) and the location-watch UI with a
remove button (its 4.9).

**Conclusion.** The audit was run against a different working copy -- most likely
another session's local tree that was never pushed. Its findings are still worth
treating as real: they were reproduced somewhere, and most of them are visible in
this code too. But "do not redo" cannot be followed literally, or fifteen real
defects would be left in place.

**So the plan adds a Phase 0** covering the audit-4 items that genuinely are
absent here, and re-verifies each remaining item against this tree before fixing
it. Anything that turns out not to apply gets written down as such rather than
silently skipped.

## Phase 0 -- the "already done" that is not done

Ordered by what breaks without it.

- [x] `models/event.py`: validators forcing aware datetimes and bounding
      coordinates. Lesson 15 says a wrong position is worse than none, and today
      only `parse_iso6709` bounds anything -- every other source can inject an
      out-of-globe point.
- [x] `main.py`: real `/readyz` reporting sources up, 404 on unknown events,
      `kind`/`min_magnitude` validated, CORS wildcard fallback removed.
- [x] `frontend/src/main.tsx`: `ErrorBoundary`. One render error currently blanks
      the whole product, which is exactly the failure mode lesson 1 and 3 are
      about.
- [x] `App.tsx`: MapView behind `React.lazy`. The entry chunk is 1277 kB on a
      product whose promise is to come up fast under a bad network.
      **Measured: entry chunk 1277 kB -> 235 kB**, MapLibre in its own 1038 kB
      chunk fetched only once the map mounts.
- [x] `dedupe.py`: remove the early `break` that assumes the deque is sorted by
      event time when it is sorted by arrival. **Measure the before/after on the
      live feed** -- this is a dedup change, rule 5 applies.
      **Measured on 1504 live events: 16 -> 53 multi-source clusters.** The
      early `break` was silently discarding 70% of the cross-source matches.
- [x] `usgs.py`: 2-element GeoJSON positions, cursor advanced after the batch,
      per-feature isolation.
- [x] `.dockerignore`, `npm ci` with the lockfile, backend deps from
      `pyproject.toml`.
- [x] `styles.css`: `prefers-reduced-motion`, at the END of the sheet (lesson:
      a media query before the rules it overrides does nothing).

### Phase 0 verification

| Gate | Result |
|---|---|
| `pytest` | 214 passed |
| `vitest` | 109 passed |
| `ruff check` + `ruff format --check` | clean |
| `mypy app` | no issues, 29 files |
| `tsc --noEmit` | clean |
| `docker build` backend + frontend | both build |
| dedup on live data | 16 -> 53 clusters |
| entry chunk | 1277 kB -> 235 kB |

Every fix in this phase ships with a test that fails without it, in
`backend/tests/test_audit4_phase0.py`. The dedup test in particular had to be
rewritten once: my first version passed against the buggy code because the
arrival order it built never triggered the early `break`. The bug only shows
when an old-dated event arrives *last*, which is exactly the catalog-bulletin
case the comment now describes.

## Phase 1 -- the store lies to open tabs

This is the phase the prompt asks me to plan before touching `ring.py`. All six
items share one root cause: **the websocket protocol can add and update, but it
cannot remove.** `tick`, `snapshot`, `event`, `update` -- and nothing else. Every
defect below follows from that hole, so the first change is the protocol, and the
rest hangs off it.

### 1.1 A swept event stays on screen forever -- FIRST, everything depends on it

`prune_stale` returns what it removed; `sweep_stale` only logs it. The client has
no removal branch. A dissipated cyclone stays on the map of every open tab while
`/api/events` no longer returns it. On a product built to be left open for hours,
this is the common case, not an edge case.

- add `{"type": "purge", "ids": [...]}` to the protocol (`types.ts` +
  `hub.broadcast` from the sweep);
- `store.ts`: remove from `events`, from `fresh`, and clear `selected` if it
  pointed at a purged event;
- test first: a purge removes exactly its ids and touches nothing else.

### 1.2 A promoted cluster representative never reaches the browser

`_gc` promotes a survivor silently, and the client drops anything with
`primary === false`, so it never had the secondary and will never get the
promotion. The quake vanishes from that tab.

Broadcast the promotion as an `update` carrying `primary: true`. Test: evict a
primary, assert the survivor is broadcast and the client keeps it.

### 1.3 An ongoing alert that no normalizer marks ongoing

`pipeline.py` computes `ongoing` locally and never writes it; `prune_stale`
filters on the persisted field. An NWS or tsunami alert therefore escapes both
the horizon and the sweep.

One shared `is_ongoing(event)` predicate used by both, `ongoing=True` set in
`nws.parse_feature` (the endpoint is `/alerts/active`: true by construction) and
in `tsunami.parse_entry` when the bulletin is an actual alert. Test both paths.

### 1.4 A cancelled EEW does not disappear

`eew.py` returns `[]` on cancellation, which only stops re-emission. Needs the
explicit removal path from 1.1.

### 1.5 The replay bypasses the pipeline

`load_backlog` calls `store.upsert` directly, so a restart restores events that
`min_magnitude` excludes and never re-seeds `Deduper._recent`. A restart in the
5-15 minute window between the EMSC push and the USGS solution produces a
duplicate. Route the replay through `pipeline.emit` with the quiet flag, and use
`settings.max_event_age_days` instead of the hard-coded 24 h.

### 1.6 One bad event kills a whole poll cycle

`pipeline.emit` has no per-event isolation: one exception loses the rest of the
batch and marks the source failed. Wrap the body, count rejects, expose the
counter in `/api/stats`.

### 1.7 `_gc` is O(n) on every insertion once the ring is full

Steady state: each upsert rebuilds a 5000-id set inside the loop that owes a tick
every second. Remember the evicted element before the append and drop only its
key.

### 1.8 Journal hygiene

`raw` (the full upstream payload) is written on every line, rotation is by day
with no size ceiling, on a disk shared with the rest of the suite. Exclude `raw`,
add a size ceiling, count restored events rather than lines.

### Order of work

1.1 protocol and client removal -> 1.2 promotion -> 1.4 (uses 1.1) -> 1.3
predicate -> 1.5 replay -> 1.6 isolation -> 1.7 `_gc` -> 1.8 journal.

Each item: write the failing test first, then fix. One commit for the phase, with
the dedup before/after numbers where rule 5 applies.

## Phases 2 to 7

Kept as written in the master prompt, to be re-verified item by item against this
tree before being fixed -- several were written against code this repository does
not have.

### Phase 1 verification

The protocol now has a fifth message: `purge {ids, reason}`. Everything in this
phase hangs off it.

| Gate | Result |
|---|---|
| `pytest` | 237 passed |
| `vitest` | 114 passed |
| ruff / mypy / tsc | clean |
| live websocket | purge of **531 ids** received at t+299 s, reason `stale` |
| heartbeat during that run | 339 ticks in 340 s |

Measured on real data, as required for anything that filters:

| Change | Before | After |
|---|---|---|
| NWS alerts carrying `ongoing` | 0 / 295 | 295 / 295 |
| NWS alerts carrying an end time | 0 | 295 |
| Stale sweep on the real journal | 418 removed | **717** removed |
| Seismic history kept by that sweep | -- | 23.9 h over 965 quakes |
| Spurious revisions from the new fingerprint | -- | **0** over 590 alert-transitions |

Two defects were found while verifying, not in the audit:

1. **`expires` is not the end of the alert.** CAP `expires` is the validity of
   the MESSAGE; NWS `ends` is the end of the event. On the live feed of
   2026-08-18, 82 of 295 active alerts had `expires` already in the past and
   `ends` still hours ahead. Purging on `expires` would have wiped 28% of the
   running US warnings off the map. Fixed to `ends` first, `expires` only for
   the 23 that publish none. Fixture captured verbatim from that feed.
2. **The content fingerprint ignored the end of the alert**, so a warning
   re-issued with a later `ends` -- how NWS extends a tornado warning -- was
   taken for a repeat and kept the old end. Purged while in force, or left
   standing after being cut short.

And one defect the fix for 1.3 exposed: keying the sweep on the `ongoing` flag
was not enough. The running instance held **210 severe thunderstorm warnings,
none of them still in `/alerts/active`** -- over for hours, displayed as
current, invisible to the sweep because they predated the flag. The sweep now
keys on the NATURE of the event: an earthquake is a point in time and going
quiet says nothing about it; everything else here is an interval, and a source
that stops publishing an interval has said it ended.


---

## Positioning the WMO and Meteoalarm alerts (2026-08-26)

**The hole.** `/api/events` on the live site returns 287 events with `lat: null`
out of 900: **256 from `wmo`, 30 from `meteoalarm`**. An event with no position
is off the map, out of every distance ranking, and cannot answer "is that near
me". The same hole was closed for NWS by `sources/nws_zones.py` (11% -> 100%).

### What today's real bytes say

Measured on `https://severeweather.wmo.int/json/wmo_all.json` of 2026-08-26
(2224 items) and on the 10 Meteoalarm country feeds of the same morning.

1. The WMO aggregate carries **no geometry at all**. Its only positional lead
   is the CAP document it links: `url` for 1247 items, **`capURL` for the other
   977 -- a field the parser never read**, so those 977 also lost their `url`.
2. Fetching those CAP documents (771 of them, all `cap:1.2`) shows the real
   split. For the 444 alerts ranked Severe or Extreme: **194 publish an
   `<area><polygon>`** (Kazakhstan, Russia, Algeria, Saudi Arabia, Argentina,
   Spain, part of NWS...), 191 publish only a `<geocode>`, 45 publish nothing.
3. **`s`/`u`/`c` are ranked the OTHER way round from what the parser assumes.**
   Cross-checked against the `<severity>` of 100 CAP documents sampled across
   every rank: `s` 0=Unknown 1=Minor 2=Moderate 3=Severe 4=Extreme (100/100),
   `u` 1=Past 2=Future 3=Expected 4=Immediate, `c` 2=Possible 3=Likely
   4=Observed. So `WMO_SEVERITY = {1: EXTREME ... 4: MINOR}` is inverted, and
   `max_severity_rank=1` keeps **only the Minor alerts and labels them
   EXTREME**, while dropping the 91 Extreme and 353 Severe ones. That is also
   why the positioning looked hopeless: the kept set is 158/246 Chinese county
   blue warnings, the one producer that publishes no geometry.
4. **Meteoalarm publishes no geometry either**, with one exception: the UK Met
   Office fills `area[].polygon` (a list of CAP `lat,lon` strings) inside the
   JSON itself. Everything else is an `EMMA_ID` (or `NUTS3` for France,
   `WARNCELLID` for Germany) and an area name.

### Plan

- [x] New `backend/app/sources/cap_area.py`: parse a CAP `<area>` into one
      bounded point, and a disk-cached, per-cycle-bounded fetcher for the WMO
      CAP documents, on the shape of `nws_zones.py`.
- [x] `alerts_world.py`: read `capURL` as well as `url`; resolve a bounded
      batch of CAP documents per cycle and emit the positions; re-emit on a 304
      so a position learned late reaches open tabs as a revision.
- [x] `alerts_world.py`: fix `WMO_SEVERITY` / `urgency` / `certainty` to the
      measured ranks, and make the filter keep the top N tiers, so the existing
      `settings.wmo_max_severity_rank=1` keeps Extreme instead of Minor. No
      wiring change needed, but the setting deserves a rename.
- [x] `parse_meteoalarm`: read `area[].polygon` when the producer publishes it.
- [x] Tests first, fixtures verbatim from the payloads captured above.
- [x] Measure before/after against the live feed.

### Deliberately not done

- **Chinese `CPEAS Geographic Code`, `EMMA_ID`, `WARNCELLID`, `AMOC-AreaCode`,
  `KZSTD`**: these are code -> polygon tables that neither WMO nor Meteoalarm
  publishes (`api.meteoalarm.org/metadata/v1/regions` answers 401, every other
  candidate 404; the only geometry Meteoalarm serves is inside its map's MVT
  tiles). Resolving them means a third-party gazetteer, and a same-name
  collision would put an alert in the wrong province -- lesson 15.
- **`<circle>`**: CAP defines it, **0 of 771 real documents used it**. No real
  fixture, so no parser: untested speculative parsing is worse than a missing
  position.

### Review -- measured on the real feeds, 2026-08-26

**Baseline, taken from the live site** (`/api/events?limit=2000`, 1596 events):
744 without a position, and the two sources own all of them --
**wmo 293/293 unplaced (0%)**, **meteoalarm 450/450 unplaced (0%)**.

**WMO, after.** Same aggregate, same code path, positions read from the CAP
documents:

| kept set | before | after |
|---|---|---|
| `wmo_max_severity_rank = 1` (Extreme only, the current wiring) | 0 / 91 | **72 / 91 (79%)** |
| `wmo_max_severity_rank = 2` (Severe and above) | 0 / 443 | **218 / 443 (49%)** |

Producers that draw their warnings are placed whole: Kazakhstan 77/77, Russia
48/48, Argentina 21/21, Algeria 19/19, Saudi Arabia 17/17, Ecuador 7/7. The
gap is one producer: China, 0/144, and India 0/34 -- see below.

**Meteoalarm, after: 0 / 454. Unchanged, and that is the honest answer.** Of
the 2564 warnings served by the ten country feeds this morning, **2 carry a
geometry** -- both from the UK Met Office, both level 2, so both below the
alerting threshold. The parser now reads them; today they do not exist.

**Verified live**, on an isolated instance (`:8317`, wmo + meteoalarm only, so
the running `:8300` was left alone): `/api/sources` shows both `up`, and
`/api/events` shows the WMO alerts arriving with coordinates and filling up
cycle after cycle as the CAP cache learns -- **24/91, then 62/91, then 72/91**,
which is the 40-document budget doing exactly its job and landing on the number
the offline measurement predicted. The 19 that stay unplaced are precisely the
producers that publish no shape: China 14, India 3, Italy 2. And **48 of those
events came back with `revision > 0`**: a position learned ten minutes late
reaches an open tab as a revision instead of waiting for the alert to be
re-issued. Spot-checked against the payload: "Nauyrzym district (Kostanay
Region)" lands at 51.41 N, 64.42 E, in Kostanay, Kazakhstan.

**Suite: 357 backend tests green (13 + 9 new), `ruff check`,
`ruff format --check`, `mypy` all clean.**

**No wiring change is required**: `WmoCapSource(poll, rank)` keeps its
signature, and the CAP cache defaults to memory. Two optional follow-ups for
whoever owns `main.py` and `config.py`:

- pass `cap_cache=settings.data_dir / "wmo-cap.json"` so the positions survive
  a restart (the cache is bounded to 20000 entries and evicts the oldest --
  unlike an NWS zone, there is a new CAP document per alert issued);
- `wmo_max_severity_rank = 2` would take the feed from 91 Extreme alerts to 443
  Severe-and-above, of which 218 placed. The setting also deserves a rename:
  it counts tiers down from Extreme, and its current name says otherwise.

### Not done, on purpose

- **China (144 alerts) and India (34)**: CMA publishes a `CPEAS Geographic
  Code` and a county name; NDMA publishes neither geometry nor geocode. There
  is no public table from a GB/T 2260 code to a shape, so placing them means
  sending county names to a third-party gazetteer -- which is bulk geocoding
  against Nominatim's policy, and one same-name collision puts a flood warning
  in the wrong province. Lesson 15.
- **The 31 US alerts relayed by WMO with a UGC geocode**: resolvable through
  `api.weather.gov/zones`, but they are duplicates of alerts the `nws` source
  already places, and it would cost two extra hops per zone at another agency.
- **CAP `<circle>`**: 0 of 771 real documents used it, so there is no real
  fixture and therefore no parser.

---

## One ladder for every hazard: CAP severity / urgency / certainty (2026-08-26)

### The measured defect

`/api/events?limit=2000` on the live site, 2026-08-26 10:26 UTC, 1579 events:

- **480 Meteoalarm, 461 of them SEVERE** -- the rank this product gives a M6.5
  earthquake. The most frequent title in the entire product was "Orange
  Thunderstorm warning" (216). Poland alone: 331 events, 328 severe.
- **215 WMO, all EXTREME.** On the aggregate itself, 103 alerts at `s` = 4 and
  **75 of them are one member's routine forest-fire-danger bulletins**
  (`mid` 070, Kazhydromet). Not one of the 103 claimed `c` = 4 (Observed).
- Of the 233 EXTREME events in the feed, **zero** were an earthquake, a tsunami
  or an eruption. Sorted by severity, the top 20 was 7 red heat warnings and 13
  identical "Forestfire" bulletins.
- 714 of 1579 events (45%) sat at or above the alarm threshold
  (`SEVERITY_RANK >= severe` in `store.ts`, and the `ALERT` log line in
  `pipeline.py`).

Root cause: five national colour codes, a magnitude ladder, a CAP rank and an
aviation colour code were all being flattened onto one five-step severity as if
they meant the same thing -- and of CAP's three axes only `severity` was read.

### The rule

`severity_for_cap` in `models/event.py`, extending `severity_for_quake` rather
than inventing a second philosophy:

- the agency's own rank is the base (CAP defines it in harm terms);
- `certainty` is this product's PAGER, the field that knows more than we do
  about whether the harm is REAL. Observed -> the rank at face value;
  anything else -> one rung lower, because a forecast of harm is not a
  measurement of harm. `Possible`/`Unlikely` -> one further rung down;
- `urgency` deliberately does NOT enter the base, except `Past` (the danger is
  over -> capped at MINOR). Severity is "how bad", urgency is "how soon", and
  collapsing them re-creates the flattening. Demoting the advance notice is
  also lesson 14 in a new costume;
- nothing promotes above the agency's own rank: no CAP field says who is
  exposed.

Applied to `meteoalarm` (via the harmonized awareness level, the one scale its
ten countries share), `wmo`, `nws`. Plus one unrelated calibration fix in
`hazards.py`: EONET gave a flat MODERATE to everything, which put eleven
drifting Antarctic icebergs on the rung of a felt M5.

### Measured after (same payloads, same ingestion filters)

| source | before severe+extreme | after severe+extreme |
|---|---|---|
| meteoalarm (469) | 463 | 17 |
| wmo (103) | 103 | 96 |
| nws (3) | 3 | 0 |
| eonet (54) | 1 | 1 |

Whole feed, alarm threshold: 714/1579 (45%) -> 124/1155 (11%). EXTREME went
from 233 events, none of them a measured disaster, to one: AEMET reporting
180 mm already on the ground north of Tarragona.

### Not done, on purpose

- **The 75 Kazakh fire-danger bulletins still sit at SEVERE.** Their CAP
  document carries no `description`, no `instruction` and no `responseType`:
  `Fire / Forestfire / Extreme / Future / Likely` and nothing else. Nothing in
  the payload separates them from a genuine extreme fire emergency. The two
  honest fixes -- per-member calibration, or a "forecast of conditions"
  product family -- both need a measurement over days, not one snapshot.
  Demoting every WMO forecast to reach them would also have demoted the Indian
  "Extremely Heavy Rain" over Uttar Pradesh, which is the trade lesson 19
  forbids.
- **The ingestion filters** (`meteoalarm_min_level`, `wmo_max_severity_rank`)
  are untouched. They decide recall, not rank, and changing them needs its own
  before/after.
- **The ash SIGMET threshold** (`SEVERE` above 25000 ft): all nine live SIGMETs
  are below it, so no measurement could say whether moving it helps.
- **`cyclone_severity`**: already anchored on Saffir-Simpson, i.e. on harm.

---

# Upgrade 2026-10-26 -- native app, alerting, sources, design

## What the owner asked (2026-10-26)

Upgrade the whole project with Fable; use every tool and access we already
have; use ScanGithub; liaise with the other agents; adopt the SentinelHouse
design; take the whole system and structure back in hand; build the SOSForge
APK -- native, NOT a WebView, with real mobile funnels; perfect the sources,
the notification system, prevention and alerting; widen, perfect, complete
on every point.

## Decisions taken by default (the owner can overturn any of them)

- **Native stack**: Kotlin + Jetpack Compose, same pins, scaffold and
  `build.sh` shape as `SuiteForge/GSTATSFORGE/android` (the fleet's proven
  native app), Sentinel House kit (Lunar / Soft, IBM Plex, the mint thread,
  Fold 600 dp rule, 4 text sizes). No WebView anywhere. Package
  `co.soclose.sosforge`, minSdk 26, targetSdk 36. Lives in `android/`.
- **Map**: MapLibre Native Android, same OpenFreeMap style as the web. A map
  that cannot start degrades, the feed keeps running (same rule as the web).
- **Background alerts without Firebase in v1**: an opt-in "Watch" foreground
  service holding a zone-filtered websocket, plus a WorkManager fallback.
  FCM needs a Firebase project (an owner account action) and routes every
  alert through Google; the product is key-free. The app must say plainly
  when the watch is NOT running (battery optimisation, permission refused,
  socket dead): the freshness rule applies to alerts exactly as to the feed.
- **Release key outside the repo**: `~/.soclose/android/sosforge.properties`
  + `sosforge-release.jks`, like GStats. The APK goes to
  `VsCodeN30/_apk-drops/sosforge/` with a CHECKLIST.
- **Not done without the owner's go**: production deploy to the helper VPS,
  Play Store, installing on the owner's Fold.

## Contract between the backend and the app (additive: the web is unchanged)

- `/ws?zones=lat,lon,radius_km;...&min_severity=...&kinds=...` -- snapshot
  and deltas filtered server-side, `tick` ALWAYS sent. No parameter = today's
  behaviour, byte for byte.
- `GET /api/events` gains `lat`, `lon`, `radius_km`.
- `GET /api/guidance?lang=` -- prevention catalogue per hazard kind (before,
  during, after), short imperative lines, every line carrying the official
  source it comes from. One catalogue so the web and the app never disagree
  on what to do in an emergency.
- `GET /api/version` -- `{api, features[]}` so the app can detect a server
  that predates the contract and fall back to client-side filtering.
- The client ALWAYS re-filters what it receives (defence in depth: a server
  that ignored the filter must not flood the phone with the world).

## Lanes (Fable subagents, one git worktree each, disjoint files)

| Lane | Scope | Files |
|---|---|---|
| A -- app | native Android app, funnels, watch service, notifications, signed APK | `android/` only |
| B -- alerting API | the contract above, zone relevance, guidance catalogue | `backend/app/main.py`, `hub.py` (critical), new modules, tests |
| C -- sources | audit every source live, ScanGithub research, add only what runs against the real API | `backend/app/sources/`, registry, tests |
| D -- web | SentinelHouse charte on the web UI, notification and watch funnel | `frontend/` only |
| E -- system audit | read-only review of the whole system and structure | none (report) |

Critical files touched by lane B (`hub.py`, `main.py`) and lane C
(`sources/*.py`): this section is their written plan. `pipeline.py`,
`dedupe.py` and `store/ring.py` are NOT in any lane's scope; a finding there
comes back to me first.

## Port move 5273 -> 5380 (flagged by adsagent)

5273 is AdsForge's declared Vite port (its CLAUDE.md, vite.config.ts,
scripts/dev.sh): two dev servers would fight for it, or an agent would test
the other product's UI for an hour. SOSForge moves to 5380 (free, undeclared,
next to its 8300 / 8380). Me: Makefile, README, CLAUDE.md, .env.example,
tools/responsive.py, and the CORS default in `backend/app/core/config.py`
(one line). Lane D: frontend/vite.config.ts (with strictPort) and
vitest.config.ts. The VPS is untouched: production does not use Vite.

## Integration (me)

- [x] baseline gates recorded before any merge: pytest 486 passed, vitest
      166 passed (19 files), ruff clean, mypy clean (40 files)
- [x] lane B merged, gates green (f93acd6), then lane F (3c25a60). One
      interaction caught and pinned (4f3b22f): an alert re-listed past
      `expires` is retracted by the pipeline (F) and must reach the phone's
      cursor `removed` (B). 635 backend tests, agent 43, ruff + mypy clean.
      The pinned snapshot grew 331 -> 879 KiB; JSON deflates ~8.5x and
      uvicorn negotiates permessage-deflate by default, so ~100 KiB on the
      wire. Accepted.
- [x] lane C merged (5d6733d) and integrated (47092b4: registry built,
      zones match `bbox`, change log judges the previous box). Live on the
      integrated code, :8370, 2026-10-26 21:31 UTC: 32 sources, 32 up, 0
      degraded; the four new ones all with events (imo 15, imo-volcano 3,
      jma-volcano 12, ncs 300 seen / 48 ingested); 101 of 928 events carry a
      bbox. `space` and `jma-tsunami` saw 0 CURRENT events: their only items
      were expired and are now withdrawn at the source, as intended.
- [ ] lane D merged, screenshots at 390 / 1440 px, both themes, measured
- [x] lane A: native app (515eae7, `android/` only), 263 tests, the whole
      funnel + watch service + map run on emulator 5590 under the adb_file
      lock, 4 real notifications. Signed APK 0.1.0 (code 5), sha256 0307549...,
      signer verified with apksigner; dropped in `_apk-drops/sosforge/` with
      its CHECKLIST. Separate PR #4 (touches nothing deployed). Then 0.1.1
      (code 6, d537570): the clock-skew fix lane D found in the web, same
      rule; sha256 971ebc3..., same key, unit tests only (no emulator rerun).
- [ ] lane E findings reproduced one by one before any fix (lesson 25)
- [ ] commits by explicit paths only (lesson 26)
- [ ] review section written here, lessons captured

## Production update, stage 1 (2026-10-26)

- [x] PR #3 open, now backend + sources + web, ready for review, CI green
      on the final state (backend, frontend, agent). `main`'s own CI has
      been red since 2026-08-26 (`No module named 'app'`); PR #3 fixes it, so
      PR #4 (android only) goes green once #3 is merged.
- [ ] merge: refused by the permission classifier ("merge without review").
      Waiting for the owner to review / merge, or to allow it.
- [x] lane D merged into the PR (14ca365): 246 frontend tests, panel fix
      verified on the captures.
- [ ] BLOCKER found by lane D before merge: the pinned snapshot is 118 KiB
      on the wire (52 before) and the 15 s watchdog runs while it downloads,
      so below ~64 kbit/s (was ~28) a fresh tab reconnects forever. Fix:
      chunked snapshot (`snapshot.more` + `snapshot_more` messages), server
      by lane B, client by lane D. PR #3 back to draft until it lands.
- [ ] then on helper-vps: tag the running images for rollback, copy the
      journal out of the volume, `git pull && docker compose up -d --build`,
      verify /readyz, /api/version, a live socket, the UI.
- [ ] then the host vhost `/ws` block: the three forwarded headers,
      `nginx -t`, reload, verify the API sees the real client address.

## Follow-ups (not in PR #3 / #4)

- **The tick is now the bandwidth floor** (lane B): each 1 Hz tick is ~1 KiB
  on the wire, 8.3 KB of JSON, mostly the health of 32 sources, so ~8 kbit/s
  sustained. Send `sources` only when they change (protocol change for web,
  app and the agent, opt-in like `chunks=1`).
- APK is 39 MB because MapLibre ships three ABIs: split per ABI for the Fold.
- es / ja / id strings of the app and the 28 guidance lines flagged
  `needs_review` need a native reader.
- `specialUse` needs a Play Console declaration before any store release.
- ScanGithub scans 164, 165, 166 are queued behind fleet scan 163 (no cancel
  endpoint): read their libraries when they complete.
- `read_journal` skips events dated more than 24 h ago, so long-running
  alerts vanish until the next poll after a restart (lane F).
- Structure (lane E): sources registry as a table, `protocol.py`, routers;
  behind a golden contract test, after these PRs merge.

## Liaison

The 12 peer sessions are told what SOSForge is doing. Asked specifically:
`sentinelhouse-e3` (which design files are canonical), `gstatsforge-6a`
(native scaffold and build pitfalls), `agentfarm` (device-farm test protocol).

Answers received and relayed to the lanes:

- **agentfarm**: emulators 5584 / 5590 for the full functional test, every
  adb call through `adb_file.py` with the per-serial lock. The Fold only with
  a slot and its GO. Farm production phones (192.168.8.x and the four USB
  serials) never: live social accounts.
- **sentinelhouse-e3**: `charte.css` is the token source (Lunaire `:root`,
  Doux `[data-theme="doux"]`), align with `sentinel.css`, never fork it.
  Frontiers 599/600 and 779/780 only. Severity hues fixed across themes,
  a glyph of a different shape per severity, AA measured on both themes.
- **gstatsforge-6a**: copy the kit from the CURRENT tree (0.2.4) and note
  the source commit; TileRow, text heights, screenshot method, live-stream
  single source. No shared kit library exists yet (owner decision).
- **ebookforge-84**: JDK 21, release gate (permissions allowlist, 16 KB
  aligned .so, signer sha256, no dev host).
- **agentkr**: cursor + ETag/304 polling, quiet-hours rules (an extreme
  alert near the user is never held).
- **aiblog-c5, clip-generator-local-67**: auth handoff and Glance widgets,
  not needed for a key-free app.

## Lane E findings -> owners (audit 2026-10-26, top four re-measured by me)

Re-measured on production before dispatch (lesson 25): a fresh tab's snapshot
reaches back 8.3 h; 49 of 70 severe/extreme/tsunami events and 264 of 346
ongoing alerts are missing from it. `/ws` sends no forwarded address and
uvicorn runs without `--proxy-headers`, so the 24-socket cap is shared by the
whole site. On a phone `WatchPanel` is not mounted while the sheet is
closed. jma-tsunami has ingested 12 257 times against 181 for jma.

| # | Finding | Owner | Files |
|---|---|---|---|
| 1 | snapshot misses ongoing / severe | B (composition), D (client 1000 cut), A (app) | main.py / scope.py, store.ts |
| 2 | 24 tabs for the whole site | F (repo side); VPS host vhost = owner go | deploy/nginx.conf, backend/Dockerfile |
| 3 | location alarm dead on phones | D | App.tsx, WatchPanel, store |
| 4 | escalation never sounds | F (server `escalated` flag + agent), D and A (consume it) | pipeline.py, agent/ |
| 5 | restart resurrects withdrawn events | F | store/ring.py |
| 6 | expired alerts flap every 5 min | F (pipeline), C (jma_tsunami skips expired rows) | pipeline.py, sources/ |
| 7 | depth rule bypassed (EMSC etc.) | C | sources/ |
| 8 | tsunami counter 0 during a warning | F (counter), D (banner 6 h cutoff) | ring.py, App.tsx |
| 9 | swarm counts itself, duplicates | F | swarm.py |
| 10 | half-dead source shows green | C (degraded + last_event_at), D (footer) | sources/base.py |
| 11 | silence sweep ignores source health | F, MEASURE on the journal first | ring.py |
| 12 | socket stuck in CONNECTING | D | live.ts |
| 13 | agent swallows outage events | F; A applies the same rule to the watch service | agent/ |
| 14 | aftershock forecasts lack `expires` | C | sources/aftershock.py |
| 15 | security headers sent twice | me, at deploy (owner go) | VPS host vhost |
| 16 | Meteoalarm HTML entities; geocode global queue | C; me | sources/, geocode.py |
| -- | docs drift (19/26/28 sources, test counts, API docs) | me, at integration | README, CLAUDE.md, .env.example |
| -- | nginx 1.27 EOL, CI gaps | F | frontend/Dockerfile, .github/ |
| -- | backend lockfile | owner decision | -- |
| -- | structure (registry, protocol, routers) | me, after B merges, behind a golden contract test | main.py |

Lane F (new) owns the critical files no other lane holds: `pipeline.py`,
`store/ring.py`, `swarm.py`, `agent/`, the Dockerfiles, `deploy/nginx.conf`,
CI. This section is its written plan.

## Alerting contract v2 for the native app (2026-10-26, lane B)

Additive. With no new parameter, `/ws` and `/api/events` answer with the
same messages and the same body keys as before; the only change a legacy
client sees is the snapshot composition (below), asked for by the
orchestrator after the production audit. `hub.py` keeps its slow-client
eviction policy untouched: a scoped client gets a narrowed message (or
none) and then goes through the same bounded queue and the same eviction.

- [x] `app/scope.py`: `zones` (<= 10, lat/lon bounded, radius 1..2000 km),
      `min_severity`, `kinds`, `unplaced` (`drop` | `all` | ISO country
      list). Great-circle match on the event's point, and since lane C on
      its `bbox` when the source published a shape (`Zone.touches`).
      Events with no position: dropped by default and COUNTED
      (`unplaced.dropped`), or delivered by country / all on request.
- [x] Snapshot composition (`scope.compose`): latest N primaries + every
      older primary that is ongoing, severe-or-above or tsunami; the zone
      filter runs BEFORE the cut. Same composition for v2 full REST reads.
- [x] `app/hub.py`: `Client.scope` + held ids; tick always passes; an
      event/update that stops matching a held id becomes
      `purge reason=out_of_scope`; purges narrowed to held ids; snapshot
      ids held before the first await. `changelog.record` cannot break the
      fan-out.
- [x] `app/changelog.py`: in-memory log with, per entry, the event's
      matching fields BEFORE the change, so a REST delta can tell "left
      your scope" from "never was in it". Seeded from the store after the
      journal replay and backfill. Opaque cursor `<epoch>:<seq>`.
- [x] `app/main.py`: `/ws` params (refused with an `error` message, then
      close 1008), `/api/events` v2 (`lat`/`lon`/`radius_km`, the ws scope
      params, `since`, ETag + `Cache-Control: no-cache`, 304), legacy path
      byte-for-byte (and deliberately no ETag), `/api/version`,
      `/api/guidance`.
- [x] `app/guidance.py` + `app/data/guidance.json`: 13 kinds x 3 phases x
      5 languages, 753 lines, each with source URL, source language and the
      verbatim excerpt it paraphrases. Every excerpt re-checked as a
      substring of the fetched page (680 on a fresh fetch, 73 against the
      saved page where the site refuses plain curl).
- [x] Tests: test_scope, test_changelog, test_ws_contract,
      test_events_v2, test_guidance (113 new; mutation-checked).
- [x] Live measurement on :8310 (review below).

### Chunked snapshot, opt-in (`/ws?chunks=1`)

The pinned snapshot in one message regressed slow links: the web's 15 s
silence watchdog runs while it downloads, so a fresh tab closed mid-snapshot
and reconnected forever. Pre-chunking web builds THROW on an unknown frame
and installed macOS agents are old, so chunking is opt-in:

- without `chunks=1`: the pre-v2 snapshot rule, byte for byte in keys and
  content (latest `snapshot_size` primaries, scope applied if given, no
  pinning, no `more`);
- with `chunks=1` (any other value: `bad_chunks`, error + 1008): the
  composed snapshot (latest + every ongoing / severe+ / tsunami primary,
  scope before the cut) as `snapshot` + `more: N`, then `snapshot_more`
  `{events, remaining, server_time}` chunks in composition order, all
  before the first queued delta, every id held from the start. Chunks are
  cut at 40 events or 32 KB of JSON, whichever comes first; the first
  message is the first chunk.

Measured on :8310, permessage-deflate as negotiated by uvicorn 0.54
(server_max_window_bits=12), real wire bytes through a counting proxy and a
deflate simulator that matched them to the byte:

| | messages | largest on the wire | floor for no 15 s gap |
|---|---|---|---|
| pre-merge (= no opt-in) | 1 (300 events) | 54.6 KiB | 29.8 kbit/s |
| PR #3, one message | 1 (469 events) | 79.7 KiB | 43.5 kbit/s |
| `chunks=1` | 18 (469 events) | 6.9 KiB (total 81.6) | 3.8 kbit/s |

### Not done, on purpose

- **A magnitude-dependent reach** for earthquakes (the local agent's felt
  radius): the zone is the client's own radius, by contract.
- **The 1 Hz tick costs about 1 KiB on the wire** (8.3 KB of JSON, 28
  sources' health): roughly 8 kbit/s sustained. Below that, a client that
  got its snapshot still falls further behind every second and is evicted
  at the queue bound. Slimming the tick (sources only when they change) is
  a protocol change for lanes D and F, not done here.

---

# Round 2 (2026-10-27) -- live, offline map, SEO, app download, UI, sources

## What the owner asked (2026-10-27)

Do everything yourself and put it all live on https://sosforge.soclose.co;
install the APK on his phone and check that the whole notification system
works; check "use my location"; pre-download the OpenFreeMap map so it is not
fetched every time; make the site fully indexable; let people download the
Android APK from the public site; responsive on every format and screen; put
the footer's source list in a slider; fold the kind filters into a button;
use ScanGithub to fill what is missing (climate, live change, more hazards).

## Blocker: the merge

`gh pr merge 3` is refused twice by the permission classifier ("Merge Without
Review"), even with the owner's go. Not worked around: no direct push to
`main`, no deploy of an unmerged branch. The owner merges on GitHub, or adds
a permission rule for `gh pr merge`. Every "live" item below waits on it.

## Measured before deciding

- OpenFreeMap tiles: `cache-control: max-age=315360000`, dated immutable paths
  (`/planet/20261025_080012_pt/{z}/{x}/{y}.pbf`), Cloudflare HIT. The browser
  already never re-downloads a tile it holds. Style 86400 s, TileJSON 3600 s.
  So a VPS tile proxy buys nothing. What is missing is OFFLINE: the map must
  still draw when the network drops in a disaster. -> service worker cache for
  the tile host (capped, low zooms precached at idle) + offline packs in the app.
- `frontend/public/` already has robots.txt, sitemap.xml, manifest, sw.js
  (shell cached, `/api` and `/ws` never intercepted) and full OG/Twitter/JSON-LD.
  SEO work is completing that, not starting it.

## Contract: the APK download (lane G serves it, lane A reads it)

`GET /download/latest.json`, `Cache-Control: no-cache`:

```json
{"app": "co.soclose.sosforge", "version": "0.1.1", "version_code": 6,
 "url": "/download/sosforge-v0.1.1.apk", "size": 40000000,
 "sha256": "<hex>", "cert_sha256": "610d345a...bdf8", "min_sdk": 26,
 "released": "2026-10-27", "notes": {"en": "...", "fr": "..."}}
```

The APK is served as `application/vnd.android.package-archive` with
`Content-Disposition: attachment`. APK binaries never enter git nor the docker
image: they live in a host directory bind-mounted read-only into the web
container, filled by a script that also writes `latest.json` from the APK
itself (sha256, size, version read back with aapt/apksigner, never typed).

## Lanes (one git worktree each, disjoint files)

| Lane | Agent | Owns | Delivers |
|---|---|---|---|
| G | fresh | `frontend/index.html`, `frontend/public/**` (sw.js, robots, sitemap, manifest, new `/download/` static page), `deploy/nginx.conf`, `docker-compose.yml` (downloads mount), `tools/publish_apk.py`, `downloads/` (gitignored) | SEO completed and measured (Lighthouse SEO), APK download page + latest.json, offline tile cache in sw.js |
| H | lane D resumed | `frontend/src/**` (components, App, styles.css, i18n), `tools/responsive.py` | sources slider (a down source never hides in the scroll), filters behind one button, "Get the app" entry, "use my location" verified, responsive at every format (320 px to 4K, landscape, foldables, 200 % text) |
| C2 | lane C resumed | `backend/app/sources/**`, new `backend/app/climate.py` + its route, new `frontend/src/components/ClimatePanel.tsx` (I mount it) | sources found through ScanGithub + probed live; live climate indicators each with its own as-of date; new sources map onto EXISTING kinds (no contract change) |
| N | lane B resumed | `tools/drill.py` (new, no production code), fixes in hub/scope/changelog only if a drill proves a defect | drill harness that injects real-shaped events into a local server, then proves every alert path: web alarm, macOS agent, websocket scope/purge/escalation, `/api/events` cursor |
| A | lane A resumed | `android/**` | 0.1.2: offline map packs for the user's places + world low zooms, update check from `latest.json`, location flow verified, full notification E2E on the emulator with `tools/drill.py` |
| P | fresh | `backend/app/main.py`, `pipeline.py`, `store/**`, `core/**`, `backend/Dockerfile`, `pyproject.toml`, `agent/**` | measured efficiency (CPU, RSS, fan-out at 1/100/1000 clients, startup replay, journal growth, loop lag, latency), fixes with before/after |
| Q | fresh | new `tools/audit_live.py` + `make audit` only | live data audit, production vs branch: freshness lag, validity, cross-source precision, noise vs importance, missing major events; defects routed with record ids |

## Me

- [ ] plan committed, lanes briefed
- [x] Fold: 0.1.1 installed through the adb queue (owner go, 2026-10-27,
      10:16:58 -> 10:17:01, 3 s): installed base.apk sha256 matches the drop,
      versionCode 6. Notifications and location not granted: the owner's own
      first-run funnel. Reported to agentcockpit.
- [x] reply to agentcockpit with what is needed from the owner (merge #3 and
      #4; optional Search Console, FIRMS key, Play Console, native review)
- [x] production read (2026-10-27, read-only): 28/28 sources connected, no
      last_error, a tick every second, snapshot 300 events / 312 KB raw. A
      +3 s local-vs-server skew was the link (ssh RTT 6 to 21 s at that
      moment), not the server: the VPS is NTP-synchronised, the Mac is
      +0.13 s from time.apple.com.

## Defects found by the drills, routed

| Found by | Defect | Owner |
|---|---|---|
| N | Meteoalarm lifts never reach anyone: an Update carries a NEW identifier and `references` the old one (FR 143/161, IT 120/120, old id never still listed 0/419); `references` ignored, and Meteo-France's AllClear (level 1 green) dropped by select(). Lifted orange warnings stay until `expires` or the 6 h sweep | C2 |
| N | ws quota refusal is a 403 handshake rejection, never close 1013: `close(1013)` runs before `accept()` in websocket_endpoint | P |
| N | web alarm never rings for an escalation: `alarmed` keyed by id only (M6.4 -> M7.3 = one notification) | H |
| N | web never closes the system notification of a cancelled / relocated-out event (a cancelled EEW stays in the tray) | H |
| N | macOS agent silent on an EEW cancel and on a quake relocated out of reach | P |
| N | macOS agent judges area warnings by their centre, ignores `bbox` (UK amber 232 km from Paris: silent) | P |

| Q | duplicates on screen: dedupe `assign()` matches another agency's newer entry before the event's own and re-appends it every poll (usgs:us7000ttfe + emsc:20261027_0000114 both shown) | P |
| Q | two quakes folded into one cluster (us6000u4t9 hidden inside us6000u4t8; 13 on prod-09) | P |
| Q | each cyclone served 2-3 times with different severities (Champi, Arnab, Vance, Olana: GDACS / NHC / EONET) | P |
| Q | the first estimate stays the face (Bonin: JMA EEW M7.5 EXTREME vs M6.2-6.5 everywhere else; Bouvet GEOFON 6.07 vs 5.8) | P + C2 (`preliminary`) |
| Q | journal replay restores events the current rules would reject (36 of 37 post-deploy defects) | P |
| Q | major quakes vanish after 3 days (USGS M7.0 Nagqu 10-22, PAGER orange): keep M6.5+ / orange-red 14 days as past events, owner ask "tout l'historique" | P |
| Q | PHIVOLCS revised bulletins kept as extra quakes (53 of 193) | C2 |
| Q | USGS merged ids kept (aka2026vddzqy inside us6000u4t8) | C2 |
| Q | INGV re-identified events kept twice (46940061 -> 47630362) | C2 |
| Q | NWS PKZ767 (Bering Sea) marker placed off Greenland: centroid averaged across the antimeridian; clear `nws-zones.json` on deploy | C2 |
| Q | INGV stamps "Italy" on foreign quakes (M6.1 Vanuatu) | C2 |
| Q | footer "Last event 40s" for re-listed old events (BMKG newest is 29 h old): breaks the freshness rule | C2 (field) + H (label) |
| Q | static text says "Twenty-six" / "nineteen" sources, /api/sources lists 32 | G |
| Q | `/download/latest.json` answers 200 with the SPA HTML on production | G |

Lane Q result (commit 1fa5ed2, merged): `tools/audit_live.py` + `make audit`.
No important event inside the horizon is missing (every USGS significant /
M5.5+, EMSC M5.5+, GDACS red cyclone, NHC storm is served). The round-1 deploy
removed 180 expired German Meteoalarm warnings, 8 all-clear items, the
expired JMA tsunami forecasts, 4 finished GDACS droughts, a stale SWPC G3 and
a false Sicily swarm; BMKG serves again.

Lane N result (commit 4970235, `tools/drill.py` + `tools/drills/`): `check` 67
pass / 6 fail across v1, zoned fg/bg, drop, poll and agent clients; web drill
15 pass / 3 fail. Every failure is one of the rows above.
- [x] PR #3 merged (772ad82, 2026-10-27) and DEPLOYED: b18a272 -> 772ad82,
      rollback images sosforge-{api,web}:rollback-b18a272 + data copy
      /root/backups/sosforge-20261027T100237Z. Verified from outside: /readyz
      32/32 sources up, /api/version api 2 with every v2 feature, zone +
      cursor + ETag 304, ticks 1.01 s; chunked snapshot complete in 0.06 s
      measured inside the server (the 12 s seen from the Mac was its
      saturated link). Host vhost /ws now forwards X-Real-IP /
      X-Forwarded-For / X-Forwarded-Proto (backup, nginx -t, reload).
      Pings to agentcockpit before and after.
- [x] PR #4 merged (6685dce, owner go 2026-10-27): the Android app source
      (android/ only, CI green). Nothing deployed by it.
- [x] lane N merged (351f161): drills + guards, pytest 759
- [x] lane H merged: vitest 299, tsc, build; responsive 27/27 viewports
- [x] lanes G (11925b4), Q, P (1b64666) merged: pytest 847, vitest 319,
      agent 58, ruff, mypy, tsc, build
- [x] PR #5 adversarial review (92 agents): 41 findings judged, 35
      confirmed (2 high, 21 medium, 12 low), 6 refuted. Web findings -> H
      (scratchpad pr5-review-web.md), tool findings -> N
      (pr5-review-tools.md). HIGH: Near me hides unplaced warnings;
      an escalation re-shown without `renotify` is silent.
- [x] lane C2 merged (8a96c57): Meteoalarm lifts (references / AllClear),
      /api/climate (7 live indicators, dataset dates), US Drought Monitor,
      UK EA built off (5/5 duplicates of Meteoalarm UK), lane Q's source
      defects, `label` / `last_event_at` / `newest_event_time` in
      /api/sources. Gates: pytest 884, vitest 334, mypy 52 files.
- [x] lane G follow-up merged (f771f42): automatic offline precache 1.47 MB
      transfer (was 17.3 MB), the rest on request or known unmetered link.
- [x] WMO two tiers globally: REJECTED on measurement (today: +164 events,
      125 moderate + 30 minor, relays of NWS and Meteoalarm UK, 55 bare
      "Forestfire"). A targeted tier-2 rule for uncovered issuers and kinds
      goes to C2, numbers before shipping.
- [x] lane N2 merged: the 4 tool findings fixed with tests (drill signals,
      web_alarm teardown by PID, responsive.py Chrome ports and profiles),
      agent expectations match lane P. On the merged tree:
      `tools/drill.py check` 73 passed, 0 failed (every scenario x every
      client, the Meteoalarm lift included, quota close 1013); web_alarm.py
      18/18 on lane H's web (N2's run).
- [ ] follow-up, not urgent: scope.split() serializes each event then main.py
      serializes the chunk again: 4.14 -> 2.33 ms per chunked snapshot if
      passed through (lane N2's measurement, byte-identical output)
- [x] lane C2 WMO tier 2 merged (70a599d): +5 placed alerts (3 Colombian
      landslides, Syria flood, Chad heat), IDEAM re-issues collapsed
- [x] lane H polish merged: the 31 web review findings fixed (table in
      lane H's report), place search scopes the feed with nearest events,
      climate panel, offline map button, honest footer freshness. Gates on
      the merged tree: pytest 900, vitest 428 (39 files), tsc, build
- [x] final review of PR #5 (92 agents): recheck 34/35 fixed (#4 partly:
      a non-ongoing tsunami-flagged quake vs the window); new findings
      outside sources: 34 confirmed, 0 high, 16 medium, 18 low. Routed with
      evidence: H 17 + #4, G 11 (nginx access log with query + IP, language
      shells uncached, sw Wi-Fi upgrade continuing on mobile, publish_apk
      downgrade check local only), C2 3 (ENSO synopsis, NSIDC caveat), P 3
      (httpx and ScopeError logs carry places). Sources findings: skeptics
      re-running after the rate limit.
- [x] lane P merged (128127f): opt-in `tick=lite` (42.6 -> 1.37 MB/h raw on
      the app's background URL), privacy findings closed (httpx Nominatim
      URLs, ScopeError reasons, stricter redact_query). pytest 920.
- [x] lane G review fixes merged: all 11 fixed with tests that fail on the
      old code (language shells no-cache, `sos_private` nginx log + log cap,
      Wi-Fi recheck per file, publish_apk checks what the server serves,
      byte-capped tile cache). vitest 435, pytest 935.
- [ ] deploy step to add: the HOST vhost access log keeps full query
      strings: a redacted log_format for sosforge.soclose.co (conf.d,
      nginx -t, reload); deploy order web image -> make publish-apk -> the
      two rsync steps (versioned files --ignore-existing, then latest.json)
- [x] fixes landed (H 18, G 11, C2 6, P 3) and lane C2's branch merged
      (0cc11f6): pytest 963, vitest 458, agent 58, drills 73/73
- [x] recheck workflow at 0cc11f6 (24 agents): 37/38 fixed (P's
      redact_query keeps parameter NAMES verbatim), 8 regressions confirmed
      (2 medium: overseas places matching the parent state through the
      geocoder's country; a whole-source freshness baseline), 6 low. Last
      round sent to H, C2, P.
- [x] round-2 deploy scripts written (scratchpad): nginx -t of the NEW web
      image inside the compose network before the swap, checkout and
      :latest restored if a pre-swap step fails; host vhost access log
      without query values (conf.d log_format + vhost access_log, nginx -t)
- [ ] then merge lane C2's WMO country flags (9603657: 58/58 WMO alerts
      flagged, 0 in production; Greek pairs titled by hazard) and the
      Meteoalarm colour floor (owner rule: an official orange is never shown
      below moderate, red never below severe)
- [ ] then owner go on PR #5, merge, deploy, APK published
- [x] app 0.1.2 (lane A, branch lane-a-app-0.1.2, PR #6): the Fold location
      bug fixed (request survives the step change, last known from every
      provider, fused + network + GPS for 30 s, honest timer), near me by
      default, onboarding with lane K's art and real captures, offline
      packs (world z0..3 54 MB, place 21 MB, unmetered only), update check
      pinned to the release certificate, honest privacy wording. APK sha256
      d56b0c20...a6e9b3, versionCode 7, same signer; copied to _apk-drops
      with its checklist. I reviewed the welcome, location-wait and Live
      captures myself.
- [x] Fold: 0.1.2 installed at 20:42 device time when it came back (queue,
      install -r only): installed sha256 d56b0c20...a6e9b3 matches, versionCode
      7, the owner's grants kept (notifications, approximate location).
      Reported to agentcockpit.
- [x] lane P: opt-in lighter tick (`tick=lite`) merged. Measured ON THE WIRE
      by lane A (dumpsys netstats, background zoned socket, 6 min windows):
      full tick 6.59 MB/h rx on lane P's server, lite 0.26 MB/h (x25 less);
      production today 4.00 MB/h (0.1.3 stays on the full tick until
      /api/version lists tick_lite). Correction: OkHttp 4.12 DOES negotiate
      permessage-deflate (production answers server_max_window_bits=12);
      that is why the wire figure is far below the 42.6 MB/h raw one.
- [x] drill: the timeline hook raised on Hub.broadcast(..., lite=) and the
      drill server sent no tick at all (found by lane A); fixed in f97a4e8,
      `check` now asserts the heartbeat (mutation-checked), 75/75.
- [ ] app 0.1.3 (lane-a-app-0.1.3: 1997fe1 lite tick, measured; 5fa2760
      offline packs through a stripped style copy, NOT proven on a device).
      APK cd2219ad...955223, same signer, kept out of _apk-drops until the
      proof. The emulator stays off: free swap 962 MB at 15:45, under
      agentfarm's 3 GB line; agentfarm pings when the host is clear. If the
      copy is not used, drop 5fa2760 and rebuild from 1997fe1.
- [x] round 2 final head 138f632: pytest 981, vitest 468, agent 58, drills
      75/75, CI green on PR #5 (backend, frontend, agent). Waiting for the
      owner's go to merge and deploy (scripts ready in the scratchpad).
- [x] Round-2 regression found by --near: Near me at a granted position (what
      real visitors get) shows NO event above the fold on 280x653, 320x568,
      360x640, 375x667 and 568x320, where production shows 1 to 4. Place mode
      fails the same five. Fix on branch fold-fix-2026-10-27 (from b1e5bc2),
      judged plan "same places, shorter controls" + grafts:
  - [x] 1. ScopeBar: the two `.scope-elsewhere` pills become ONE control, one
        `.scope-count` per count (far danger permanent, zero included;
        unlocated with its own "?" glyph and full label, only when > 0), the
        two labels joined by `scope.counts.sep` in the control's name
  - [x] 2. styles.css base: `.scope-elsewhere` wraps (16 px radius, not a
        pill), `.scope-count` parts, the amber glyph per part
  - [x] 3. App.tsx: Kpis short labels on a phone, `panel-scoped` on the
        panel in Near me / place, `data-scope` on `.app`
  - [x] 4. i18n: `kpi.quakes.short`, `kpi.maxmag.short`, `kpi.tsunami.short`,
        `scope.counts.sep` in the five dictionaries
  - [x] 5. phone block: header, kpi, filters (inset search border), scope bar
        (inset switch), banner paddings
  - [x] 6. short-screen block: the scoped landscape grid (filters full
        width, feed left, scope bar right); counters stand down on portrait
        phones under 600 px tall outside World
  - [x] 7. under 600 px: the scope switch drops its decorative glyphs
  - [x] 8. tests: phoneFold.test.tsx (one control, its name, per-part amber,
        short labels on a phone, panel-scoped + data-scope), 14 tests,
        mutation-checked (each of three reverts fails its test)
  - [x] 9. verify: tsc, vitest, build; responsive.py World / --near /
        --place, 29 viewports, >= 48 px of the first event on the 6 small
        ones; shots of iPhone SE 1 and landscape 568, both themes
  - [x] 10. review section: before/after table, residual risks

### Review -- the phone fold (fold-fix-2026-10-27, 2026-10-27)

Measured with the integrator's tools/responsive.py (measure() + verdict(),
plus the first `.item` box), one Chrome at a time, live data from :8341,
Near me at 48.85,2.35, place "Ko Samui". Before = b1e5bc2, after = this
branch, run back to back. Cells: tool verdict, first event top / px of it
visible (viewport height minus top, capped by the row's bottom).

| en | World before | World after | Near me before | Near me after | place before | place after |
|---|---|---|---|---|---|---|
| 280x653 | pass 605/48 | pass 513/140 | FAIL 691/-38 | pass 561/92 | FAIL 691/-38 | pass 561/92 |
| 320x568 | pass 555/13 | pass 465/103 | FAIL 659/-91 | pass 466/102 | FAIL 659/-91 | pass 466/102 |
| 360x640 | pass 597/43 | pass 525/115 | FAIL 701/-61 | pass 525/115 | FAIL 701/-61 | pass 573/67 |
| 375x667 | pass 624/43 | pass 552/115 | FAIL 676/-9 | pass 552/115 | FAIL 728/-61 | pass 600/67 |
| 568x320 | pass 306/14 | pass 286/34 | FAIL 358/-38 | pass 238/82 | FAIL 420/-100 | pass 238/82 |
| 390x844 | pass 681/117 | pass 609/116 | pass 733/111 | pass 609/116 | pass 785/59 | pass 657/91 |

| fr | World before | World after | Near me before | Near me after | place before | place after |
|---|---|---|---|---|---|---|
| 280x653 | pass 595/58 | pass 513/140 | FAIL 673/-20 | pass 561/92 | FAIL 673/-20 | pass 561/92 |
| 320x568 | pass 538/30 | pass 465/103 | FAIL 641/-73 | pass 466/102 | FAIL 641/-73 | pass 466/91 |
| 360x640 | pass 597/43 | pass 525/115 | FAIL 701/-61 | pass 539/101 | FAIL 701/-61 | pass 573/67 |
| 375x667 | pass 624/43 | pass 552/115 | FAIL 728/-61 | pass 552/115 | FAIL 728/-61 | pass 600/67 |
| 568x320 | pass 306/14 | pass 286/34 | FAIL 358/-38 | pass 238/82 | FAIL 420/-100 | pass 238/82 |
| 390x844 | pass 701/112 | pass 628/96 | pass 753/91 | pass 628/139 | pass 805/39 | pass 676/71 |

All 29 viewports, after: 29/29 in World, Near me and place, en AND fr
(before, en: 29, 24, 24). The unmodified tool exits 0 in World and --near;
with --place it fails all 29 on "the place report did not open" only: the
PlaceReport button is another lane's component, not on b1e5bc2. The 20
near/place checks of the plan: lowest 67 px. Tops as predicted (561, 466,
525, 552, 600, 238; fr 360x640 at 539 for 538 predicted).

Deviation from the plan, measured: the plan's visually hidden ", " span
between the two counts named the control "17 severe elsewhere , 9 ..." in
Chrome (it pads inline-flex parts) and "elsewhere,1 severe" in jsdom (it
trims each part). The control gets `aria-label` = the two visible labels
joined by `scope.counts.sep`, only when both parts show; Chrome's
accessibility tree now reads "17 severe elsewhere, 9 severe without a
location" and "ほかの地域で重大 17 件、位置不明の重大 9 件".

Shots (iPhone SE 1, landscape 568, Near me and place, Lunar and Soft):
search and switch at 44 px with the frame drawn inside, Tab into the search
shows the ring around it, the "?" part and the triangle in amber, the
circle of "nothing elsewhere" not.

Not reached, and why: World at 568x320 shows 34 px of the first event
(14 before), under the 48 px target though it passes the gate. The plan
keeps World's landscape grid, and it needs two 44 px control rows (the
search + Filters, the watch line, and the switch do not fit one 544 px
row): header 53 + banner 32 + map floor 100 + 101 = 286. 48 px needs one
of what the judge dropped or did not take: the header/banner/panel
squeezes (-16 px), the scoped grid in World (the World feed at 7/13 of the
width, beside a column holding only the switch), or the watch line out of
the panel. Without a major alert banner it is 66 px.

Residual risks:
- the scoped landscape feed is 7/13 of the width;
- focus reaches the right-hand scope bar before the feed;
- without :has() support, the open watch card stays about 254 px wide;
- short KPI labels also apply on 600 to 779 px portrait screens;
- laptop 1280x720, Near me: the one control wraps to two lines in the
  sidebar, scope bar 101 -> 109 px, first event 507 -> 515 (still 2 above
  the fold); place mode there went 547 -> 515;
- 841x673 (two columns, outside this fix) in place mode: 12 px of the
  first event before and after, unchanged;
- in landscape place mode the count wraps to three lines (59 px) in the
  right column: beside the feed, it no longer moves the fold.

### Review -- recheck of the fold fix (63923e4, 2026-10-27)

Each claim reproduced first (Vite :5342 from this worktree, API :8341, one
Chrome at a time), then fixed or explained.

- [x] FIXED, forced colours (medium + its low twin): at 320x568, forced
      colours on, `.tools-row .search` border 0 / shadow none and
      `.scope-switch` the same: no frame. The pressed segment was
      indistinguishable too (pressed bg black, unpressed transparent on
      black) at EVERY width, 1280x720 included: that half predates this
      branch. Now an outline (1px CanvasText, offset -1px) in forced colours
      at phone widths only (the desktop border is not doubled), and the
      pressed segment in Highlight / HighlightText with
      `forced-color-adjust: none`: without the opt-out Chrome painted its
      Canvas backplate behind the HighlightText label, a black box where
      "Near me" was (seen in the shot, then fixed). Normal rendering is
      unchanged (same computed shadows, same block heights).
- [x] FIXED, mouse on the phone layout: input 22.4 px in its 44 px frame,
      `elementFromPoint` 4 px inside the top and bottom hit `div.search`.
      `align-self: stretch`: input 44 px with a mouse AND with touch, all
      three points hit the input.
- [x] FIXED, id `kpi.tsunami.short` "Tsunami aktif" -> "Buletin tsunami":
      92.0 px in a 95 px card at 320 (one line), two lines at 280 where
      "M maks 1 jam" already took two: the counters' height is unchanged
      (63 / 47 px).
- [x] FIXED (comments), "one line per count": true only when the label fits;
      ScopeBar.tsx and styles.css now say a longer label wraps inside the
      control (344 px, French at 360), never out of it.
- [ ] NOT FIXED, landscape 568x320: the far-danger count is fully visible
      (16/16 px) but "9 severe without a location" shows 8 of 16 px (Near
      me) and the clear button 23 of 44 (place); the page scrolls, nothing
      is clipped. Structural: 320 - 238 = 82 px below the tools row cannot
      hold two stacked 44 px targets (88 px), and moving the bar up beside
      the tools (the base layout) drops the first event to 34 px. Needs a
      DOM change (the watch line out of `.filters`), not a CSS tweak.
- [ ] NOT FIXED here, the App.tsx conflict: still the one conflict against
      0b809f8 AND the current head aeea1e3 (styles.css, i18n.ts, todo.md
      merge cleanly). Resolution: keep the head's `.map-report` block, then
      this branch's `panel-scoped` section line. Built that way in scratch:
      tsc clean, vitest 567/567, and the unmodified tool (head version, with
      `data-focus-at` and 568x320 at 200 %) passes --place 11/11 (the place
      report opens, the place lands clear of its button) and --near 11/11
      on the 11 small and reference viewports.
- [x] EXPLAINED, place mode on this branch alone: every viewport fails only
      on "the place report did not open" (and, with the tool's newer
      version, "no data-focus-at"): both are the integration branch's
      features, absent from b1e5bc2. On the merged tree both pass (above).
- [ ] PRE-EXISTING, landscape map controls under the attribution: not
      changed by this branch; a horizontal zoom group would collide with
      the head's `.map-report` (it reserves only 56 px at the right edge).
      To fix on the integration head.
- [ ] PRE-EXISTING, found on the way: in forced colours no keyboard focus
      shows at all (the global `:focus-visible` ring is a box-shadow with
      `outline: none`; a focused button measured outline none, shadow
      none). Needs a global forced-colors focus rule, every focusable
      element, so not in this branch.

Measured back to back, before = 6dbd086, after = 63923e4, en, fold.py (the
tool's own measure() + verdict()): World, Near me and place 29/29 before
and after; every block above the feed identical before/after on all 87
rows (only feed length and live-data heights moved; the 50 px map change
on 841x673 was A/B-checked with HEAD's stylesheet vs this one: 304 = 304).
First event top / px visible, after (same as before): 280x653 513/140,
561/92, 561/92; 320x568 465/103, 466/102, 466/102; 360x640 525/115,
525/115, 573/67; 375x667 552/95, 552/115, 600/67; 568x320 286/34, 238/82,
238/82 (World / Near me / place). The unmodified tool, current version:
World 30/30, --near 30/30. Gates: tsc, vitest 482/482, build (the
forced-colors rules survive minification).
- [ ] later: an OpenFreeMap style without the unused relief raster, for the
      app's offline packs (104 MB of the old 157 MB world pack)
- [ ] remaining lanes (G, C2, P, Q, A, K) -> next PR + deploy, APK published

## Fold evidence (2026-10-27, read-only, under the adb lock)

The owner ran the funnel at 17:05 (device time). Notifications granted,
coarse location granted APPROXIMATE + while using. Then
LocationManagerService: the app's fused request (BALANCED, duration 30 s) was
added at 17:05:30.428 and REMOVED by the app at 17:05:33.115 with
`locations = 0`. The app cancelled its own request: that is the "location
does not work" the owner sees. No foreground watch running, no notification
posted since. Four channels exist (extreme 4, severe 3, digest 2, status 2).
-> lane A, priority 1 for 0.1.2.

## Every owner ask of 2026-10-27, and where it stands

| Ask | Where |
|---|---|
| deploy live | round 1 live (772ad82); round 2 in progress |
| APK on his phone | 0.1.1 installed; 0.1.2 next (lane A) |
| notifications fully working | drills (N): 67/73 server, web fixed (H); app drills (A); agent fixes (P) |
| "use my location" / geolocation, web and app | web fixed (H, 4 Chrome scenarios); app bug proven on the Fold (A) |
| live view on the person's location by default, world otherwise | web done (H); app (A) |
| OpenFreeMap pre-downloaded | measured: already cached 10 years; offline added (G web, A app) |
| site fully indexed | G |
| APK downloadable from the site | G (page + latest.json), H (entry) |
| responsive on every format | web 27/27 (H); app (A) |
| sources in a slider, filters in a button | done (H) |
| ScanGithub: more sources, climate, live change | C2 |
| optimise / perfect / complete everything | P (efficiency), Q (live data audit) |
| nothing fake, only real live data | rule sent to every lane; drills guarded (N) |
| onboarding with images, overview, preview (kie.ai) | K (art), A (funnel) |
| "quand je fais une recherche rien ne s'affiche" (koh samui) | H: the picked place left `filters.query` set, so the feed text-matched "koh samui" against titles and emptied; fix = picking a place clears the text filter and scopes the feed to that place, nearest events shown when nothing is near |
| "notre système devrait tout donner! météo, mers, vent, air, risque, tout l'historique" | place report workflow: sources measured live at 8 places with licences checked -> contract + critique -> backend `app/place/` + `/api/place` and `PlaceReport.tsx` in worktrees -> live truth check against each upstream, reviews, fixes |
| adversarial review before PR #5 goes live (ultracode) | review workflow: 5 lenses, 3 skeptics per serious finding |

- [ ] Fold: install 0.1.1 through the adb queue (owner go, 2026-10-27), report
- [ ] reply to agentcockpit with what is needed from the owner
- [ ] integrate lanes on `feat/sosforge-round2-2026-10`, gates, PR #5
- [ ] after the merge: deploy (ping agentcockpit, image tags, journal backup,
      pull + build, host vhost headers, publish the APK, verify live)

## Lane P -- measured efficiency of the core (plan, critical files)

Scope: `main.py`, `pipeline.py`, `store/**`, `dedupe.py` (measure only),
`core/**`, `backend/Dockerfile`, `backend/pyproject.toml`, `agent/**`. Every
item is measured first, on a live run of all 32 real sources (:8335) or on
real journals, and re-measured after. Tools: `tools/ws_load.py` (N websocket
clients, tick period / latency, server CPU and RSS from `ps`),
`tools/bench_core.py` (hot paths in-process, full ring), `tools/bench_geocode.py`.

Measured before (2026-10-27, M4 Pro, machine load ~13 from other lanes):

- 1 / 100 / 1000 sockets: server CPU 1.3 / 1.4 / 14.8 %, tick period
  1.0019 / 1.0015 / 1.0256 s (the heartbeat sleeps 1 s AFTER its work),
  tick latency p99 6 / 9 / 518 ms, RSS 0.15-0.45 MB per connected socket
  (the higher figure while 1000 sockets opened at 400/s).
- 1000 sockets opened at 400/s: snapshot p50 0.83 s, p95 4.68 s, while every
  tick to the sockets already open stalls (max gap 1.46 s).
- Full ring (5000): `stats()` 2.1 ms per call (each tick and each snapshot),
  legacy snapshot 5.8 ms, chunked 17 ms, `/api/events` 12.9 ms p50.
- Restart: `read_journal` drops every event whose `time` is over 24 h old,
  while the pipeline's own horizon is 3 days and exempts ongoing alerts. On
  the real 3 h journal of 2026-10-26 a restart restored **679 of 1347**
  events: 362 of 499 alerts and 44 of 104 severe-or-above lost until their
  source's next poll (Meteoalarm 227, GDACS 75, EONET 20...), and the quakes
  between 24 h and 3 days old lost for good.
- Journal: `raw` (the upstream payload, never read back from a restored
  event) is 19.4 % of the live journal's bytes. Plan 1.8, never done.
- Geocode: one address firing N searches makes every other visitor wait N
  seconds (10 -> 9.96 s, 30 -> 29.98 s). The queue is unbounded.

Changes, smallest first:

- [x] `main.py`: the quota refusal closed before `accept()`, which a real
      server sends as HTTP 403 (lane N's drill). Accept, close 1013 with a
      reason; tested with a real uvicorn and a real client (e7a3d9a).
- [x] `agent/`: the reconnect backoff never reset (`run_once` only leaves by
      an exception). Reset after a session that delivered (a022416).
- [x] `agent/`: lane N's drills, real agent, notifier recorded (f36ba98).
      A cancelled / lifted / ended / relocated alert it had rung got no
      follow-up; now one, once, without sound. An area alert was judged by
      its centre; now by its bbox, the clamp of `Zone.touches`. Drill rows:
      eew-cancelled tokyo M6.1, M6.6 -> + "Cancelled"; relocated-out tokyo
      M5.9 -> + "No longer near you"; relocated-out paris silent -> UK
      amber, then "No longer near you".
- [x] `store/ring.py` `read_journal`: no cutoff on `event.time`; the
      pipeline's horizon is the one rule (expired, too old and not ongoing).
      Read line by line instead of `read_text()` (no whole-file copy at
      startup). Test: an ongoing alert dated 30 days ago and a quake of 2
      days ago, both journaled today, survive a restart; a quake of 4 days
      does not. **After: 1348 of 1348 restored (was 679), alerts 500 (137),
      severe+ 104 (60); second journal 1196 (622).**
- [x] `store/ring.py` journal lines without `raw`. Test: the line carries no
      `raw`, the replayed event is equal on every public field.
- [x] `main.py` heartbeat on a monotonic deadline, so the period is 1 s
      whatever the fan-out costs; a stalled loop resumes from now instead of
      firing a burst of catch-up ticks. **After: mean period 1.0000004 s
      (was 1.0019) with one socket, 0.99994 s (was 1.025) with 1000.**
- [x] `main.py` + `store/ring.py`: the unscoped snapshot (web `chunks=1`,
      agent legacy) serialized once per store version and shared, instead
      of composed and serialized for every socket. The store gets a
      `version` counter bumped on every mutation (insert, revision,
      removal, promotion); `last_seen` refreshes do not bump it, so the
      cache also expires after 1 s. Scoped sockets keep their own snapshot.
      Gate: same bytes as the uncached path for the same store. Built in
      its own coroutine too: as locals of the endpoint it stayed referenced
      for the whole connection (339 -> 87 KB held per socket in-process).
      **After, 1000 web sockets opened at 100/s: 1000/1000 connected (was
      908, 92 handshake timeouts), snapshot p95 0.029 s (was 8.45 s), CPU
      7.8 % (23.4 %), RSS 108 MB (189). At 300/s: 1000/1000 (770), the
      watcher's tick period max 1.017 s (1.86 s).**
- [x] `main.py` legacy `/api/events` returns its JSONResponse: FastAPI's
      `jsonable_encoder` re-walked 300 JSON-native dicts, 6.9 ms of 14.
      Same bytes (tested). **After, live: p50/p95 6.5/10.2 ms (was
      15.1/35.9), limit=2000 17.9/34.5 ms (66.0/233).**
- [x] `geocode.py` + `main.py`: per-address token bucket (burst 3, 1 per
      second) on cache misses, 429 + `Retry-After` beyond. The web debounces
      at 450 ms and treats a failure as "no places", so a person typing is
      never refused. **After: a burst of 10 or 30 from one
      address costs another visitor 2.95 s (was 9.96 / 29.98 s); the burst
      gets 3 answers and 429 for the rest.**
- [ ] `Dockerfile`: NOT changed. Measured: `pip install .` adds 22 MB to
      python:3.12-slim (~125 MB); removable parts are watchfiles 1.0 MB and
      pyyaml 0.66 MB (uvicorn[standard], dev reload / YAML logging only)
      and a second 1 MB copy of `app` in site-packages. About 2 % of the
      image, and Docker does not run on this Mac, so an unbuilt Dockerfile
      is not worth that. For whoever can build: install the dependencies
      from pyproject (tomllib) BEFORE `COPY app`, and drop `pip install .`
      (uvicorn runs /srv/app), so a code change stops reinstalling 22 MB.
- [x] `dedupe.py`: the number said so. cProfile of the startup replay on the
      real journals: `Deduper.assign` is 0.83 s of 1.23 s, of which 0.37 s
      is 1.38 million `datetime.timestamp()` calls -- every located quake,
      re-polls included, scans the 800-entry window converting each
      entry's time twice. Live, a 400-726 event poll (GEOFON, PHIVOLCS)
      blocks the loop for roughly 65-115 ms, which matches the 170 ms tick
      stalls measured over 15 min. Change: each entry's time cached as
      integer microseconds in a parallel deque (exact, no float rounding),
      same scan, same order, same tests. Gate: the cluster of EVERY event
      identical between the old and the new deduper on the real journals.
      **After: 6678 assigns on 6707 real entries, 0 clusters different,
      same window; 136.6 -> 21.5 us per assign (x6.3).**
- [x] `pipeline.py`: measured, no change. After the deduper fix the replay
      is 0.60 s for 5714 real entries (was 1.23 s, cProfile), dominated by
      journal validation; `emit` itself is 0.28 s.

### Lane P, second batch: lane Q's live-data findings in the core (plan)

Q's proofs: `scratchpad/laneq/` (prove_dedupe_churn.py, saved reads run2,
run3) and `tools/audit_live.py`. Critical files: dedupe.py, pipeline.py,
store/ring.py. Measured on real data before and after, like every dedup
change (rule 5).

1. [x] **Re-listing churn** (dedupe.py). A re-polled row scans the window
   newest-first, meets ANOTHER agency's newer copy of the same quake before
   its own entry, matches it and appends itself again. Q's proof, my tree:
   after 399 cycles of two agencies re-listing one quake, 400 copies each
   fill the 800-entry window and an unrelated quake drops out; its late
   EMSC twin then forms its own cluster (shown twice). Fix: an id already
   in the window answers from its own entry, O(1), without appending. The
   store already keeps the first cluster of a stored id, so clusters can
   only change where the churn evicted the real match.
   **After, Q's proof: the window never overflows in 1000 cycles and the
   late twin joins usgs:us7000ttfe. Real journals (10-26 + 10-27, 1228
   quakes, re-listed every 50 entries): visible twins 4 -> 0, multi-source
   clusters 92 -> 96, window 486 -> 800 distinct ids of 800.**
2. [ ] **Two quakes in one cluster** (dedupe.py). NOT SHIPPED, measured. A second USGS quake 90 s
   after the first joins its cluster through EMSC's solution of the first.
   Rule: a cluster never takes two events from the same source (an agency
   does not publish one quake twice). Measure first, on the real journals:
   same-source clusters (with their time and magnitude gaps, to tell two
   quakes from an agency duplicate) and cross-source merges lost.
   **Measured, the rule is wrong as stated.** Built and replayed: same-source
   clusters 28 -> 0 and 14 -> 0 on Q's two production reads, but visible
   twins 1 -> 21 and 2 -> 15 (after item 1). PHIVOLCS publishes ONE quake
   under several bulletin ids (`2026_1026_1509_B2F` and `B3F`, same M3.5,
   2 km), INGV shows the same, and refusing them a shared cluster then splits
   identical EMSC/INGV solutions (0 s, 0 km) through the chain. Reverted
   before commit. A per-source rule (USGS / EMSC / GEOFON ids are one per
   quake, PHIVOLCS bulletins are not) needs each source's id semantics
   checked against its payload first: lane C2 knows them.
3. [ ] **Cyclones served 2-3 times** (dedupe only clusters quakes). Plan
   only here: grouping storms by name + basin + distance, with the
   agency face chosen by authority, needs item 4's re-election, or the
   first poller after a restart becomes the face. Measure the duplicates.
   **Measured (Q's run3): 4 of 6 named storms served by two sources --
   Arnab gdacs extreme + eonet severe, Champi gdacs extreme + eonet
   moderate, Olana nhc minor + eonet moderate, Vance nhc + eonet.**
4. [ ] **The first estimate stays the face.** Re-electing the cluster's
   representative (reviewed > automatic > early warning) changes which id
   is `primary` under every client's feet: the web, the app and the agent
   hide non-primaries. A protocol-visible change (lanes N, H, A); plan and
   numbers, not shipped by this lane alone. **Measured (run3): 17 of 214
   multi-member clusters show an early warning or a preliminary solution
   while a reviewed one exists (e.g. jma_eew:20261027092519 M5.0 over USGS
   and EMSC M4.8, geofon:gfz2026vacc M5.1 over USGS and EMSC M4.7).**
   Mechanism when it is decided: the store re-points the cluster to the
   better member (rank: reviewed > automatic > early warning, then source
   authority), broadcasts the new face as `update primary: true` and the old
   one as `purge reason=superseded`, which every client already handles.
5. [ ] **Journal-replay residue.** The replay already goes through the
   current pipeline (expiry, horizon, min magnitude, removals). What it
   cannot re-apply is a NORMALIZER rule changed since the line was written
   (depth cap, preliminary flag): the line holds the normalized event, and
   `raw` is not a parser input. Not built: the proof (36 of 37 defects on
   restored events) is on production journals this lane cannot read. Two
   options for the owner, with their cost: (a) journal lines carry a hash
   of the source module that normalized them and the replay drops lines
   from an older normalizer (correct at once, loses the history of
   sources whose feed no longer lists the event); (b) the replay
   re-derives what is derivable from the normalized fields (quake
   severity from magnitude + depth through the current `severity_for_quake`,
   EEW `preliminary`) and keeps the rest.
6. [ ] **Major events kept 14 days** (owner call by default). Needs the
   horizon to exempt them, the replay to read 14 days of journal for them,
   `journal_keep_days` >= 14, and the ring not to evict them. Measure how
   many events that keeps before building it. **Measured on Q's reference
   read: 3 quakes in 7 days meet M6.5+ or PAGER orange/red (Nagqu M7.0
   orange 10-22, Vanuatu M6.9 10-24, Bonin M6.5 10-25), so 3-6 over 14
   days.** Smallest build: a separate `major.jsonl` journal (a few lines a
   week) replayed whatever its age up to 14 days, a horizon exemption for
   those events only, and the ring re-appending a major event it evicts.
   Not built in this lane: it changes what the feed calls current, and
   the UI must show them as past (lane H).

**Q's audit, same minute (2026-10-27 10:47:29Z), base code vs this lane,
both started from one copy of the real journal, 32 live sources:** restored
592 vs 954 events; dedupe summary clean on both (0 split, 0 extra
primaries, 0 over-merged; multi-source groups 46 vs 48 -- the churn needs
hours of polling to show, its proof is Q's script above). Two more defects
on the new side, both on events the base had dropped at restart and both
normalizer rules (item 5, lane C2): gdacs:EQ1573942 under-graded and
phivolcs:2026_1026_1025_B1 superseded but never retracted. Also new only:
ingv:47788232 stamped IT at the Vanuatu position (C2). Read with care: the
new side's sources show `ingested=0`, "newest 88 m" because restored events
keep their real `received_at` and re-polls are no-ops; the base re-ingested
them as new at restart (lesson 4).
## Lane C2 (sources + climate) -- plan

- [x] Meteoalarm lifts (critical file `sources/alerts_world.py`): an Update /
      AllClear carries a NEW identifier and `references` the old one (France
      143/161, Italy 120/120; referenced id still listed: 0 of 1009 today).
      Fix in `MeteoalarmSource.select`: every warning's `references` withdraws
      the referenced event, BEFORE the level filter -- AllClear as `lifted`, a
      replacing Update as `stale` (its successor is published under its own
      id). No stable-key remapping: the store key of a replaced warning is its
      own identifier, which survives restarts; a chain map would not.
      Measure: published warnings replaced/lifted between two real captures.
- [ ] New sources measured live first: UK EA floods, DWD WFS warnings,
      ECCC alerts, INMET Brazil (research report 2026-10-27)
- [ ] `app/climate.py` + `GET /api/climate` + `climate` feature; real dataset
      dates only, unavailable with the real error when a fetch fails
- [ ] `frontend/src/components/ClimatePanel.tsx` (+ css, test, i18n strings)
      Done: one cycle on the 2026-10-27 feeds withdraws 333 referenced
      warnings as lifted (Croatia 172, France 143, Germany 18) and 902 as
      stale (most never stored: no-ops). Of the 35 orange+ warnings published
      at the 2026-10-26 19:10 capture, 3 (UK) were replaced by an Update by
      the next morning and would have stayed until their own `expires` -- a
      lower bound, since a chain of updates references only its predecessor.
- [ ] Lane Q audit findings in `sources/` (critical files), each re-read on the
      original record first, measured before/after with `tools/audit_live.py`:
      PHIVOLCS newer bulletin withdraws the older one of the same quake; USGS
      `ids` aliases withdrawn; INGV re-identified event withdraws the old id;
      zone/CAP/UK centroids through `geometry.center` (antimeridian) and the
      two persisted area caches versioned so bad centres are re-read; INGV
      stamps no country it cannot read; footer freshness = first-seen time of
      a NEW event + the newest event's own time (not "last poll returned
      something"); EEW/CENC preliminary; HANS NMI -> MP.

## Lane C2 -- WMO targeted tier 2 (critical file `sources/alerts_world.py`)

- [x] Global tier 2 rejected by measurement (rank 1: 59, rank 2: 223, mostly
      relays of NWS / Meteoalarm / EA and "Forestfire"/"Low water" noise).
      Targeted rule instead: keep `s=3` (Severe) ONLY when the ISSUER is not
      one we ingest directly (no NWS relay, no Meteoalarm member) AND the
      kind is one we have little or nothing of (heat, landslide, drought,
      avalanche, flood), and never when the product severity comes out minor
      or info. Issuer = the CAP source directory of the item (`co-ideam-es`).
      Measure before shipping, with the CAP documents fetched: per issuer and
      kind, placed share, country, duplicates against the direct sources.
      Measured on the 10:47 aggregate (1314 items), every CAP fetched: top
      tier 54 published today; IDEAM re-issues collapsed -> 48; targeted tier
      2 -> 53 (+5: Colombia landslide 3, Syria flood 1, Chad heat 1, all
      placed with a box). BOM excluded (5 more, 0 placed, licence). Live at
      11:27: prod 63 WMO vs branch 58. Not shipped: numbers sent first.

## Lane P: the lighter tick, opt-in (plan, critical files main.py + hub.py)

Lane A measured on the emulator: the app's background watch costs ~4.7 MB
an hour off Wi-Fi. The tick is sent every second with the health of every
source in it, and OkHttp's websocket offers no permessage-deflate, so it
travels uncompressed.

Contract (additive; no parameter = every message byte for byte as today):

- `/ws?...&tick=lite` (any other value: `bad_tick`, error + 1008).
- A lite client's tick, every second, unchanged in rhythm (the 15 s
  watchdog): `{type: tick, server_time, stats, clients}`, `stats` without
  `by_source` (the same counters travel per source as `ingested`).
- `{type: sources, server_time, sources: [...]}`, the full list in the
  tick's own shape, to lite clients only: whenever a source's STATE changes
  (connected, degraded, last_error, failing feeds), and as a refresh every
  300 s so `last_ok` / `last_event_at` / counters are never older than
  that. The snapshot already carries the full list on connect.
- A lite client must read a tick without `sources` as "unchanged", not as
  "no sources" (the 0.1.2 decoder would empty the list: it must not opt in).
- `/api/version` features gains `tick_lite`.

Implementation: `Client.lite`; `Hub.broadcast(message, lite=None)` sends
`lite` (serialized once) to lite clients instead of `message`, and a
`message` of None reaches nobody else. The heartbeat builds both ticks from
one `stats()`. Measured before/after: bytes and messages per hour on a real
zoned socket, all real sources, with a client that offers no
permessage-deflate (OkHttp's behaviour), and the negotiation checked.

**Lighter tick, measured (da80ea2).** 15 min on :8335, all 32 real sources,
the app's background URL (two zones, unplaced=JP,FR, min_severity=moderate,
chunks=1), two sockets side by side from a client that offers NO
permessage-deflate: the server answered with no Sec-WebSocket-Extensions,
so every frame went raw, as OkHttp gets it.

| socket | ticks | sources msgs | bytes / hour | with TLS+TCP (est.) |
|---|---|---|---|---|
| full tick | 900 x 11.8 KB | -- | 42.6 MB | 42.8 MB |
| tick=lite | 900 x 270 B | 9 x ~11 KB (3 refreshes, 6 changes) | 1.37 MB | 1.64 MB |

x31 less. The snapshot (12.9 KB, once per connection) is the same for both.
The full tick is larger than lane A's 4.7 MB/h figure suggests (11.8 KB raw
today): the source list grows with every `last_error` it carries.

**Privacy, final review of PR #5 (49c4ada):** the httpx logger now goes
through the same filter (Nominatim URLs redacted), the geocode warning logs
no URL, a refused socket logs its code only, and redact_query blanks bare
parts and safe names holding a value of the wrong shape.

## Lane C2 -- WMO country from the issuer (critical file `sources/alerts_world.py`)

- [x] The aggregate's OID ids carry no country (id-prefix rule: 0 of 1319
      items). Flag from the CAP source directory (`co-ideam-es` -> CO) only
      for land hazards (heat, landslide, flood, drought, avalanche, wildfire,
      storm over land), only when the prefix is a national ISO 3166-1 code
      (`uk` -> GB), never for a marine issuer or product, never when the CAP
      area names another country. Measure on the real aggregate: flags gained,
      and every one judged by eye.

## Lane C2 -- Meteoalarm colour floor (critical file `sources/alerts_world.py`)

- [x] Owner/coordinator rule: an official colour is never contradicted on
      screen. Meteoalarm ONLY: after the CAP demotions, orange never below
      MODERATE, red never below SEVERE; yellow and lifts unchanged; NWS / WMO
      Severe-Possible demotion unchanged. Test: the Velebit orange (certainty
      Possible, published MINOR on 2026-10-27). Measure what moves.
      Measured on today's captures (ten countries, 09:53 / 11:40 UTC): 1 of
      the 15 published warnings moves -- the Velebit orange, MINOR -> MODERATE.

## Lane C2 -- PR #5 final review, sources (critical files `sources/regional.py`, `sources/base.py`, `sources/alerts_world.py`, `sources/tsunami.py`, `sources/usdm.py`)

- [x] INGV re-identification: withdraw an old id only when the CURRENT page no
      longer lists it (the 302 case). Two ids listed at once within 1 s and
      10 km are two catalogue solutions, both kept. Test on real pages
      holding both ids (Sefro 47459342/47459372, Eolie 47569802/47569772);
      reproduce the double withdrawal first.
      Reproduced on the two real pages: cycle 1 withdrew one id of each pair,
      every later cycle all four. After: 0 withdrawn over 3 cycles; the page
      without 47569772 withdraws exactly that id.
- [x] Freshness baseline per feed, not per first `ok()`: Meteoalarm's
      per-country `ok()` no longer primes the source (the cycle's end does),
      and a feed answering for the first time after failing since startup
      lists its baseline, not new data (`feed_ok` before that feed's emits in
      Meteoalarm and tsunami). Replay the real country payloads in `run()`
      order before/after.
      Ten real feeds (13:11 UTC) through `run()`: before, `last_event_at` =
      startup time from cycle 1 (and re-stamped when Greece, 503 in cycle 1,
      came back); after, null for 3 cycles in both cases, and stamped when a
      warning appears after the baseline. Live :8333: meteoalarm up, 25
      events, `last_event_at` null after its first full cycle.
- [x] USDM: persist the published week's region ids in the source memory, so
      a restart between a weekly release and the next poll still withdraws
      the previous map's regions. Test with the real map.
      Real maps valid 2026-10-13 and 2026-10-20 (D4): 9 -> 7 regions, 7 ids
      gone. Before: a restart between them withdrew 0; after: the 7, as
      `stale`. Live :8333: `memory-usdm.json` holds the 30 ids of the
      2026-10-22 release.

## Lane C2 -- recheck of 0cc11f6 (critical files `sources/base.py`, `sources/alerts_world.py`, `sources/tsunami.py`, `sources/regional.py`, `sources/phivolcs.py`, `sources/igp.py`, `sources/space.py`)

- [x] Freshness baseline PER FEED. One flag for the whole source hid the
      genuinely new events of the source's other feeds in the cycle a feed
      came back. `feed_ok(feed, ids)` declares what each event-bearing feed
      lists this cycle; a new id is baseline only when every feed listing it
      is one back for the first time after failing since startup. Event
      feeds declare (Meteoalarm countries, tsunami centres, BMKG feeds,
      PHIVOLCS pages, IGP years, SWPC alerts); catalogue / alias feeds carry
      no events of their own and declare nothing. Test: the returning
      feed's listing absorbed, the other feeds' new events stamped, in the
      same cycle, through `run()` on real payloads.
      Reproduced through `TsunamiSource.run()` on the real PAAQ and PHEB
      Atom feeds: PAAQ back after a 503, PHEB's bulletin new in the same
      cycle -> `last_event_at` null before (hidden), stamped after; PAAQ back
      alone -> null over 3 cycles. Live :8333: tsunami, bmkg, phivolcs, igp,
      wmo up, `last_event_at` null after startup; meteoalarm degraded by
      real body-read timeouts from Meteoalarm (es, de, gr, pl, nl, 14:09 to
      14:22 UTC), null too.
- [x] Marine "wave": a substring, so every heatwave was marine and lost the
      issuer's country. Rule: the word "wave(s)" not qualified by "heat" or
      "cold" (whole word alone still reads "Heat Wave" as marine; the
      length floor keeps 4-letter "wave" a substring). Measure what moves
      on the real aggregates.
      Four real aggregates (2026-10-26 17:39, 10-27 11:47, 13:35, 13:47;
      978-1373 items, 128 event names): in each, exactly 2 flags move, the
      BOM "Severe heatwave warning" for Queensland and Northern Territory,
      None -> AU. "Wave height warning" (UA) and "Wind Wave Advisory" (KMA)
      stay marine; cold waves stop being marine but are not a land kind, so
      no flag moves. Both BOM items are s=3 and BOM is out of tier 2: not
      published today.
- [x] i18n `climate.baseline.day_1991_2020`: "untuk hari ini" (id) says
      TODAY, and French "pour ce jour" reads as today in formal French; the
      baseline is the reading's own calendar day (a stale Antarctic reading
      is not today's).
      id "untuk tanggal ini", fr "pour cette date"; en "for this day", es
      "para este día", ja "この日の" kept (they say "this day", not today).

---

# Round 3 -- 2026-12-20 (owner: audit, corrige, complete, perfectionne TOUT)

Owner's ask, verbatim and in order: *"analyse, audite, corrige, complete,
perfectionne tout le projet, les outils, la connectique"*; *"reprends le design
de Sentinel House et applique-le ici"*; *"vois avec les autres agents"*; *"vois
avec farm et autres pour completer, affiner, corriger les stats et la
monetisation"*; *"utilise scangithub"*; *"tout le systeme de notification et
alerte doit fonctionner avec precision"*; *"tout l'apk et autres aussi"*;
*"upgrade-le completement, il nous manque beaucoup d'infos, points de data et
autres"*; *"on doit etre beaucoup plus pousse"*; *"une fois que tout est ready,
mets tout en live, teste et corrige tout en live"*.

## What the audit found (6 parallel agents, 2026-12-20)

The product is in better shape than its backlog suggests: the freshness promise
**holds, measured on the wire** (51 ticks in 50 s, inter-tick 0.87-1.11 s,
server-clock skew 0.01 s), 32 of 33 sources up, `/readyz` naming the one that
is down. `tick=lite` is live and real: **267 B per tick against 13 451 B, a 50x
reduction**, measured on a real socket.

The problems are elsewhere, and there are four classes of them.

1. **Alerting is four products, not one.** 27 measured divergences between the
   server, the desktop agent, the web and Android. Spec written:
   `tasks/spec-alert-rules-round3.md`. The three worst: a **M7.8 at 500 km is
   silent on the phone** (flat 300 km reach, no magnitude term); an **already
   EXTREME quake gaining its tsunami flag updates Android silently**; a
   **positionless severe warning never alarms a browser at all** (and most of
   Meteoalarm and the WMO aggregate carry no geometry).
2. **The feed can lie about its own freshness** -- the one thing the product
   forbids. Four sources stamp an unparseable timestamp `now()`, which makes a
   stale bulletin `breaking: true`. One dropped packet poisons the NWS-zone and
   CAP-area position caches **permanently and on disk**. Four sub-fetches fail
   while reporting green.
3. **25 source modules parse data no client can ever see.** `Event.public()`
   strips `raw`, and there is no whitelisted passthrough: GDACS **population
   exposure**, NWS impact tags (`maxWindGust`, `tornadoDetection`), the whole
   **aftershock probability table**, ash **plume height**, NHC **central
   pressure**, intensity from five sources that publish it. This is the literal
   answer to "il nous manque beaucoup de points de data": it is parsed, correct,
   and thrown away at the API boundary.
4. **Production is frozen at 2026-10-28** and six branches hold unlanded work.
   `.env.example` is 20 sources behind, so **20 of 33 live sources have no
   operator lever**: a misbehaving source cannot be turned off without a
   rebuild. WMO rewrote **8 590 journal records for 74 events in one day** (a
   `last_seen` touch journaled as a revision; clients unaffected, disk is not).
   PHIVOLCS has been down 37 h on an upstream certificate-chain fault.

## Decided with the other sessions (not assumed)

- **Stats**: GStatsForge *reads*, products do not push (its own words). Contract
  agreed with that session, with its five corrections: `page_loads_24h` /
  `page_loads_30d` (no `visitors_*`: a key always null teaches nothing),
  `events_ingested_since_start`, windowed counters `null` until the window is
  covered, APK downloads = complete 200s only (not 206, not HEAD), `sources_down`
  as stable lowercase codes. Route: `GET /api/v1/internal/stats`, Bearer,
  no-store. Token `SOS_STATS_TOKEN`, set by the owner on the helper VPS.
- **Identity**: SoClose ID is the **owner's admin login**, mesh-only, passkey
  only. It is *not* a public account system and does not fit SOSForge's
  visitors. Confirmed by agentfarm and agentclose independently.
- **Monetisation**: no fleet credit system to plug into. CreditForge meters
  internal AI calls; it is not a till. **This is the owner's decision and
  nothing will be built before it** -- see the question below.
- **APK**: separate train. Keep `tools/publish_apk.py` and our own
  `downloads/latest.json`. **Never** `publish.sh --android-only` -- it rewrites
  Sentinel's manifests.

## The one question for the owner (monetisation)

Several of the 33 sources forbid commercial reuse (IOC sea level, WHO, WAQI,
Blitzortung measured so far; Open-Meteo's free endpoint is non-commercial while
its data is CC BY). So "sell the API / the history / a white label" is only
worth discussing for the sources that permit it. **Lane T is auditing the
licence of all 33 and will report a number: how many are sellable.** The
question then is one line, and it is the owner's alone. Until then: no paywall,
no credits, no account. Alerts stay free.

## Lanes (strict file ownership -- no lane writes another's files)

| lane | owns | job |
|---|---|---|
| **B1** | `backend/app/sources/`, `backend/app/models/` | correctness bugs; `details` passthrough; map the dropped fields |
| **B2** | `backend/app/{pipeline,main,scope,store,hub,climate}.py`, new `alert_rules.py` | spec rules server-side; `/api/alert-rules`; stats route |
| **W** | `frontend/src/` except `styles.css` | spec rules 2,4,6,8,9,12; `bbox`; i18n body |
| **D** | this session | SentinelHouse design: `frontend/src/styles.css` + component visuals |
| **A** | `agent/` | spec rules 3,5,6; `chunks=1`; pinned snapshot; backoff; no ipapi.co |
| **T** | `tools/`, `Makefile`, `.env.example`, `deploy/`, `.gitignore`, docs | tooling, operator levers, CSP, licence audit of 33 sources |
| **N** | `android/` (worktree `lane-a-app-0.1.3`) | wave 2: P0 list, then spec rules 1,2,3,7 |

## Verification bar (unchanged, and it is the product's own)

A source is not done until it has run **against the real API** and `make smoke`
shows it up with events seen. A classification or filtering change is not done
without a **before/after measured on real data**. Green tests on hand-picked
cases say nothing about recall.

## Git topology -- found 2026-12-20, and it changes the plan

`feat/sosforge-round2-2026-10` @ b1e5bc2 (the branch this round started on) is
**already fully merged into `origin/main` and is 53 commits behind it**. It is
round 2's history, landed as PR #5. Working on it as if it were the tip was the
first mistake of this round; the three lanes whose files main had changed were
told, mid-flight, to read `git diff HEAD origin/main` before editing.

What those 53 commits hold: the **place report** (`GET /api/place`, a
per-location briefing with 22 blocks -- weather, forecast, wind, sea
waves/level/temperature/buoy, air, pollen, drought, fire hotspots and danger,
water and country risk, and six kinds of history), the Android 0.1.2 app, and
the fold fix. All of it is live.

**`followups-2026-10-28` @ 4c099a2 CONTAINS the other four open branches** --
verified with `git merge-base --is-ancestor`, and `git rev-list --count
followups..ci-hang-fix` is 0. So:

| branch | relation | content |
|---|---|---|
| `followups-2026-10-28` | **the superset**, main + 21 | usgs total deadline on the startup backfill; drill `--with-sources` gating |
| `ci-hang-fix` | inside followups | bounded re-cancel of what one cancel did not stop at shutdown |
| `fix-ui-leftovers` | inside followups | focus ring in forced colours; map credit off the zoom column |
| `fix-ibtracs-ingest-memory` | inside followups | IBTrACS index in a short-lived process at 1/4 the memory; **a measured memory ceiling on the api in compose** |
| `fix-inform-spacing` | inside followups | INFORM request spacing, release warmed in the background |
| `lane-a-app-0.1.3` | **separate line** | the Android app, 2 commits over main |
| `fix/sosforge-audit-2026-09` | abandoned | its two commits are already in main under other hashes |

No blocker is written anywhere for `followups-2026-10-28`: it carries its own
tests (`test_lifespan_shutdown.py` +70, `test_usgs_backfill.py` +93, a verbatim
`usgs_all_day_2026-10-28.geojson` fixture) and its todo records the measurements.
It was simply never merged when round 2 closed. **Landing that one branch lands
five**, including the forced-colours accessibility work this round was about to
write from scratch.

### Integration order (do not vary it)

1. Lanes finish on b1e5bc2; commit each lane separately on
   `feat/sosforge-round3-2026-12`, so a bad lane can be reverted alone.
2. Merge `followups-2026-10-28` into it (brings `origin/main` + the five
   branches in one move; b1e5bc2 is an ancestor of both sides, so the merge
   carries only the lanes' own changes against it -- the minimal-conflict case).
3. Expect conflicts only where both sides touched the same lines:
   `frontend/src/types.ts`, `backend/app/main.py`, `tools/responsive.py`.
4. Full suite green (981 backend + 58 agent + 41 frontend files) BEFORE anything
   leaves this machine.
5. Android (`lane-a-app-0.1.3`) merges separately, after, as 0.1.4 / code 9.

## A time-bomb test, found while validating the merge base (2026-12-20)

`backend/tests/test_laneq_sources.py::test_phivolcs_and_ingv_remember_across_a_restart`
**fails on `origin/main` and on `followups-2026-10-28` alike** -- the test file and
`sources/regional.py` are byte-identical between the two, so this is not a branch
regression. Full suite on `followups`: **1300 passed, 1 failed, 63.7 s**.

It is **not** a production bug, and the first reading said it was. Verified by
running the parse directly: `IngvSource.parse_payload` on the real fixture feature
returns the event and `supersede` does populate `_emitted` with
`ingv:47630362`. The failure is in `persist()`:

```python
horizon = datetime.now(UTC) - timedelta(days=7)
... if origin > horizon
```

The fixture's quake is dated **2026-10-25**. The test was written on 2026-10-28,
when it was 3 days old and inside the horizon. It is now 56 days old, so `persist()`
writes an empty memory, `restore()` finds nothing, and the assertion fails. The test
rots with the calendar and **will now fail forever**, on every branch, for everyone.

- [ ] Fix during integration: freeze the clock (or date the fixture relative to
      `now`), so the test measures the persistence rule and not the date of the
      capture. Keep the verbatim payload -- the fixture is a real INGV response and
      that is the only accepted fixture form here; it is the *assertion* that must
      stop depending on today's date.
- [ ] Then sweep for the same shape elsewhere: any test whose fixture carries an
      absolute timestamp and whose code applies a horizon (`stale_after_hours`,
      `max_event_age_days = 3`, the USDM week, the JMA tsunami 12 h ceiling) is the
      same bomb with a different fuse.

**Lesson for `tasks/lessons.md`:** a verbatim fixture is right, and an assertion
that depends on the fixture's own age is a test that dies silently of old age. The
product's rule "a unit test on an invented payload proves nothing here" does not
require the *clock* to be real too.

## Lane D -- the SentinelHouse design: measured, already applied, not touched

The owner asked to "reprendre le design de Sentinel House et l'appliquer ici".
Measured first, because re-skinning a measured UI is expensive and risky:

**It is already applied, and it has not drifted.** `frontend/src/styles.css`
opens with a documented token bridge to
`SentinelHouse/08-sentinel-home/sentinel_home/ui/charte.css` @ 59f93fe5
(`--e-fond` -> `--ground`, `--surface-carte` -> `--surface-card`,
`data-theme="doux"` -> `"soft"`, and 20 more). Diffing the charte's `:root` at
that commit against today's, **24 charte commits later**:

- every colour and typography value is **identical**;
- 5 tokens are new and 4 of them are SentinelHouse-specific (`--rail-l`,
  `--rail-compact`, `--plancher-libelle-orbe`, `--fondu-bord`, `--fondu-avant`);
- the only one that could apply here is `--d-entree: 160ms`, the card-entry fade.

**The three charte LAWS hold**, checked against the sheet, not assumed:

| law | verdict |
|---|---|
| no literal colour outside the token blocks | respected (5 hits: 4 are `#000` in a `mask-image`, where it is an alpha channel, 1 is a comment) |
| mint is never a button fill, a focus ring or a chosen tab | respected -- its only two uses are the 8 px live dot and its pulse, the charte's sanctioned "it is on"; the primary button and the focus ring are bone white `--t1` |
| state is never a colour alone | respected -- `.live.off .dot` changes SHAPE (circle to triangle by `clip-path`), not only hue |

**What is genuinely missing: the charte's enforced spacing scale** (`--s1..--s10`,
4 to 72 px, the one the charte added after counting 45 distinct px values).
SOSForge uses 14 distinct spacing values, **79 uses off that scale** (6 px x46,
10 px x33, plus 14/18/11/28).

**Decision: not migrated, deliberately.** This UI's responsive behaviour is
*measured* (`tools/responsive.py`, 18 formats, down to 280 px and the largest
text scale) and its own sheet says "nothing overflows its card". Shifting every
6 px to 8 px and every 10 px to 12 px changes density everywhere and would put
that measured behaviour back in question, for a consistency that no user can
see. Churn with a regression risk and no gain is not an improvement. Recorded
here so the next round does not rediscover it and reach the opposite conclusion
without the measurement.

**What lane D does instead:** style the NEW surfaces the other lanes are adding
(the `details` block, the CAP triplet, PAGER, intensity, plume height, the
aftershock table), to the suite-wide rule -- content never overflows its card,
long secondary detail behind "Voir plus", flex rows wrapping with a real basis
and `min-width: 0`, long tokens `overflow-wrap: anywhere`, checked at 280 px and
the largest text scale, measured, not by eye.

## The CSP is sent TWICE, and a browser enforces the INTERSECTION

Measured on the live site, 2026-12-20: `curl -sI https://sosforge.soclose.co/`
returns **two** `Content-Security-Policy` headers -- one from the product's own
nginx (`deploy/nginx.conf:96`, version-controlled, ships with the image) and one
from the helper VPS host vhost (hand-written, not in this repo).

When several CSP headers are present the browser enforces **every one of them**,
so the effective policy is their intersection, and a directive ABSENT from one
policy falls back to THAT policy's `default-src`, not to the other policy's value.

Computed directive by directive:

| directive | effective | lost to the intersection |
|---|---|---|
| `connect-src` | `'self' wss: https://tiles.openfreemap.org` | `ws:`, `basemaps.cartocdn.com`, `*.basemaps.cartocdn.com` |
| `default-src` | `'self'` | -- |
| `img-src` | `'self' blob: data: https:` | -- |
| `script-src` | `'self'` | -- |
| `style-src` | `'self' 'unsafe-inline'` | -- |
| `worker-src` | `'self' blob:` | -- |

**Production is NOT broken by this today.** The only two losses are harmless:
`ws:` is unreachable over https anyway, and CARTO is the basemap this product
abandoned in 2026-09 when its free tiles started answering "API KEY REQUIRED"
(the host vhost simply still names it).

**But it is a trap, and it is the exact shape of the bug that already cost this
product a month of black map.** The two headers must be kept in step BY HAND,
and only one of them is in this repository. Any new host added to
`deploy/nginx.conf` -- a tile host, an API, a CDN -- deploys green, passes every
local test, and is then **silently blocked in production** by a host file no
lane can see. The failure appears only in the browser console, as a tile or a
fetch that never arrives.

**Fix (host change, owner's hands -- NOT run from here):** the host vhost should
stop sending CSP entirely and let the containerised one, which travels with the
code, be the single source of truth.

```bash
ssh helper-vps
grep -rn "Content-Security-Policy" /etc/nginx/sites-enabled/ | grep -i sosforge   # find it
# comment out that single add_header line, then:
nginx -t && systemctl reload nginx
curl -sI https://sosforge.soclose.co/ | grep -ci content-security-policy          # must print 1
```

Until that is done, treat `deploy/nginx.conf`'s CSP as **advisory**: a host added
there is not live until it is added to the vhost too.

## Lane D part 2 -- the new surfaces, styled and MEASURED (2026-12-20)

Lane W added six semantic class names and no CSS. Styled them against the suite
rule, then measured, because this product's own tool exists for the month it
shipped a phone layout with a 0 px feed and a green test suite.

Added to `frontend/src/styles.css` before `.live-links` (so the event-detail
rules sit next to the guidance rules they are a sibling of, and well before the
media queries at the end -- a media block placed above the rules it overrides
does nothing here, lesson already paid for):
`.live-details`, `.detail-group h5`, `.detail-rows`, `.detail-row` (+ `dt`/`dd`),
`.detail-aftershocks ul`/`li`, `.watch-countrywide`.

Two decisions worth keeping:

- **`.detail-rows` resets the `<dd>` margin.** An unstyled `<dd>` inherits
  `margin-inline-start: 40px` from the UA sheet, which at 280 px leaves about
  eight characters for the value. Same defect `.live-facts` already guards.
- **Each `.detail-row` wraps on its own rather than sharing one grid column.**
  A shared column is set by the group's longest label ("Estimated economic
  loss", "Maximum sustained wind") and starves every short row's value at
  280 px. Per-row wrapping costs a little alignment and buys each value its
  full width.

**Measured in real Chrome** (device metrics over the DevTools protocol, never
`--window-size`, which lays out at 500 px and crops), on a fixture page loading
the real built stylesheet: 3 widths (280/320/360) x 4 root font sizes
(16/20/24/32 px, i.e. up to a 200 % text scale) = 12 combinations, checking
every box for `scrollWidth > clientWidth` and for crossing the card's right edge.

**First run: 2 of 12 failed, and not in any rule I wrote.** Every `.detail-*`
box was clean everywhere. The offender was `button.chip`, reused as lane W
intended: `.chip` is `flex: 0 0 auto` on purpose, because the chip ROWS scroll
sideways and a shrinking chip ruins them. Alone in a wrapping row, at a 200 %
text scale, "Alertes nationales" measured 306 px and pushed **48 px past a
280 px card**.

Fixed with a `.watch-countrywide .chip` override only -- scoped, so the
scrolling rows keep the behaviour they were deliberately given. **Re-measured:
12 of 12 clean.**

The harness is at
`/private/tmp/claude-501/s/589621891013/scratchpad/measure_details.py`
(ephemeral). It is worth promoting into `tools/` as a fixture-driven companion
to `responsive.py`, which can only measure markup the live feed actually
produces -- and `details` is dormant until lane B1 ships it, so `responsive.py`
could not have caught this.

## State of the round at 02:15Z

| lane | state |
|---|---|
| W (web alert logic) | **done**, tsc/vitest/build green, rule 4 measured and shipped OFF |
| A (desktop agent) | **done**, 243 passed / 2 skipped, ruff clean, `ipapi.co` deleted |
| B2 (core rules + stats) | **running**, already regenerating the table against amendment 1 |
| B1 (sources + models) | running |
| T (tools + licence audit) | running |
| N (Android 0.1.4) | running |
| 2 licence sub-audits | running |

`alertRules.contract.test.ts > byte for byte` **fails right now, and that is the
test working**: B2 regenerated `backend/app/data/alert-rules.json` at 02:11:41
with the band, 17 min after the vendored copy was taken. Re-vendoring is an
integration step, after B2 reports -- doing it now only goes stale again.

## The deploy path, established before anything is built (2026-12-20)

- Live: helper VPS `/root/SAAS/SuiteForge/SOSForge`, on **`main`, tracking
  `origin/main`**, working tree clean, two containers (`api` up 3 weeks healthy,
  `web` up 7 weeks). So the round must land on `main` and be **pushed to
  GitHub**; the VPS pulls, it is not rsynced.
- Live head is `affd006`, **4 commits behind `origin/main`** -- but all four are
  Android 0.1.2 (`DevHosts.kt`, tests, `version.properties`, `android/tools`).
  **Not one backend or frontend file.** The deployed site is not stale.
- `followups-2026-10-28` is **21 ahead of `origin/main` and 0 behind**, so it
  merges without a rebase. It carries real production fixes that have been
  waiting: a total deadline on the USGS startup backfill, a bounded shutdown
  re-cancel, a measured compose memory ceiling (swap included), IBTrACS indexed
  in a short-lived process at a quarter of the memory, INFORM request spacing,
  a forced-colours focus ring, and the map credit moved off the zoom column.
- **No migration and no new env var** in round 3: `alert_rules.py` is a new
  module, the stats route is additive, the rest is frontend and agent. So the
  deploy is `git pull && docker compose up -d --build`, nothing else.

Order: commit each lane separately on `feat/sosforge-round3-2026-12` -> merge
`followups-2026-10-28` -> full suite green -> merge to `main` -> push -> PING
AVANT to every live session -> VPS pull + rebuild -> live test.

## Lane T -- what must still happen in files T does not own

1. **PHIVOLCS certificate (lane B1, `backend/app/sources/phivolcs.py`).** Root
   cause found and the fix PROVEN, not theorised: the file bundles
   `GlobalSign RSA OV SSL CA 2018` and its own comment predicted this day --
   "if PHIVOLCS moves to another CA the handshake fails closed". PHIVOLCS moved.
   The leaf is now issued by `GlobalSign GCC R46 OV TLS CA 2025`, whose anchor
   `GlobalSign Root R46` is **already in certifi**. With the correct
   intermediate: TLS OK with verification fully on, 200, 1.95 MB, 1094 bulletin
   links. Keep both certificates through the rotation. `verify=False` is
   refused: it would accept any certificate for a feed we present as
   authoritative about where the ground is shaking. Leaf expires 2027-06-06.
   Written up in `deploy/PHIVOLCS-CERT-CHAIN.md`.
2. **USDM credit string (lane B1, `usdm.py` docstring).** USDM is the only
   source whose terms say the credit "must be properly attributed", and ours is
   wrong: missing "via https://droughtmonitor.unl.edu", outdated agency names.
   A defective CC BY credit is a licence breach, not a typo.
3. **GEOFON credit is stale fleet-wide**: now "GFZ Helmholtz Centre for
   Geosciences". Check the footer and `/api/sources`.
4. **`igp.py` polls a `Disallow:`-ed path** (`/api/` in IGP's robots.txt), and
   `geonet_volcano.py` polls `/news/` likewise. Not licence terms, but the
   operator asking automated clients off those paths.
5. **`backend/pyproject.toml`**: add `playwright` to a dev/e2e extra so
   `make location-e2e` is runnable.
6. **Re-vendor `agent/sosforge_agent/alert_rules.json`** once B2 settles, and
   update `agent/tests/test_contract.py` to B2's new vocabulary.

### The vendored-copy divergence lane T exposed by accident

T ran `make alert-rules` (a write target it should not have run) and overwrote
lane A's vendored copy. It declared it immediately. What it revealed is worth
more than the mistake cost: the agent's vendored copy had been **hand-edited**
to keep `reach.hazard_reach_km`, `tsunami_flag_reach_km` and
`place_radius_is_a_floor` -- keys lane B2 deliberately removed when rule 1 was
redesigned. So `agent/tests/test_contract.py` had been asserting a vocabulary
**the server no longer publishes**, and passing. That is exactly the silent
four-way divergence this round exists to kill, and it was invisible until a
generated file replaced a hand-edited one. `make check-alert-rules` (new, and
in CI) catches it from now on.

## Monetisation: the number the owner asked for

**20 of the 33 live sources are sellable; 13 are not.** Sellable = commercial
redistribution of the data as we poll it, with at most an attribution
condition. Every licence read from the rights-holder's own page on 2026-12-20
and quoted verbatim; unreadable pages are marked unreadable, not guessed.
Full audit: `tasks/spec-licences-sources.md`.

Not sellable (13): `volcano` (Smithsonian GVP -- terms 403 from every route,
and GVP is the only coordinate source for the US alert levels, so this is the
highest-risk row), `bmkg`, `afad`, `ash`, `wmo`, `jma_eew`, `cenc`, `ssn`,
`nrcan`, `noa`, `phivolcs`, `igp`, `ncs`.

- **Four are one email away**: AFAD, NRCan, NOA, PHIVOLCS have no adverse
  copyright finding, only absent or contradictory statements. NRCan's own
  open.canada.ca record already says OGL.
- **Six cannot be fixed by asking**: BMKG (state-revenue regime), CEIC
  (statutory unified release), IGP (CC BY-NC-ND), SSN UNAM (non-lucrative),
  WMO ("no right to resell, redistribute, compile"), Wolfx.
- **PHIVOLCS says it outright**: "Redistribution or charging for access to
  DOST-PHIVOLCS data is prohibited."
- **Three terms constrain the product's SHAPE, not its footer**: EMSC licenses
  records CC BY 4.0 but reserves the database against bulk copying, so selling
  HISTORY is narrower than selling the API; Meteoalarm and the Met Office
  impose a 5/10-minute freshness rule **as a licence term**; GDACS, JMA and
  Meteoalarm all require modification to be disclosed, and we re-derive
  severity, dedupe and withdraw.
- **Contradicts a round-1 decision and needs the owner**: `CLAUDE.md` keeps BOM
  in the WMO top tier because WMO relays it for redistribution. That holds for
  a free display. It does **not** hold for a paid product -- BOM bars
  commercial supply to third parties whatever channel it arrived through.
- Two priors went the other way: the Met Office **NSWWS warnings are expressly
  commercial-friendly** (the restrictive terms are DataPoint/DataHub, a
  different product), and **Open-Meteo**, the most open-sounding name, is the
  one we may not call at all on its free tier -- `place/om.py` already reads
  the S3 bucket instead, which is correct and must not be "simplified" back.
## Place report (2026-10-27) -- plan (critical files main.py, core/config.py, core/privacy.py, pyproject.toml)

The owner, after searching "koh samui" and seeing nothing: "notre systeme
devrait tout donner! meteo, mers, vent, air, risque etc, tout l'historique".
`GET /api/place?lat=&lon=` builds a report of 22 blocks for one searched or
clicked point (never the device position: "your location never leaves your
device" stays true). Contract v1 (corrected) is the spec; this is the order
of work and what each critical file gets.

- [x] Base: this lane starts from `feat/sosforge-round2-2026-10` (privacy.py,
      climate.py, `geocode.AddressBudget` and lesson 30 live there, not on main).
- [x] `pyproject.toml`: `numpy==2.5.4`, `omfiles==1.2.0` (exact pins). Gate
      before the first commit: `pip install .` in `python:3.12-slim`
      linux/amd64, `app/data/*.json` present in the installed package, one
      real `.om` read from the Open-Meteo bucket. Fails -> `air`, `pollen`,
      `sea.waves`, `sea.level` are removed from this work, never placeholders.
- [x] `core/config.py`: `enable_place`, `place_budget_seconds` (8),
      `place_max_upstream` (16), `place_rate_burst` (4), `place_rate_per_second`
      (0.0667), `place_cache_entries` (4096), `place_history_cache_mb` (64).
- [x] `core/privacy.py`: an httpx filter that rewrites every URL argument
      (`str` or `httpx.URL`) for a `place.fetch.HOSTS` host to `scheme://host`
      (NWS carries the point in the PATH: `/points/61.2180,-149.9000`).
      `lat`, `lon`, `radius_km` stay outside `SAFE`, so access logs blank them.
- [x] `main.py`: one route `GET /api/place` (strict query read from
      `request.query_params`: 400 `bad_point` / `bad_radius` / `bad_lang` /
      `unknown_param`, duplicates refused, -0.00 normalised; 404
      `place_disabled`; 429 `rate_limited` + Retry-After from its own
      `AddressBudget(4, 1/15)`, spent only when the report starts a new
      upstream fetch; ETag = sha1 of the body minus `server_time` and every
      `fetched_at`, 304 on If-None-Match, `Cache-Control: no-cache`), and
      `"place"` in FEATURES when enabled. The alerts block reads the store
      through a provider main.py passes in; the package never imports main.
- [x] `backend/app/place/`: block envelope + messages (5 languages), fetch
      layer (UA, HOSTS, global 16 / per-host caps, token buckets, queue bound
      -> `busy`, timeouts, retry-once, single flight, LRU + byte-bounded caches,
      60 s failure memory, URL-free reasons, a 4-thread executor), geo
      (country rule of `countries.ts` ported, NEAR_BORDER_KM 25, coast distance
      with a bbox prefilter, sea gate), `.om` range adapter (thread -> loop,
      If-Match, meta re-check), PNG decoder, METAR parser, and the 22 blocks.
- [x] Tests offline only, on verbatim fixtures copied with a MANIFEST per family.
- [x] Live: API on :8338 (PID recorded, stopped by PID), the 8 places, each
      block's status and as_of recorded below; no coordinate or place-host URL
      path in any log line (grep recorded).

### Place report -- review (2026-10-27)

**The `.om` gate.** `pip install .` in `python:3.12-slim` linux/amd64 passed,
the installed package holds `app/data/{countries,iso3,coastline_50m,guidance}.json`,
and a real read from the bucket succeeded (cams_global pm2_5 at the Ko Samui
cell: 7.3 ug/m3, run 2026-10-27 00Z) -- under Rosetta (a throwaway colima VM,
deleted after). Under colima's default QEMU emulation the same read died with
**SIGILL**: the omfiles 1.2.0 linux wheel uses AVX2 (5905 ymm instructions,
no AVX-512, scanned with objdump), and an illegal instruction kills the whole
process, not the block (lesson 3). So `om.decoder_ready()` reads
`/proc/cpuinfo` first: without `avx2` the four `.om` blocks are
`unavailable` with that reason and the decoder never runs. To check on the
production VPS before deploying: `grep -c avx2 /proc/cpuinfo`.

**Captures recorded live for this work** (verbatim, sidecar + MANIFEST): MET
Oslo (Nordic gusts and precipitation probability), the EPA AQS breakpoint CSV,
the EEA EAQI page (2024 bands), the INFORM workflow group listing, every
Aqueduct `(cat, label)` pair (25), the GWIS world probe for today, today+7 and
an unrendered date (2026-11-20: a real 82-byte answer with no colour), the
IBTrACS v04 column documentation (wind averaging per agency), and the NCEI
OpenAPI description (from the research lane's raw capture, URL not recorded).

**Still out of `data` until their captures exist** (contract rule): MFWAM
period / direction / partitions; SMOC currents; cams_global CO, AOD and
clear-sky UV (the US AQI says "CO not included"); cams_europe alder, mugwort,
olive; CoastWatch `analysis_error` / `sea_ice_fraction`; NDBC owner names
(`owner` stays null). Not tested for lack of a real two-chunk cassette: the
2294/2295 chunk straddle; the meta run-change branch (the re-read after a cold
read and its absence after a warm one are tested).

**Measured and changed on the way:**
- a cold cams_global cell (7 variables x 5 ranges) read one variable at a time
  missed the 8 s budget at all 8 places; all variables in parallel -> it fits
  on most first views (Lima, Kathmandu, mid-Pacific complete on the first view);
- two warm reports 2 s apart had different ETags: the live block's `as_of` is
  `server_time`, and an event's `last_seen` moves on every poll. The ETag now
  drops a live block's `as_of` and hashes alerts as id|revision|updated_at
  (the `/api/events` doctrine); measured after: same ETag, 304;
- GDO at the mid-Pacific CELL CENTRE answers dates with null soil values where
  the exact point answered an empty series: both now read as "no soil series";
- MET Norway: TLS setup is 1.3 to 2 s from this machine; under the startup
  load some first reads hit the 5 s connect timeout. The reason now says
  "no connection to api.met.no within 5 s"; the next report (failure memory
  60 s) succeeded everywhere;
- GWIS publishes no FWI pixel at Ko Samui (the island is outside ECMWF's land
  mask: the tile is transparent there) nor at the Paris pixel: `masked`.
  **WRONG, corrected by the fixer pass below**: the pixel read was 16.7 km
  away, in the sea; GWIS renders "low" on the island itself.

**Live smoke, :8338, real sources, `SOS_DATA_DIR` in the scratchpad.** Cold =
first report after a restart (IBTrACS index read from disk), warm = the same
places a few minutes later. `U` unavailable, `NA` not applicable, else the
block's own `as_of` (UTC, MM-DD HH:MM). Warm run:

| block | Ko Samui | Tokyo | Paris | Lima | Reykjavik | Anchorage | Kathmandu | mid-Pacific |
|---|---|---|---|---|---|---|---|---|
| `weather_now` | 10-27 14:00 | 10-27 14:30 | 10-27 14:30 | 10-27 14:00 | 10-27 14:00 | 10-27 14:38 | 10-27 14:30 | U no_station |
| `forecast_hourly` | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 |
| `forecast_daily` | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 |
| `wind` | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 13:17 | 10-27 12:17 (NWS) | 10-27 13:17 | 10-27 13:17 |
| `sea.waves` | 10-27 00:00 | 10-27 00:00 | NA inland 150 km | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | NA inland 648 km | 10-27 00:00 |
| `sea.level` | 10-27 00:00 | 10-27 00:00 | NA inland | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | NA inland | 10-27 00:00 |
| `sea.temperature` | 10-25 12:00 | 10-25 12:00 | NA inland | 10-25 12:00 | 10-25 12:00 | 10-25 12:00 | NA inland | 10-25 12:00 |
| `sea.buoy` | U no_station | U no_station | NA inland | U no_station | U no_station | 10-27 14:22 (APMA2) | NA inland | U no_station |
| `air` | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 |
| `pollen` | U no_coverage | U no_coverage | 10-27 00:00 | U no_coverage | 10-27 00:00 | U no_coverage | U no_coverage | U no_coverage |
| `drought` | 10-01 00:00 | 10-01 00:00 | 10-01 00:00 | 10-01 00:00 | 10-01 00:00 | 10-01 00:00 | 10-01 00:00 | NA at_sea |
| `fire.hotspots` | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 | 10-27 11:36 |
| `fire.danger` | U masked | 10-27 00:00 | U masked | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | 10-27 00:00 | NA at_sea |
| `risk.water` | 08-10 14:44 (2023) | 2023 | 2023 | 2023 | U masked | 2023 | 2023 | NA at_sea |
| `risk.country` | 09-02 00:00 | 09-02 00:00 | 09-02 00:00 | 09-02 00:00 | 09-02 00:00 | 09-02 00:00 | 09-02 00:00 | NA no_country |
| `history.earthquakes` | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 | 10-27 12:01 |
| `history.significant_earthquakes` | 10-22 14:33 | same | same | same | same | same | same | same |
| `history.tsunamis` | 10-09 17:56 | same | same | same | same | same | same | same |
| `history.eruptions` | 05-07 00:00 | same | same | same | same | same | same | same |
| `history.volcanoes` | 03-31 00:00 | same | same | same | same | same | same | same |
| `history.cyclones` | 10-25 00:00 | same | same | same | same | same | same | same |
| `alerts_now` | live | live | live | live | live | live | live | live |
| complete | true | true | true | true | true | true | true | true |
| ok / unavailable / n.a. | 19/3/0 | 20/2/0 | 17/1/4 | 20/2/0 | 20/2/0 | 21/1/0 | 17/1/4 | 15/3/4 |

Cold run (first view): complete at Lima, Kathmandu, mid-Pacific; elsewhere
3 to 10 blocks `budget` (NCEI tsunamis on its one slot every time, as the
contract expected), Ko Samui `fire.hotspots` `warming` (5.4 MB FIRMS files on
the first read). Every `unavailable` and `not_applicable` above is a measured
state of the upstream, not ours: no METAR within 50 km of the mid-Pacific
point, no NDBC station within 100 km reporting in 3 h, CAMS Europe ends at
30.05 N, the GWIS land mask, no Aqueduct sub-basin polygon at the Reykjavik
point (1:50m coast), no country at sea.

`place` objects (live): Reykjavik IS / IS / at_sea false / coast 0.0 km;
Stockholm SE / 0.7 km; NYC US / 2.5 km; Lisbon PT / 2.1 km; Ko Tao null / []
/ at_sea **true** / 36.7 km (the 1:50m limit, owner decision).

Live HTTP: `/api/version` lists `place`; a warm Ko Samui report answered 200
with `Cache-Control: no-cache` and an ETag, then 304 on If-None-Match, and a
second 200 two seconds later carried a new `server_time` with the same ETag;
five new places in a row from one address: the fifth got 429
`rate_limited`, Retry-After 7.

Log audit (4490 lines over the four runs): 59 `/api/place` access lines, all
`lat=-&lon=-`; 2999 httpx lines to place hosts, all `scheme://host` only (this
also shortens the live USGS feed's own httpx lines to the host: same host);
no coordinate of a queried place, no "Task exception was never retrieved", no
traceback. Gates: ruff check + format on app and tests, mypy app, pytest
1135 passed (935 before). Server PIDs 54855, 76573, 84083, 92937 started and
stopped by PID, each checked to be the :8338 listener with this worktree's cwd.

## Place report -- fixer pass on the live-truth and backend-review findings (plan, critical file main.py)

Twenty findings, each reproduced before it is touched (or shown not real with
evidence); every new fixture is a verbatim capture with its sidecar and a
MANIFEST entry. `main.py` gets two lines of the place route only (the IPv6
/64 key of the place budget, a `Server-Time` header on the 200 AND the 304);
nothing else in it moves.

- [x] `fire.danger`: the pixel read is the requester's own point (a tile
      centred on it, 0.01 deg per pixel), not a 2 deg tile's pixel up to 17 km away.
- [x] `sea.level`: datum is the GLOBAL mean sea level (Open-Meteo's own docs);
      the window mean is exposed so the local offset is visible.
- [x] `sea.buoy`: owner names from NDBC `station_owners.txt`, credited in the block.
- [x] stale-while-revalidate: a copy served while its refresh runs makes the
      report `complete: false` (retry in 5 s), so does a `warming` block; a
      background refresh never spends a client's token.
- [x] `risk.water`: `bws_raw` requested and returned.
- [x] US AQI: the full AQS table (501-999 rows, the 1-h SO2 cap, 1-h ozone),
      never a pollutant dropped above the table.
- [x] executor: `.om` reads that wait on the network get a pool of their own;
      `place_of` never queues behind them.
- [x] memory: MET / NWS grid caches hold the reduced payload and a byte bound
      on a measured size; history sizes measured, the MB setting is the total.
- [x] IBTrACS: first-ingest failures back off (minutes to hours), a parse
      failure keeps the download; one disk load shared by concurrent reports.
- [x] `om.series` stale fallback re-sliced to the asked window; `alerts_now`
      as_of = newest source success; `round_point` wraps 180 and clamps 90.
- [x] tests on invented or mismatched payloads replaced by real captures;
      GVP licence and citation checked against GVP's own terms.
- [x] gates, live smoke :8338 at the eight places (PID recorded, stopped by PID).

### Fixer pass -- review (2026-10-27)

Every finding was reproduced before it was touched; none turned out not real.
New fixtures are verbatim captures (sidecar with URL, fetch time, status,
headers, User-Agent; MANIFEST `additions` entries), most of them of the very
URL the code now sends.

| # | finding | reproduced | fix | test (verbatim fixtures) |
|---|---|---|---|---|
| 1 | `fire.danger` read 2-17 km from the point | live, 8 places x 3 days: Samui `masked` where the point is `low` (old pixel 9.403,99.903 = sea); Lima 10-28 `moderate` where the point is `high` | 9x9 tile centred ON the rounded point, 0.01 deg/px (`tile_box`); matched a 101 px reference at all 8 places x 3 days | Samui/Lima/Paris point tiles + the two old cell tiles |
| 2 | `sea.level` "relative to mean sea level" | Open-Meteo docs: datum is the GLOBAL mean sea level; 49 h means +1.02 (Samui) to -0.40 (Reykjavik) | `datum: global_msl`, `window_mean_m` (derived); docstrings fixed | marine docs page; Lima cassette |
| 3 | buoy owner never named | APMA2 `MA` = Marine Exchange of Alaska in `station_owners.txt` | owners file read (24 h, swr), `owner`, `owner_country`, and the owner in the block's own attribution | owners file; every owner code of the table resolves |
| 4 | swr served a 31-min copy as complete | live: VTSM 1400Z shown while AWC had 1500Z | a copy served while its refresh runs -> `complete: false`, retry 5 s | AWC cache file; live: 16:24:43 `complete false`, 16:24:49 fresh `fetched_at`, `complete true` |
| 5 | `warming` left `complete: true` | first IBTrACS ingest | a finished `warming` block -> `complete: false` | held IBTrACS download |
| 6 | `bws_raw` never selected | Carto: Samui 0.491, Lima 1.678 | selected and returned | two new Carto captures (old Samui capture removed) |
| 7 | US AQI dropped a pollutant above the table | offline: PM2.5 400 + PM10 700 -> "good" | every AQS row but NONE (501-999 rows, 1-h SO2 cap 200 `at_least`, 1-h ozone, the larger ozone index); above the last row = its ceiling, `at_least` | AQS CSV; 12 real CAMS cells (8 places + Bodele, Taklamakan, Delhi, Lahore) read live: identical before/after, none above the old table today |
| 8 | `place_of` and `.om` readers on the 4 decode threads | 2.96 s on a 0.5 s budget | `place_of` on the loop (0.7-0.8 ms, tables preloaded at startup); `.om` readers in `om.READERS` (8) | both scenarios fail on the old wiring (2.96 s, 2.98 s), pass now |
| 9 | MET / NWS caches unbounded in bytes | 259 KB / 330 KB parsed per entry | slim payloads (MET 197 KB, NWS grid 31 KB), `fetch.deep_size`, 64 MB / 16 MB bounds | blocks identical from full and slim at 4 MET captures + NWS |
| 10 | first ingest retried the 333 MB every 60 s | code path | backoff 10 min doubling to 6 h; a complete download is KEPT and revalidated (304 = no download) | column documentation PDF as the unparsable body |
| 11 | concurrent disk load started a download | code path | one shared disk-load task | slow load, two reports; live: two reports at startup, no NCEI request in the log |
| 12 | history sizes 2.3-3x low, MB per cache | deep sizes measured | deep size per entry; the MB is the total (a third each) | Kathmandu USGS, Lima runups |
| 13 | stale om series kept its old window | code path | `om.within` cuts to the asked window; `need_hour` fails with the refresh's reason | Paris cassette, refresh failing +20 h and +50 h |
| 14 | `alerts_now` always "as of now" | code path | as_of = newest `last_ok`; no overwrite in `compose.body` | sources failing 2 h -> stale |
| 15 | background refresh spent the client's token | code path | swr refresh and the IBTrACS daily check claim nothing | empty budget, no 429 |
| 16 | invented / mismatched test payloads | the four tests named | Paris soil, Reykjavik trio (window to 09-15: rdria ends null after 1), USGS `limit=1` probe and the exact cell query | captured today |
| 17 | GVP licence, NDBC attribution | GVP terms (web.archive.org 2026-07-09): VOTW "falls under (2)", never eligible for copyright; the live site answers 403 + JS challenge | licence "No known copyright restrictions: a work of US Government employees"; citation names the day the service was read (the version is only on the challenged page); NDBC: see 3. Aqueduct: WRI data page "Creative Commons" + open data commitment "CC BY 4.0" captured | terms, database page, the 403, the two WRI pages |
| 18 | lon 180 / lat 90 cell centres | `longitude=180.05` | `cell_key` folds lon 180 -> -180, lat below 90; the echo keeps 180.0 (the panel matches its answer on it) | Taveuni |
| 19 | 304 without a current clock | Android (feat/sosforge-android) has no OkHttp Cache and no `/api/place` call yet, but revalidates `/api/events` by hand | `Server-Time` on the 200 and the 304 | TestClient + real uvicorn/curl (lesson 31): 304 at 16:21:56 carried `server-time: 2026-10-27T16:21:56Z` |
| 20 | IPv6 address = one bucket each | code path | the place budget keyed by `geocode.address_key` (/64; IPv4-mapped -> IPv4) | three clients, two in one /64 |

**Live smoke, :8338, PID 65062 (cwd this worktree, started 17:17:53 local),
stopped by PID.** Cold = first reports after the restart (index from disk);
warm = 16:21Z. Warm run, `U` unavailable, `NA` not applicable:

| | Ko Samui | Tokyo | Paris | Lima | Reykjavik | Anchorage | Kathmandu | mid-Pacific |
|---|---|---|---|---|---|---|---|---|
| complete | true | true | true | true | true | true | true | true |
| ok / U / NA | 20/2/0 | 20/2/0 | 17/1/4 | 20/2/0 | 20/2/0 (2nd read) | 21/1/0 | 17/1/4 | 15/3/4 |
| `fire.danger` days | low low low | low low low | U masked | moderate high high | low low low | low low low | low moderate low | NA at_sea |
| = 101 px point reference | yes | yes | masked at the point | yes | yes | yes | yes | -- |
| `sea.level` window mean | +1.02 | +0.29 | NA | +0.38 | -0.40 | +0.18 | NA | +0.71 |
| `water_stress.raw` | 0.491 | 0.300 | 0.133 | 1.678 | U masked | 0.059 | 0.281 | NA |

Anchorage buoy: APMA2, owner "Marine Exchange of Alaska" (US), attribution
"Observations of station APMA2, owned by Marine Exchange of Alaska, relayed
by NOAA's National Data Buoy Center". `alerts_now` as_of = the newest source
poll (1-4 s before `server_time`), not stale. Cold: `complete: false` at all
8 (budget on the bucket and NCEI, FIRMS `warming`), as before. Reykjavik's
first warm read had `history.tsunamis` `timeout` ("no connection to
www.ngdc.noaa.gov within 5 s"), the next one 10-09 17:56: NCEI's state.

Log audit (1062 lines): 21 `/api/place` access lines, all `lat=-&lon=-`; no
httpx line to a place host with a path or a query; no coordinate of the
eight places; no traceback, no "never retrieved". Gates: ruff check + format
(app, tests), mypy app, pytest 1174 passed (1135 before).

**Left for others.** The panel (worktree wf_b765ef57-e77-9, `i18n.ts`
`place.sea.msl`) still prints "relative to mean sea level, not chart datum"
whatever `datum` says: it should read the datum ("relative to the global
mean sea level, not the local mean nor chart datum") and can show the level
about `window_mean_m`; it can show `at_least` ("200 or more") and the owner.
`om._last_good` (4096 series, about 20 KB each) is bounded by count only, as
the history caches were. The geocoder and websocket quotas still key IPv6 by
the full address. GVP's version number cannot be read by this server; if the
owner wants it named, it has to come from a page a browser fetches.

## Place report -- integration on round 2 (2026-10-27, integrator)

Branch `feat/sosforge-place-report`, on the round-2 head b1e5bc2 (stacked on
PR #5). Both workflow branches merged (backend 1e4f054, frontend f450f54);
conflicts in core/privacy.py imports, tasks/todo.md and frontend/src/i18n.ts
(both sides kept, 587 keys per language, none duplicated).

- [x] Country table drift: round 2 moved the page's table to 1:10m with holes
      and the overseas departments; the place backend held the 1:50m copy.
      Ported (holes, offshore rule `nearest_within_100km`), iso3.json rebuilt
      from 1:10m plus the six overseas alpha-3. Measured: Maseru LS, Reunion RE
      (INFORM now says it has no REU score instead of scoring mainland France),
      Ko Tao TH at sea, the mid-Pacific test point 41 km from Jarvis (UM). The
      shared points are asserted by pytest AND vitest.
- [x] M1 (final live check): METAR reads merged across refreshes; "no station"
      names the window held after a restart. Tests on two real reads 15 min
      apart (51 stations dropped by the second, all still served).
- [x] M2: drought asked at the rounded point. Live: Anchorage soil anomaly
      -2.15 (was 0.25 from the cell centre).
- [x] Mounted: one button over the map for a searched or clicked place only,
      opening the report in the climate panel's dialog. Never in Near me
      (behavioural test with a real fix through useNearMe; the `center`
      mutant fails it). No /api/place before the button is pressed.
- [x] tools/responsive.py gains --place and --near. The button's first spots
      (a row under the scope bar, a pill in it) cost the fold on 3-4 landscape
      viewports; over the map it costs none.
- [x] Measured for the VPS: AVX2 present (EPYC Milan); IBTrACS index build
      peak RSS 337 MB for 6.4 s (720 997 rows, 22.7 MB index), on a host with
      617 MB available. Watch `free -m` during the first ingest at deploy.
- [ ] Round-2 regression found by --near: Near me at a granted position (what
      real visitors get) shows NO event above the fold on 280x653, 320x568,
      360x640, 375x667 and 568x320, where production shows 1 to 4. Place mode
      fails the same five. Fix in progress (workflow, on the round-2 branch so
      PR #5 carries it).
- [ ] Adversarial review of this branch's own commits, then PR.
- [x] Review (geo): the coastline is now 1:10m, the country table's scale
      (branch place-fix-geo). Islands 1:10m draws were land "inland" 71 to
      957 km from the ocean (Lampedusa 137.1, Rodrigues 592.1, Wake 903.3);
      now 0.0 to 22.6 km, sea_gate true for all 15 of the review's points,
      Paris 149 / Kathmandu 642 still inland. Live: Lampedusa's waves, level
      and SST served (cells 5.2 / 5.2 / 3.6 km), Paris "149 km away".
      1.91 MB table, 383 163 segments; preload 150 ms (80), the coastline
      keeps 12.3 MB and peaks at 20.6 (tracemalloc; 1.9 / 4.2 at 1:50m);
      coast_km p50 0.69 ms, p95 1.68 (a latitude band, exact). Clipperton
      CP and Bouvet BV have their own codes (no France or Norway warnings,
      INFORM no_coverage); the country build was proven byte-reproducible
      first (natural-earth-vector ca96624, shapely 2.1.2). Known limit: Hans
      Island's Danish half is a MINOR island the coastline omits (16.8 km,
      gate still true).
- [ ] Known limit: the Chrome-overlap test of the responsive tool failed
      once under load (passes alone and in two full runs).

## Place report -- weather_now fixes from the review (2026-10-27, branch place-fix-weather)

Two confirmed findings in `backend/app/place/weather.py`. Plan, written before
touching `app/main.py` (critical file):

- [x] A correction wins: `merge_metar` kept the held original over the
      issuer's same-time COR (strict `>`). The report from the NEWER file
      wins a same-time tie (an older CDN copy read later does not bring the
      original back). Test on the real pair: ETAR at 17:40Z serves the COR
      (10 km, VFR), SAZG has only SCT025.
- [x] An honest `since`: it was the oldest row of the first file, but the
      file is not a window by observation time (KOYE's 17:10Z report was
      listed at 17:24Z and gone at 17:39Z while 16:30Z rows stayed). The
      cover now starts at the first read's own time (the file's
      Last-Modified, never later than the read), and stays unbroken only
      while consecutive reads are closer than a report can stay listed
      (`METAR_MAX_GAP` 5.5 min, from one-minute captures); a wider gap starts
      over from the fresh file alone. Under an hour of cover no window is
      named ("No station within 50 km is in the latest reports.", new
      variant `no_station:km` in five languages; a variant is now the one
      naming the most parameters, whatever the table order); from an hour,
      "since HH:MM UTC" rounded UP to the minute; from 3 h, "in the last 3
      hours".
- [x] A background read of the cache file, so the cover does not depend on
      visitors: `place.start(enabled)` spawns (fetch.spawn) one loop that
      reads the file through the same cache entry (single flight shared
      with reports, no client token) each time its copy expires, 60 s after
      a failure. `main.py` lifespan extends its task list with it, cancelled
      at shutdown like the others; nothing starts when `enable_place` is
      off. Measured, the 5 minutes first planned were too slow: every 3 min
      (TTL 180 s, 480 GETs of about 260 KB a day).

**Measured** (58 one-minute reads of the file, 18:21-19:20Z, SOSForge UA):
79 reports were seen arrive and then leave with no newer one of their
station. The shortest stayed 6.9 to 10 min: KOYE's 18:30Z (listed
18:31-18:38Z) and its 18:50Z and 19:10Z, KW63's 18:35Z and 18:55Z (both
report every 20 min). Simulated cadences over the series: read every 10 min
(the gap first proposed in the review) misses KOYE twice in the hour; every
3 min (files 2.8 to 4.1 min apart) misses none of those. What no cadence
under one minute catches: two late copies listed one or two files and
superseded within 6 min (SVMI's 18:00Z, listed only at 18:54Z, 54 min
late; MSSS's 18:50Z at 18:57-18:58Z), and a report missing from ONE file and
back in the next (KHTH's 18:35Z at 18:40Z, PAAD's 19:15Z at 19:18Z): the
next read or report catches up. Every gap seen between files was 0.8 to
2.1 min; one capture failed (RemoteDisconnected at 18:30:55Z).

Live: the real refresher outside the app read at 18:41, 18:46, 18:51Z
(5 min TTL, before the change to 3) and kept the cover from 18:40:10 with
5123, 5129, 5133 stations; at KOYE it said "No station within 50 km is in
the latest reports." for 10 minutes, then served KOYE 18:50Z. The API
itself (port 8359, scratch data dir, ash source off so its 180 s SIGMET poll
could not be mistaken for it) read aviationweather.gov at boot and then
every 3:03 and 3:06 with no request at all, and stopped cleanly.

Fixtures: two of those reads 3 min apart (18:37:06Z and 18:40:10Z by
Last-Modified) are now `awc_metars_cache_global_chain_a/_b` with sidecars
and manifest entries: KOYE's 18:30Z in the first, gone from the second, no
other station within 50 km (KPBM 61 km).

Left: a report listed for less than a read period (the late copies, the
one-file gaps above) can still be missed for one period; the window message
stays a measured claim, not a guarantee. The frontend fixtures captured
before this change still show the old sentence (verbatim captures, left as
they are).

### Integration review fixes merged (2026-10-27)

- [x] place-fix-geo (1:10m coastline, Clipperton CP, Bouvet BV), place-fix-weather
      (a COR wins its tie, `since` from the reads, METAR refresh every 3 min),
      place-fix-web (icon-only label when it would wrap, the place flight padded
      under the button even when it mounts late, the button only where
      /api/version lists "place"). Each accepted by an adversarial verifier
      (web after a second pass). Merged tree: pytest 1282, vitest 553, tsc,
      mypy, ruff, build in 5 languages.
- [x] The verifier's open note on Bouvet, measured instead of faked: 0 of the 89
      live MET Norway warnings (feeds-norway, 2026-10-27) lack a position, all
      carry polygons, so no unplaced NO warning exists to count there today; the
      BV code itself is asserted in the shared country points.

- [ ] Native review (ja): the long tsunami counter label 「津波警報」 names one tier
      (warning) for a counter of every bulletin; the phone's short label is now
      「津波情報」, JMA's umbrella term (2026-10-27, integrator).

## Place report -- INFORM drops close requests (plan, 2026-10-28, branch fix-inform-spacing)

Production, 2026-10-28 04:48Z: the F5 in front of drmkc.jrc.ec.europa.eu
answers a request and then closes the connection without a response for the
requests that follow it too closely; a cold report fires WorkflowGroups,
GetByWorkflowGroup and Countries/Scores back to back, the immediate fresh
retry is dropped too, and `risk.country` reads "the source cannot be
reached" for the first countries asked after a start. No critical file is
touched (main.py, core/config.py, docker-compose.yml, deploy/nginx.conf
unchanged: the keeper starts from `place.start`, which the lifespan already
calls).

- [x] Reproduce from the Mac (a few spaced requests, SOSForge UA) and with
      the 8111e5a code path itself.
- [x] `place/fetch.py`, generally: `Host.spacing` (quiet seconds between the
      END of one request to the host and the START of the next, every
      attempt included; a spaced host takes one request at a time) and
      `Host.retry_pause` (the quiet after a failed attempt, at least
      `spacing`). The retry waits that quiet only when it still leaves a
      usable attempt inside the host timeout; the first attempt leaves room
      for pause + retry. Hosts without them behave exactly as before.
- [x] INFORM's policy: spacing and pause chosen from the measurement, and the
      pause sized so that a dropped first attempt + pause + answer fits the
      8 s report budget (unchanged).
- [x] `place/risk.py`: the release (WorkflowGroups + the newest published
      group) read at startup and refreshed every 12 h in the background
      (`keep_inform_release`, spawned by `place.start`), through a forced
      `fetch.refresh` that keeps serving the current copy, so a report for
      a new country costs one INFORM request. No special case in the report
      path: build_country reads the same cache entries.
- [x] Tests with a fake F5 (drops a request closer than N s to the previous
      one's end): a cold report after the warm-up gets risk.country ok
      inside the real 8 s budget; two reports at once keep the interval; the
      retry waits the pause; a pause that does not fit the host timeout is
      not taken; other hosts (and their retries) are not slowed. Each fix
      test fails on 8111e5a.

### Review -- INFORM spacing (2026-10-28, fix-inform-spacing)

**Measured from the Mac** (SOSForge UA, about 45 requests to INFORM in 30
min, spaced except inside the repro runs):

- one shared httpx client (keep-alive + cookie jar, as `fetch.py` uses): the
  second read 0 s after the first answer -> `ReadError` (0.40 s), and the
  third (a new connection carrying the cookies) -> `ReadError` too;
- same session 1.0 s after the answer: dropped; 2.0 s, 3.0 s (reused
  connection) and 8.0 s (new connection): answered;
- new connection WITH the cookies 0 s after: dropped; 1.0 s after: answered;
- new client, no cookie: answered back to back (3 of 3), and at 2 s and 5 s.
  From the Mac the front end keys on the session; from the VPS (production
  note) even new connections back to back were dropped. The VPS threshold
  somewhere between 0 and 10 s could not be measured from here (no ssh).
- **the 8111e5a code path itself**, cold, Thailand + Italy + Mauritius at
  once: WorkflowGroups 200, GetByWorkflowGroup `ReadError`, its immediate
  fresh retry `ReadError` -> all three `upstream_unreachable: ReadError from
  drmkc.jrc.ec.europa.eu` (the production symptom, reproduced).
- **the fixed code**, cold, the same three: 5 requests 3.0 s apart, none
  dropped, all three ok -- but Thailand at 8.37 s, past the budget: hence
  the warm-up.
- **the fixed code**, warm-up then the three at once 4 s later: one request
  per country (0.45 to 0.47 s each); Thailand ok 0.46 s after its report
  started, Italy 3.92 s, Mauritius 7.36 s (all inside 8 s), none dropped.
- **a real drop, forced** (spacing 0 in the measurement script only, the
  pause kept): GetByWorkflowGroup dropped (0.40 s), fresh retry 5.0 s later
  200; Scores THA dropped (1.25 s), fresh retry 5.0 s later 200: 1.25 + 5.0
  + 1.30 = 7.55 s, inside the budget. The immediate retry of 8111e5a was
  dropped; the paused one passed 2 of 2.
- answers: 0.4 to 1.5 s, and one Scores (ITA, curl) took 8.3 s.

**Changed:**

- `place/fetch.py`: `Host.spacing` (quiet between the END of a request to
  the host and the START of the next, every attempt counted) and
  `Host.retry_pause` (the quiet after a failed attempt). A spaced host takes
  one request at a time (`__post_init__` refuses otherwise); the quiet is
  waited inside the slot wait (bounded by the host timeout, `busy` after
  it), and before a retry only when at least `MIN_ATTEMPT_S` (1 s, the old
  literal) still follows it. The first attempt leaves room for pause + retry
  (`(remaining - pause) * 2/3`, unchanged for every unspaced host).
  `fetch.refresh()`: a forced background read that keeps serving the copy.
- INFORM: `Host(20.0, concurrency=1, per_minute=20, retries=1,
  fresh_retry=True, spacing=3.0, retry_pause=5.0)`. Timeout 15 -> 20 s so
  the first attempt keeps its 10 s (the 8.3 s answer) and the retry its 5 s.
- `place/risk.py`: `keep_inform_release()` (spawned by `place.start`, so no
  critical file is touched) reads the release at startup and every 12 h
  through `fetch.refresh`; copies live 24 h, so a refresh lands while the
  last one serves. After a failure: 1 min, doubling to 30 min, with an INFO
  line (host-only reason). `build_country` reads the same entries through
  the same `_release()` loop: no special case.
- Tests (`test_place_inform_spacing.py`, a fake F5 that drops a request
  closer than N s to the previous end): the warm report pays one request
  inside the real 8 s budget (real policy); the policy arithmetic against
  the measurements; two cold reports at once keep the interval and none is
  dropped; a drop is retried after the pause; a pause leaving no usable
  attempt is not taken; other hosts and their retries are not slowed; a
  failed refresh keeps the copy. All 7 fail on 8111e5a (6 on what they
  observe, the refresh one on the missing function) and pass after.
  Italy's Scores captured verbatim (sidecar + manifest). The Bouvet test
  switches the quiet off (it is about the country code; 6 s with it).
- Gates: ruff, ruff format, mypy app, pytest 1289 passed.

**Left:** the VPS threshold is unknown (3 s comes from the Mac); if
production still shows drops, `spacing` is one number. A third or fourth new
country asked in the same seconds still goes past the budget (`budget`,
`complete: false`, the panel asks again 5 s later and finds it cached). The
lifespan test in `test_audit5_security.py` runs the real lifespan, so the
keeper now sends one real WorkflowGroups GET per suite run, next to the
source and METAR reads that test already makes.

## IBTrACS ingest memory (2026-10-28, branch fix-ibtracs-ingest-memory) -- plan (critical file docker-compose.yml)

Why: `cyclones.build_index` (the 333 MB IBTrACS ALL CSV, 720 997 rows,
13 339 storms) peaks at about 360 MiB RSS in its child. The VPS has 600-700 MB
available, swap 3.2 of 6 GB used, and the api service has no memory limit: the
peak lands in the neighbours' swap, every time NCEI publishes a new file.

- [x] Measure 8111e5a first: `/usr/bin/time -l`, three runs, same CSV
      (scratch `ibtmem/ibtracs.ALL.csv`, Last-Modified 2026-10-27 09:03:14),
      and the sha256 of the index it writes.
- [x] Cut the build's peak without changing a byte of its output: the parse
      keeps typed buffers (`array.array`) instead of one Python object per
      value, and the 1-degree segment grid is enumerated by numpy in the SAME
      order (segment, then latitude, then longitude) before the same stable
      argsort, instead of five Python lists of 707k ints plus two lists of
      cells all alive at once. Proof: the index sha256 equal to 8111e5a's
      for the same CSV, and the peak before/after, three runs each.
- [x] The build process: one fresh `python -m app.ibtracs_index` per build
      (asyncio subprocess) instead of a `ProcessPoolExecutor` worker, because
      (a) the pool worker unpickles `app.place.cyclones`, so it imports the
      whole `app.place` package (measure the import cost), (b) it stays
      alive, idle, for the life of the API after its first build, and
      (c) once a worker is killed (what the OOM killer does) the pool is
      BROKEN for good: every later ingest fails at once with
      BrokenProcessPool until a restart. The child raises its own
      `oom_score_adj` to 1000 (no privilege needed to raise it), so inside a
      cgroup the kernel kills IT before the API whatever their sizes.
- [x] A killed or out-of-memory build says so: a new unavailable code
      `build_failed` (the 5 languages of `place/messages.py`) instead of
      `upstream_parse`, whose sentence blames the source; the reason names
      the signal. The 10 min -> 6 h backoff and the 24 h check are unchanged.
- [x] docker-compose.yml (critical): `mem_limit` on `api`, sized from the
      measurements (steady API, the place caches' byte bounds, the loaded
      index twice during a swap, the new ingest peak) with the reasoning in a
      comment, plus `memswap_limit` equal to it so the container cannot spill
      into the host swap either. Nothing on `web`.
- [x] Tests that FAIL on 8111e5a: the index is byte-identical to a pinned
      digest of the fixture build; a real build child SIGKILLed mid-build
      (blocked on a FIFO, so the kill is deterministic) leaves the API
      serving, history.cyclones saying why, the backoff set, and the next
      attempt really runs a new child.

### IBTrACS ingest memory -- review (2026-10-28)

**Measured** (this Mac, `/usr/bin/time -l`, the 333 131 682-byte ALL file of
2026-10-27, Last-Modified 09:03:14, one build at a time):

| build | peak RSS, three runs | wall | index sha256 |
|---|---|---|---|
| 8111e5a, as its pool worker imports it | 359.8 / 361.9 / 363.4 MiB | 5.3 s | 778d2798...bce19 |
| branch, new algorithm with the `app.place` imports | 97.9 MiB (one run) | 5.7 s | 778d2798...bce19 |
| branch, as the child runs it (`app.ibtracs_index`) | 77.7 / 83.5 / 86.4 MiB | 5.5-6.2 s | 778d2798...bce19 |

The import alone: `app.place.cyclones` 48.9 MiB, `app.ibtracs_index` 27.7.
Where the old peak was (tracemalloc): the grid's Python lists; then, once
vectorized whole, its int64 temporaries (65 MiB): hence the chunked two-pass
counting sort. `CHUNK = 1 << 16` peaked about 12 MiB higher than `1 << 14`.

**Live, the real API** (port 8361, scratch data dir, PIDs 55060 then 56673,
each stopped by its PID): a place report started the first ingest, NCEI
answered 304 to the kept file's Last-Modified, `python -m app.ibtracs_index`
ran 5.6 s (74.6 MiB sampled), the index it wrote has the sha256 above and
history.cyclones served 44 storms at Ko Samui (GAY 1989 first). Second run:
the build process SIGKILLed by its PID after 2.0 s; the API stayed up
(`/healthz` ok), the next report answered 200 with all 22 blocks and
history.cyclones `build_failed` ("killed by SIGKILL (signal 9) before it
finished ..."), French message; the kept CSV stayed, a third report started
no build (backoff), no build process left behind.

**On 8111e5a** (its tests + this branch's new test file, run against its
own `app`): the killed worker gave `upstream_parse` "BrokenProcessPool
building IBTrACS"; a scratch probe then retried with a good CSV: the same
BrokenProcessPool, no process started, no index. The new tests fail there
(per-row cost 304 B against < 160; `upstream_parse` != `build_failed`; no
`mem_limit`), the byte-identity test passes there by design.

**OOM choice inside a cgroup** (mm/oom_kill.c): `oom_badness` = RSS + swap
entries + page tables, plus `oom_score_adj * totalpages / 1000`, totalpages
being the cgroup's limit on a memcg OOM; the highest is killed, only tasks
of that cgroup are candidates, `memory.oom.group` is 0 under Docker so only
that task dies. The child writes 1000 to `/proc/self/oom_score_adj` before
any work (raising needs no privilege): first victim whatever the sizes. Its
death is `build_failed`, the 10 min -> 6 h backoff without an index, the
24 h check with one; nothing restarts the API.

Left, to check at deploy (no ssh from here):
- [ ] `docker inspect` shows Memory = MemorySwap = 671088640 on the api
      container, and the host kernel accounts swap (cgroup v2
      `memory.swap.max` present); without it `memswap_limit` is ignored with
      a warning and only RAM is capped.
- [ ] During the next real ingest on the VPS: `cat /proc/<child>/oom_score_adj`
      is 1000 (asserted in CI on Linux; macOS has no /proc), and the peak
      RSS of the child under glibc (budgeted 100 MiB for 78-87 here).
- [ ] The steady 220-290 MB is the production figure handed to this lane,
      not re-measured here (the local API sat at 110-240 MiB during reports).
- [ ] Native review (es, ja, id) of the new `build_failed` sentence.
- [ ] `busy` still says "The source is busy" for "less than 1 GB free in the
      data directory": the same misattribution, left as it was.

## UI leftovers of the fold fix (fix-ui-leftovers, from 8111e5a, 2026-10-28)

Plan (no critical file touched: styles.css, tests, tools/responsive.py):

- [x] 1. Forced colours: ONE forced-colors focus block at the end of
      styles.css -- an important 2 px Highlight outline on `:focus-visible`
      (exclusions in `:where()`: the search input and the language select,
      whose frames carry the ring, and the dialog containers, which show no
      ring in the normal theme either), the two frames, the inset rings kept
      inside, HighlightText on the pressed (Highlight) segment. Checked in
      Chrome with forced-colors emulated, every focusable kind, pixels
      changed around each one, before and after; normal theme unchanged.
- [x] 2. Map credit: on the phone layout, MapLibre's compact attribution
      sits beside the zoom column (margin-right 64 px = 10 + 44 + 10),
      scoped under `.map`; the place report's button keeps the top-left.
      tools/responsive.py gains a map controls check (credit over a zoom
      button or the report button, as shown and toggled by a tap).
- [x] 3. 568x320 scoped: measure; change only if the first event keeps
      >= 67 px and nothing moves on the other 29 viewports, else document.
- [x] 4. Tests that fail on 8111e5a: forcedFocus.test.ts, mapCredit.test.ts,
      test_responsive_tool.py (map credit verdict). Gates. Review below.

### Review -- UI leftovers (fix-ui-leftovers, 2026-10-28)

Measured against this worktree's Vite (:5361) proxied READ-ONLY to
production (GET /api, the /ws subscription), one headless Chrome at a time,
en, Near me at 48.85,2.35, place "Ko Samui". Layout: the integrator's
tools/responsive.py (place-int) measure() + verdict(), with probes added to
its MEASURE (first event, every block above the feed, the scope bar's parts,
the map controls), all 30 viewports x World / Near me / place, before (the
8111e5a stylesheet) and after.

**1. Focus in forced colours (fixed).** Chrome, `Emulation.setEmulatedMedia`
forced-colors: active, a real Tab key then focus(), pixels changed in a clip
around each target (focused vs focus moved away), 26 targets: buttons
(header, Filters, footer tool, place clear, scope counts, zoom in / out,
place report), links (footer, event panel, place report), the search input
(its frame), the language select (its pill), the pressed and unpressed
segments, a feed row, the sources strip, the map canvas, MapLibre's
attribution summary, the filter sheet's close / checkbox / chip, the event
panel's close, the place report's close / "more" and its dialog.

| forced colours | 320x568 | 568x320 | 1280x720 | 1280x720 light |
|---|---|---|---|---|
| targets with a ring, before | 1 of 26 | 1 of 26 | 1 of 26 | 1 of 19 |
| targets with a ring, after | 25 of 26 | 25 of 26 | 25 of 26 | 19 of 19 |

Before, every button, link, segment, row, map control and dialog control
changed 0 px; the input 20 px (its text caret, forced too); the only ring
was the pressed segment's own box-shadow, which survives because the block
opts it out (`forced-color-adjust: none`). After: 196 to 220 px (the 24 px
attribution summary) to 5152 px (the map canvas at 1280), e.g. zoom-out
401, the place report button 1375, the place clear 600, the pressed segment
648 (HighlightText ring inside the Highlight segment). The one target
without a ring is the place report's dialog container, deliberately, as in
the normal theme. Normal theme, 320x568 and 1280x720: 26 of 26 targets
identical before / after (computed outline, box-shadow, changed pixels).
Not reachable today: an event panel `summary` (no event with a description
in the first 15 rows) and the climate `summary` (no failed source); the
summary kind is measured on MapLibre's. The build keeps the rules
(minified CSS checked).

**2. The map's credit (fixed).** Before, on 8 of 30 viewports, a tap on
zoom-out could land on the credit: closed, 576 px^2 and 2 of 9 tap points
(568x320, both text scales; 96 px^2 at 932x430); open (by itself on a map
640 px wide: 667x375, 844x390, or by a tap), 1056 px^2 and 3 of 9, and at
932x430 176 px^2 and 2 of 9 (corrected by the verifier's re-measure);
open on 280x653 and 320x568 (the strip wraps to two lines), 572 px^2 and 3
of 9. After: 0 px^2 in both states on all 90 runs, 9 of 9 taps land, the
place report's button never covered (0 px^2, both states). Same page, same
data (CSSOM A/B, 90 runs): deleting this branch's 6 rules moves only the
credit's own elements (its container, details, summary, text and 3 links,
54 px) on the 17 phone-layout viewports, nothing on the other 13, and no
other element anywhere. The two-run comparison does show other moves, all
live data (the vital banner went from two lines to one between the runs).

**3. 568x320 scoped (documented, not changed).** Unchanged before / after:
Near me first event 238 / 82 px visible, the second count at 312-328 (8 of
16 px above the fold); place 298 / 22 (today "Nothing within 1000 km of Ko
Samui" adds a 60 px intro), the clear button 297-341 (23 of 44), the second
count 311-343 (9 of 32). Why not: the scope bar's column starts at y 238
under the full-width tools row and has 82 px above the fold; it holds the
44 px switch row, then a second row of 44 px targets (the counts control,
and the clear button in place mode): 4 + 44 + 4 + 44 + 4 = 100 > 82, and
no target goes under 44 px. The clear button in the switch row needs 206 +
6 + 44 = 256 px of a 245 px column, and the counts would still be a second
row. Moving the bar up beside the tools is the World layout, measured at
286 / 34 px for the first event (< 67). A wider column or a smaller map
would change 568x320 at 200 % text too (same media), or put the place
under the report button. Needs the DOM change the recheck named (the watch
line out of `.filters`), not CSS.

Tests failing on 8111e5a, passing after: forcedFocus.test.ts 6 of 6
(fail), mapCredit.test.ts 2 of 4 (fail; the other 2 are guards: MapLibre's
own margins, every `.maplibregl-*` override under `.map`),
test_responsive_tool.py `test_the_map_credit_must_not_lie_on_the_map_controls`
(fails against 8111e5a's tool). tools/responsive.py with the new check on
the 8111e5a stylesheet: 8 of 13 viewports FAIL on the credit; after: World
30/30, Near me 30/30, place 29/30.

Found on the way, not fixed (out of scope):
- [ ] normal theme: a focused map canvas shows NO ring (0 px at 320x568 and
      1280x720, before and after): THE ring is a box-shadow and MapLibre's
      container clips it. Forced colours now draw one inside; the normal
      theme needs `--ring-inset` on `.map .maplibregl-canvas:focus-visible`.
- [ ] place mode, Pixel Fold open landscape (841x673): no event above the
      fold when the place has nothing within reach (scope bar 177 px + the
      61 px intro, first event at 722), identical before / after; World and
      Near me pass there.

## Follow-ups integration (2026-10-28, branch followups-2026-10-28, integrator)

Merged on origin/main 8111e5a: fix-inform-spacing (08ffe43),
fix-ibtracs-ingest-memory (a4e30f5, 5f1d654), fix-ui-leftovers (f198de3,
70f9007, 3bd8c3b). The only conflicts were the three appended todo
sections, all kept. Each branch was accepted by its own adversarial
verifier; their low notes, handled here:

- [x] A build process that dies before main() (an import, the
      interpreter, its cwd) exited 1 with no JSON line and read as
      `upstream_parse`, blaming IBTrACS for our side: now `build_failed`,
      "exited with status N before reading the file". Test kills the
      mutant (upstream_parse without the fix).
- [x] The compose sizing comment claimed "every worst case at once": it
      now says which parts are byte-bounded and names what is outside the
      sum (entry-bounded caches, websocket queues, socket memory, the
      healthcheck), covered by the 84 MiB margin. Comment only.
- [x] tools/responsive.py: a run where the map credit had no text yet
      passed that check without judging it; the line now says "map credit
      NOT judged".
- [x] The UI review's 932x430 open-credit numbers corrected (176 px^2, 2
      of 9, from the verifier's re-measure).
- [ ] Normal theme: a keyboard-focused map canvas shows no ring (the map
      clips the outer box-shadow, and an inset shadow paints under a
      canvas). Fix is an outline with a negative offset; it needs one
      measured Chrome run, not taken today (Mac swap 1.1 GB free).
- [ ] Japanese, place mode, 280x653: no event above the fold (same on
      8111e5a and this branch).
- [ ] 568x320 Near me / place: the second count straddles the fold; needs
      the watch line out of `.filters` (a DOM change).
- [ ] main.py's comment at `place.start` names only the METAR file (critical
      file, left).

Gates on the merged tree: ruff check + format (153 files), mypy (71 files),
pytest 1294 passed (3 Chrome-launching responsive tests deselected for the
one-Chrome rule on a memory-short host; CI runs them), tsc, vitest 577/577,
build with 5 languages prerendered.

Deploy checklist (from the branch reviews):
- [ ] `docker inspect sosforge-api-1`: Memory = MemorySwap = 671088640, and
      cgroup v2 `memory.swap.max` exists (else memswap is ignored).
- [ ] risk.country ok for the first new countries after the restart (the
      INFORM keeper warms the release; raise `spacing` if the VPS drops).
- [ ] At the next real IBTrACS ingest: the child's oom_score_adj = 1000 and
      its peak RSS under glibc (budgeted 100 MiB).

## CI hang: a shutdown cancel anyio swallows (2026-10-28, branch ci-hang-fix)

The backend job hung 5 h 25 min in `pytest tests -q` (tests 145..216, the
only `with TestClient(app)` is test 187, test_audit5_security.py:110).
Confirmed offline and deterministically on macOS and in python:3.12-slim:
the lifespan shutdown (`backend/app/main.py`, critical file) cancels each
task ONCE, then `gather`s with no timeout. anyio 4.15.1 (under httpx) loses
that cancel when it lands in the loop step where `connect_tcp`'s winning
attempt cancels its own task group: the host wakes with ONE CancelledError,
anyio's message, and `CancelScope.__exit__` swallows it as its own
(`cancelling()` stays at 1). The source keeps polling, `gather` never
returns. Lose order 10/10 hung on this branch, 10/10 on origin/main 8111e5a,
3/3 under uvicorn + SIGTERM (still running 30 s later); keep order 0/10.
4.15.1 is the latest anyio: no upgrade fixes it.

Plan:
- [x] `main.py` lifespan: re-cancel what is still running, at most 10
      rounds of 0.5 s (5 s, under Docker's 10 s stop grace), log what
      survives, retrieve the exceptions `gather(return_exceptions=True)`
      used to retrieve. Every lifespan task, whatever loop it runs.
- [x] Regression test: the real lifespan, one source whose poll has the
      shape of `connect_tcp` (a task group the winning attempt cancels),
      driven into the lose order; bounded by `asyncio.timeout`, so the
      unfixed code FAILS instead of hanging. Run it against the unfixed
      tree to show the failure.
- [x] Gates: ruff check + format, mypy, pytest; the confirm step's
      deterministic repro (detgate, test 187) against the fixed tree in
      the python:3.12-slim container.

Left out (not the root cause): test 187 without the lifespan (stops ~35
real upstream requests per CI run); a total deadline on the USGS backfill
(a trickling body holds startup, reproduced 2/2 for 90 s).

Review (b9b4eae). `tests/test_lifespan_shutdown.py`, whose single
`sleep(0)` puts the attempt's scope cancel one callback before the
lifespan's cancel loop:
- unfixed (1e28c1c + the test): 10/10 FAILED on macOS and 5/5 in the
  container (python 3.12.15, anyio 4.15.1, --network none), each at the
  3.0 s bound, "cancel lost [1], 1 poll(s)"; the same test without the
  `sleep(0)` (keep order) passes on it, shutdown 0.0 s.
- fixed: 10/10 passed on macOS and 5/5 in the container, call 0.50-0.51 s
  (one re-cancel round).
Confirm step's detgate (test 187, real lifespan, 34 completed connects
held), container, fixed tree: lose 5/5 OK in 0.504-0.511 s, keep 5/5 OK in
0.005-0.011 s; unfixed control lose 1/1 HUNG (34 pending, cancelling()=1).
uvicorn + SIGTERM: fixed lose 3/3 exit in 0.65-0.67 s with "Application
shutdown complete", keep 0.19 s; unfixed lose still running at 30 s, no
shutdown line. No "still running" warning in any fixed run.
Gates: ruff check + format (154 files), mypy (71 files), pytest 1295
passed in 44.06 s (3 Chrome tests deselected). That suite run is the only
real-network run (test 187 still runs the real lifespan).
Cost: a task that needs more than 0.5 s to unwind after its cancel is
cancelled again; the only awaited cleanup found is the context exits
(httpx `aclose`, the EMSC websocket close, `close_timeout=5`), so a slow
websocket close handshake can be cut short at shutdown.

## USGS backfill: a total deadline (plan, 2026-10-28, integrator; critical file app/sources/usgs.py)

Why: the hang hunt (scratchpad followups/hang/confirm) reproduced a second
way to block: the startup backfill's `httpx.AsyncClient(timeout=30.0)`
bounds each READ, not the request, so a body trickling one byte every 2 s
held the lifespan's startup for good (2/2 runs, 90 s+). In production
uvicorn binds no socket before startup ends: the API stays down while it
lasts.

- [x] `backfill()`: the GET under `asyncio.timeout(BACKFILL_DEADLINE_S)`
      (60 s; the day feed is well under 1 MB). A timeout raises
      TimeoutError with a message naming the deadline, which main.py's
      existing `except Exception` logs as "backfill failed (...), cold
      start" and the API starts on the journal alone. No field touched.
- [x] Test: a loopback server sends 200 headers then one byte every 0.2 s;
      with the deadline patched to 1 s, backfill raises within 2 s. On the
      unfixed code it must fail, bounded by an outer timeout, not hang.

Done: with the constant present but no deadline around the GET, the test
fails at its 5 s outer bound (the GET still waiting); on the parent tree
it fails at once on the missing constant; on the fix it passes in 1.0 s.
A second test serves the real day feed (verbatim capture of 2026-10-28,
207 features) and checks all 207 are emitted oldest first: the success
path had no test once the raw-payload test stopped entering the lifespan.

Review of these integrator edits (two verifiers): the USGS deadline
accepted; the coverage lens refuted two claims, both fixed here:
- [x] "CI makes no network calls" was false: test_drill_guards spawns
      `tools/drill.py serve`, which kept climate.run() and the place
      keepers real (27 lookups to 6 hosts per suite run). Without
      `--with-sources` the drill now switches those off too.
- [x] The anyio race test's skip could hide a regression (two awaits
      before the cancel made it skip on the unfixed code). On the measured
      anyio (4.15.1) an unplayed race now FAILS; and a second test, whose
      source loses its first cancel by itself (no anyio), proves the
      re-cancel whatever anyio does. Both fail on the unfixed shutdown,
      including the two-await variant.

## Lane L -- the feed's sources had no attribution surface (2026-12-20)

**Found while clearing the round-3 follow-ups.** `tasks/spec-licences-sources.md`
reads every one of the 34 licences and records, per source, the credit string the
agency requires. None of it reached the product. `/api/sources` exposes
`connected / degraded / errors / events_seen / label / last_* / mode / name /
newest_event_time` -- health only, no licence, no credit, no terms link. The
place report and the climate panel each carry a real `Attribution and licence`
block; the live feed, which is the product, carries none.

That is not cosmetic. Twelve of the 34 are `attribution required`, and the audit
calls out GEOFON by name: the credit is now "GFZ Helmholtz Centre for
Geosciences" and a stale string is a defective attribution, which is a licence
breach. CC BY also requires that modification be disclosed, and this product
re-derives severity, dedupes across sources and withdraws events the agency
still lists.

- [x] `backend/app/sources/licences.py`: one entry per registry key -- licence
      name, the verbatim required credit, terms URL, commercial verdict, and
      whether we modify the data. Strings copied from the audit, not re-derived.
- [x] `/api/sources` carries it, so every client can show it without a second call
- [x] a test that every registered key has an entry, so a new source cannot ship
      without one (the `check-env` philosophy: the code is the count)
- [x] the footer renders the credit behind "Voir plus" (global UI rule)
- [x] `usdm.py`'s out-of-date credit docstring, flagged by the audit for lane B1

**Not decided here**: the commercial verdicts are recorded as the audit found
them. Twelve rows are `non-commercial only` or `terms not found`. Shipping a
paid tier is the owner's call and `tasks/spec-licences-sources.md` Appendix B is
the cheapest path through it. This lane makes the position visible, it does not
change it.

## Lane M -- the drill was RED on what we had just shipped (2026-12-20)

Found by running `make drill` after the round-3 deploy, on a hunch that
`make ci` was quieter than CI. It was.

**The defect.** Amendment 2 ("the severity floor reads the ISSUER'S tier")
shipped in Android and in the vendored rules table, and in NEITHER the desktop
agent NOR the web. So `backend/app/data/alert-rules.json` -- the file all three
clients carry -- declared `severity_floor.subject = "official_rank if
official_tier is not null else severity_rank"` while two of the three surfaces
ignored it. A declared rule that two clients disobey is worse than no rule:
nothing on screen says the phone and the laptop will behave differently.

Concretely, a Met Office AMBER wind warning is published `moderate` here (the
CAP rule demotes a forecast one rung, which is right on screen), the floor for
a storm is `severe`, and so the agent and the browser said **nothing at all**
about a warning its own issuer had coloured amber. The phone rang.

- [x] `agent/sosforge_agent/proximity.py`: `floor_subject_rank()`, used by the
      `concerns()` floor. An unknown tier falls back instead of silencing.
- [x] `frontend/src/alarm.ts`: same rule in `clearsFloor`, tsunami override kept
- [x] `frontend/src/types.ts`: `official_tier` on `SosEvent`, documented as
      never touching the colour
- [x] tests on both surfaces, including "the issuer can LOWER as well as raise"
- [x] **measured on the live feed**, 300 events, 100 carrying an issuer tier:
      **22 cleared the floor before, 112 after. 90 gained, 0 lost.** Every one
      gained is an orange/amber warning the agency itself called severe:
      44 Meteoalarm floods, 40 Meteoalarm storms, 6 NWS storm Warnings. That
      matches the Android measurement already shipped (0.8 per city per day).

**Why it reached production: `make ci` did not run the drill.** CLAUDE.md says
"CI also runs ... the drill" and `make ci`'s own help says "everything CI runs,
in CI's order". `.github/workflows/ci.yml` does run it; the Makefile target did
not. So the one harness that can see the four surfaces disagree was absent from
the command the repo tells you to run before saying "done".

- [x] `make ci` now ends with `$(MAKE) drill`

**And the drill's own suite had a flake that hid behind it.**
`alertRound3.test.tsx > is forgotten and counted, and rings once the permission
comes back` failed about one run in three, measured 2 of 6 and then 10 of 10
after the fix. `useWatchAlarms` keys its "notifications allowed again" effect on
`now`; three tests rerendered with `Date.now()` twice in a row, and two calls in
the same millisecond are ONE render to React, so the refusal was never
forgotten. The product was never at fault -- its `now` is the one-second tick.

- [x] a `clock()` helper that always advances, at the three rerendering sites.
      The single-render site keeps the wall clock: it cannot race.

**Left for whoever owns the agent next**: the web and Android both treat a
tsunami flag as clearing the floor outright; the agent does not do it at that
site. The drill does not currently cover that case, so it is a suspicion, not a
finding.

## Lane L, part 2 -- what the live browser found that the tests could not

The attribution lane passed every test and showed **nothing** on the live site.
`/api/sources` carried the licence; the footer's rows come from the **websocket
tick**, which did not. Every test injected the field by hand, so not one of
them could see it. A real Chrome against production found it in a minute.

Putting it on the tick would have been the easy fix and the wrong one: a tick
is once a second, and ~400 bytes a source times 34 sources is 13 KB/s per
connected client on a feed whose whole promise is keeping up.

- [x] `/api/licences`, shaped like `/api/alert-rules`: static bytes, strong
      ETag, `public, max-age=3600, must-revalidate`, one fetch a session
- [x] `frontend/src/licences.ts`: fetched once, row wins over table, a failed
      fetch clears its own cache so the next reader retries
- [x] tests on the path that ships: fetched, dead, and row-over-table, plus a
      backend test that the health snapshot still carries NO licence -- which is
      the entire reason the route exists
- [x] verified in real Chrome against production: credit, terms link and the
      modification notice all render, in French, 0 overflow at 390 px

## The counts in CLAUDE.md are now checked (2026-12-20)

CLAUDE.md said the source count "now has a checker behind it instead of a
human's memory". There was no such checker: `make check-env` checks that every
setting is DOCUMENTED, which is a different thing. In the one day since that
sentence was written the line drifted again -- `felt` became a supervised
source with a health row, so 34 ran while the file said 33.

- [x] `backend/tests/test_claude_md_counts.py` reads the number words out of
      CLAUDE.md and compares them with `LABELS`, `build_sources()` and the
      licence table's commercial split. Proven to fail on the exact drift that
      happened, then restored.
- [x] CLAUDE.md corrected: **35 registered, 34 enabled**, 21 of the 34 sellable
      and 13 not.

## Small things seen and NOT changed, for whoever is next

- **HEAD drops the ETag** on `/api/licences` AND on `/api/alert-rules` (0 of 1
  header present on HEAD, 1 of 1 on GET). GET revalidates to 304 correctly on
  both, and every client here uses GET, so this costs nothing today; a
  HEAD-based cache in front would re-download. Pre-existing, not introduced by
  this lane.
- **`nosniff` is sent twice** on `/download/sosforge-latest.apk`, the same
  double-header shape as the CSP. Harmless (identical values) but it is the
  same root cause: the container and the host vhost both add it.
- The agent does not treat a tsunami flag as clearing the floor at the site
  where the web and Android both do. The drill does not cover that case, so it
  is a suspicion and not a finding.

## Android battery: the off-screen socket sleeps (2026-12-28, branch battery-idle-0.1.5)

Owner's phone, `dumpsys batterystats`, 3 h 49 on battery: 13 516 packets in,
13 506 out, mobile radio active 2 h 27 (73 %).

- [x] server: `/ws?tick=idle[&beat=30..600]`, feature `tick_idle`; alerts at
      once, wording-only revisions coalesced to the next beat, no uvicorn ping
- [x] app 0.1.5 (code 10): asks for it off screen only, watchdog on the
      promised beat, alarm + wake lock, adaptive beat, no 3 s loop
- [x] beat 120 s, not 240 (owner, 2026-12-28): a silently dead link is found
      within 150 s, for 30 wake-ups an hour when nothing happens
- [x] the host vhost's `proxy_read_timeout` for `/ws` is 3600 s (read live by
      the coordinating session, 2026-12-28): above the beat, nothing to change
- [ ] deploy the server, then sign and publish the APK (no key on senti4)
- [ ] measure again on the phone: packets per hour, radio active time
