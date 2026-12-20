# Spec -- ONE alerting rule, four surfaces (round 3, 2026-12-20)

> Owner's requirement, verbatim: *"tout le systeme de notification et alerte doit
> fonctionner avec precision"*.

## The problem this spec exists to close

SOSForge has **four independent implementations of "does this concern you"**:
the server (`backend/app/{pipeline,scope}.py`), the desktop agent
(`agent/sosforge_agent/`), the web (`frontend/src/`) and the Android app
(`android/app/src/main/.../core/`). Audited on 2026-12-20, they disagree on
**twenty-seven** rules: reach, severity floor, age cut, positionless alerts,
tsunami promotion, area matching, rate limit, and more.

The consequence is not theoretical. Today, the same event can legitimately wake
the phone, stay silent on the laptop and show nothing in the browser -- each
one correct per its own file. Three measured examples:

- A **M7.8 at 500 km** rings the laptop (reach 1188 km) and the browser
  (1500 km) and says **nothing on the phone** (flat 300 km). The phone is the
  device in the pocket.
- An **already-EXTREME quake that gains its tsunami flag** updates the Android
  tray **silently**. The one line that says "go to high ground" arrives with no
  sound.
- A **positionless severe warning** (most of Meteoalarm, most of the WMO
  aggregate: 28 896 of 28 898 area blocks carry no shape) **never** alarms a
  browser, always alarms Android, and alarms the agent only if the owner turned
  a non-default flag on.

A divergence no test can see is a divergence that gets worse. Nothing anywhere
asserts that the four surfaces agree.

## The shape of the fix

**One rules table, generated from one source, consumed by all four surfaces,
and asserted by a contract test on each.**

- Source of truth: `backend/app/alert_rules.py` -- plain data, no I/O, no
  dependency on the rest of the app.
- Published two ways:
  - `GET /api/alert-rules` -- the table, with an `etag` and a `version` integer.
    Added to `/api/version` features as `alert_rules`.
  - `backend/app/data/alert-rules.json` -- the same bytes, written by
    `make alert-rules`, committed, and **vendored** into the three clients:
    - web: `frontend/src/data/alertRules.json` (imported, not fetched -- the
      browser must alarm with no network),
    - agent: `agent/sosforge_agent/alert_rules.json` (packaged),
    - Android: `android/app/src/main/assets/alert-rules.json`.
- A client MAY refresh from `/api/alert-rules` and prefer a **higher**
  `version` than the one it shipped with. It MUST fall back to its vendored
  copy on any failure, and MUST NOT wait for the network before alarming.
- **Contract test on every surface**: each reads the committed JSON and asserts
  its own implementation returns the same answer for the whole fixture matrix
  (`backend/tests/fixtures/alert-rules-matrix.json`, ~120 cases). A surface that
  drifts fails its own build.

### Why vendored and not fetched

The product's governing rule is that it must never lie about its own freshness.
An alarm that depends on a fetch is an alarm that does not fire on a dead link
-- which is exactly when it is needed. The network copy is an upgrade path, never
a dependency.

---

## The table

`version: 1`. Distances in km, times in seconds. `null` means "no limit".

### 1. Reach -- how far an event concerns a place

```
reach_km(event, place) =
    max(place.radius_km, hazard_reach_km(event))
```

`place.radius_km` is the owner's own choice (50 / 100 / 300 / 600 / 1000,
default 300) and is a **floor**, never a ceiling. A hazard that reaches further
than the owner asked for still concerns them.

| kind | `hazard_reach_km` |
|---|---|
| `earthquake` | `felt_radius_km(magnitude, depth_km)` |
| `tsunami`, or any event with `tsunami: true` | `1000` |
| `volcano` | `300` |
| `cyclone` | `500` |
| `avalanche` | `30` |
| every other kind | `0` (so the place radius alone decides) |

```
felt_radius_km(M, depth_km):
    if M is null:        return 0
    r = 10 * 2.6 ** (M - 2)
    if depth_km is not null and depth_km > 70:  r *= 1.4
    return min(r, 2000)
```

Values this yields: M4 → 68 km, M4.5 → 109, M5 → 176, M6 → 457, M7 → 1188,
M7.5 -> 1915.8, M8+ -> 2000 (cap).  [corrected 2026-12-20: this line read 1904, which the formula does not yield; three surfaces implemented 1915.8 and were right]

**Decisions made here, and why:**
- The **agent's** formula wins over the web's `10 ** (0.55M - 0.6)`. It is
  continuous (no M<4 special case), and it carries a **depth term** the web
  lacks: a deep quake is felt far wider than a shallow one of the same
  magnitude. The 1.4 factor above 70 km is the agent's, kept as measured.
- The cap is **2000 km**, the agent's, not the web's 1500. An M8+ is felt
  beyond 1500 km.
- **Tsunami reach is 1000 km**, Android's, not the 600 of the web and the
  agent. A tsunami crosses oceans; 600 km was the conservative guess of a
  surface that could not see the others.
- `avalanche` keeps the web's 30 km, with the web's reason: *being in the next
  valley is being somewhere else*.

### 2. Area events -- `bbox`, and the rule that a point is not an area

An event may carry `bbox: [west, south, east, north]` instead of, or as well
as, a point. It is filled for NWS polygons and UGC zones, WMO CAP areas, UK
Meteoalarm polygons and ash SIGMETs.

```
distance_km(event, place) =
    if event.bbox is not null:  distance_to_box_km(place, event.bbox)
    elif event.lat is not null and event.lon is not null:
                                great_circle_km(place, event)
    else:                       null        -- see rule 4
```

`distance_to_box_km` returns 0 when the place is inside the box, and must wrap
the antimeridian (`backend/app/sources/geometry.py` already knows how; the
agent has a correct port at `proximity.py:37-54`).

**The server and the agent already do this. The web and Android do not** --
`bbox` is not even declared in `frontend/src/types.ts` nor in Android's
`Models.kt`. The measured cost, from the agent's own comment: *a Paris agent
silent on a UK amber area reaching 232 km from it, while the zoned app got it.*

When both a `bbox` and a point exist, the **box wins**: it is the warned area,
the point is its centre.

### 3. Severity floor, per kind

An event below its kind's floor never alarms, whatever the distance.

| kinds | floor |
|---|---|
| `earthquake`, `tsunami`, `landslide`, `avalanche` | `moderate` |
| `volcano`, `cyclone`, `flood`, `storm`, `wildfire`, `other` | `severe` |
| `heat`, `cold`, `drought`, `space_weather`, `air_quality` | `extreme` |

Ranks: `info 0 · minor 1 · moderate 2 · severe 3 · extreme 4`.

This is the **web's** table, the only one of the four that reasoned per kind.
The agent and Android both apply a single global floor, which is why a
**moderate drought 200 km away wakes the laptop** while a moderate landslide
("both kill people a few hundred metres from safety") can be missed.

The owner may raise the floor; the table is the **default and the minimum
granularity**, not a ceiling.

### 4. Positionless events -- the country rule

`distance_km` is `null` for an event with neither point nor box. Most of
Meteoalarm and most of the WMO aggregate are in this state.

```
if distance_km is null:
    alarm only if event.country_code is in place.country_codes
                and severity_rank >= 3 (severe)
                and country_wide is enabled for that place
```

`country_wide` **defaults to ON**, which is Android's shipped default. The web
today refuses every positionless event outright -- a severe national flood
warning for France never reaches a Paris reader in a browser.

> **Measure before shipping.** The agent defaults this OFF, citing a real
> measurement: *63 false alarms from Los Angeles*. That measurement predates
> the per-kind floor of rule 3 and the `severe` gate above. Re-run it on the
> real aggregate before enabling, and if the floor does not close it, say so
> and keep the agent's default. **Do not enable this rule on a guess.**

### 5. Recency -- what counts as news

```
is_news(event) =
       event.ongoing
    or event.breaking           (server flag)
    or event.escalated          (server flag)
    or age_seconds(event) <= 3600
```

`age_seconds` is computed against the **server** clock (`clockSkew`), never the
browser's. For an event whose `time` is in the future -- a warning published
before its onset, which is the whole point of a warning -- `age_seconds` clamps
to `0`, so it is news.

3600 s is the web's and Android's figure. **The agent has no recency rule at
all**: it announces a three-day-old backfilled alert as an emergency, up to 12
times an hour.

### 6. Refusals -- what never alarms, on any surface

| refuse when | why |
|---|---|
| `event.expires` is not null and `expires <= now` | the warning is over |
| `event.response_type == "AllClear"` | the issuer lifted it |
| `event.source == "drill"`, or the title starts `[DRILL]` | a drill is not an emergency |
| CAP `status` in `Test`, `Exercise`, `Draft`, `System` | ditto, at the source |
| `event.is_training` or `event.is_cancel` (JMA EEW) | already correct, keep |

Today only Android refuses `expires` and `AllClear`. No surface refuses a
drill: the protection is topological (a drill server is loopback-only), not
logical. Defence in depth is cheap here.

### 7. Escalation -- when an event that already alarmed alarms again

```
promoted_rank(event) = severity_rank + (0.5 if event.tsunami else 0)

re-alarm iff promoted_rank(now) > promoted_rank(when it last alarmed)
```

The `+0.5` is the web's, and it closes the Android hole where an **already
EXTREME** quake gaining its tsunami flag produced a silent tray update. The
server must apply it too: `pipeline.py` counts the tsunami flag only within
`breaking_seconds` (900 s) of the origin time, and BMKG routinely sets
`Potensi` later than that.

A **fall and climb back** to a rank already announced does not re-alarm.

### 8. First read is history

The first complete snapshot after a connection, a launch, or a newly armed
place is **history**: it populates the "already seen" memory and alarms for
nothing. Only what arrives after it can alarm.

The agent and Android do this. The web does not: pressing "Use my location" in
a region with running severe warnings delivers one notification per event, with
no rate limit.

### 9. Rate limit

At most **12 alarms per rolling hour per surface**, the agent's figure. Beyond
it, alarms are **coalesced into one digest** ("4 more alerts near Lyon"), never
dropped silently, and an `extreme` is never coalesced.

### 10. Quiet hours

Opt-in, default 23:00-07:00 local. A held alarm is **released when the window
ends**, never discarded. `extreme` is never held.

Android has this; the web and the agent do not. Android has a hole: an
escalation during quiet hours is posted silently and the entry stays `POSTED`,
so it is never released -- the owner is never told.

### 11. Withdrawal

When the server purges an event (`cancelled`, `stale`, `lifted`,
`out_of_scope`), a surface that alarmed for it **closes or cancels** its
notification and records it as retired. A retired id **never alarms again**,
even if the source re-lists it -- the measured JMA-tsunami pattern is a purge
and a re-add every five minutes.

The web and the agent both forget the id on a purge, so each cycle produces one
"Ended" follow-up **and** one fresh "take cover".

### 12. Memory bounds

| memory | bound |
|---|---|
| alarmed / posted | 2000, evict oldest by **event time**, not insertion |
| retired | 2000 |
| seen-below-threshold | 3000 |
| prune | 7 days |

A still-running alert must not fall out of memory and ring again. The web's
cap is 500 and the agent's judged-set is **unbounded** (a leak).

---

## What each surface must change

Ranked by severity. Each item names the file that owns it.

### Server -- `backend/`
1. `pipeline.py:134` -- clamp `age_seconds` to 0 for an `ongoing` or
   future-dated event, so an orange→red upgrade **before onset** is
   `escalated`. Today it is flagged nowhere, and advance notice is what the
   feature exists for.
2. `pipeline.py:147` -- apply rule 7's `+0.5` tsunami promotion outside the
   900 s window.
3. `sources/nws.py:30` -- the query is `message_type=alert`, which **excludes
   NWS Cancel and Update**. A cancelled tornado warning stays on every surface
   for up to 6 h 5 min. Poll cancellations and feed `self.retractions`.
   Measure what `message_type=alert,update` changes before widening it.
4. Add a CAP `status` guard (rule 6) to the Meteoalarm, WMO and GDACS parsers.
5. Publish `GET /api/alert-rules`, add `alert_rules` to `/api/version`.

### Desktop agent -- `agent/sosforge_agent/`
6. Implement rules 5, 6, 3 (it has **no** recency rule, no `expires` check, no
   `AllClear` check, and one global floor with no kind filter).
7. `config.py:18` -- the socket URL carries no `chunks=1`, so a large snapshot
   arrives as one frame against a 15 s silence watchdog: on a slow link the
   agent never finishes its first snapshot and reconnect-loops forever,
   protecting nobody. Add `chunks=1`, `tick=lite`, a connect timeout, and 1013
   handling. Feature-detect through `/api/version`.
8. Ask for a **pinned** snapshot (`chunks=1` sets `pin`), or every running
   severe alert older than the 300-event cut is absent from its history and
   rings as new.
9. Reconnect backoff ceiling 60 s → 15 s, to match the others.
10. `__main__.py:79` -- setup calls `ipapi.co` to guess the country, which
    sends the owner's IP to a third party and contradicts the module's own
    "no telemetry" promise. Ask, or geocode from a place they add.

### Web -- `frontend/src/`
11. Declare `bbox` in `types.ts` and implement rule 2 in `alarm.ts`.
12. Implement rule 4 (positionless), rule 8 (first read is history), rule 9
    (rate limit), rule 6 (`expires`, `AllClear`, drill).
13. `alarm.ts:165` -- the notification **body is hard-coded English** in all
    five languages. The i18n key already exists and is unused:
    `i18n.ts:645 "feed.distance"`.
14. `useWatchAlarms.ts:77` -- the return of `showNotification` is discarded
    while the event is already marked alarmed: a permission revoked between two
    events means it is remembered as rung and never rings again.
15. Raise the alarmed cap to rule 12 and evict by event time.

### Android -- `android/app/src/main/.../core/`
16. `geo/Geo.kt:68` -- reach is **flat `place.radiusKm`** with no magnitude
    term. Implement rule 1. This is the single largest miss in the product.
17. `alert/AlertRules.kt:126` -- implement rule 7's `+0.5`.
18. Declare `bbox` in `net/Models.kt` and implement rule 2.
19. `alert/AlertRules.kt:234` -- an escalation silenced by quiet hours stays
    `POSTED` and is never released. Keep it `HELD`.
20. `net/SosApi.kt:169` -- the background socket asks the server to filter at
    the owner's floor, which starves the `seen` memory that rule 7 needs. Ask
    for one rung below the floor, or keep `seen` from the tick's counters.
21. Implement rule 3's per-kind floors.

### All four
22. The contract test (`alert-rules-matrix.json`), and `make alert-rules` to
    regenerate the vendored copies. A surface that drifts fails its own build.

---

## Verification -- what "done" means here

Per the product's own bar, and the lesson that *green tests on hand-picked
cases say nothing about recall*:

- The matrix test passes on all four surfaces.
- **Before/after on real data** for every rule that changes what is published:
  replay a real capture through each surface and report the count of alarms
  gained and lost, with every gained one judged by eye. Rule 4 (positionless)
  and rule 3 (per-kind floors) are the two that will move the most; rule 4 must
  reproduce or refute the agent's 63-false-alarm measurement before it ships.
- `tools/drill.py` gains a scenario per rule, and a `make drill` target: it is
  the only end-to-end notification harness and today it is invoked by hand
  only, from no Makefile target and no CI job.

---

# Amendments after the lanes measured it (2026-12-20)

Two defects in this spec, each found independently by more than one lane, each a
decision the lanes correctly refused to take alone. Both are corrected here, and
the correction is normative: the generated `alert-rules.json` is the contract and
must be regenerated.

## Amendment 1 -- reach: physics sets a BAND, the owner chooses inside it

**The defect.** Rule 1 said `reach_km = max(place.radius_km, hazard_reach_km)`
with a default place radius of 300 km. Taken with the per-kind table, `max()`
makes every reach tighter than 300 km **unreachable**: `avalanche: 30` and
`landslide: 40` can never bind for anybody who kept the default. Lane A
implemented the formula as written and asserted the consequence out loud
(`test_reach.py::test_an_avalanche_bulletin_three_hundred_kilometres_away_still_rings`)
rather than quietly papering over it. That test is correct and it is describing a
bug in this document, not in the code.

**Why `max()` was wrong.** It conflated two different quantities:

- `place.radius_km` is how much of the world the owner wants to **watch**. It is
  a statement of interest.
- `hazard_reach_km` is how far the hazard can physically **arrive**. It is a
  statement of fact.

An interest cannot extend a fact. Someone in Grenoble who asks for 300 km has
not thereby made an avalanche in the Austrian Alps able to reach them, and
waking them for it at 03:00 is exactly the false alarm this round exists to
remove. Equally, an interest cannot shrink a fact: someone who asks for 50 km
must still be told about a tsunami, because the wave does not care what they
asked for.

**The rule.** Each kind publishes a band, and the owner's radius is clamped into
it:

```
reach_km = min(max(place.radius_km, reach_min_km[kind]), reach_max_km[kind])
```

- `reach_min_km` -- the hazard arrives at least this far, whatever the owner set.
  A floor the owner cannot lower.
- `reach_max_km` -- the hazard does not arrive beyond this, whatever the owner
  set. A ceiling the owner cannot raise.
- Between the two, the owner decides.

| kind | `reach_min_km` | `reach_max_km` | why the ceiling is where it is |
|---|---|---|---|
| earthquake | `felt_radius_km` | `felt_radius_km` | physics fixes it exactly; the owner has no say |
| tsunami | 1000 | 1000 | the wave crosses basins; a 50 km setting must not hide it |
| avalanche | 10 | **30** | the next valley is somewhere else |
| landslide | 20 | **60** | a slope, not a region |
| volcano | 100 | 500 | ash travels, the vent does not |
| flood | 100 | 300 | a catchment |
| wildfire | 50 | 300 | smoke outruns flame |
| storm, cyclone | 120 | 1000 | a cyclone's field is genuinely that wide |
| heat, cold, drought | 150 | 1000 | synoptic, and slow enough to read as a list |
| air_quality | 100 | 500 | a plume |
| space_weather | global | global | no geometry applies |
| other | 100 | 300 | the conservative default |

A kind whose floor and ceiling are equal takes the owner's radius out of the
decision on purpose, and says so.

**Also corrected:** the M7.5 checkpoint printed earlier in this document as
1904 km is a slip. `10 * 2.6**5.5 = 1915.8`; lane A and lane B2 both measured
1915.8 and the generated JSON publishes that. The formula is unchanged, the
printed figure was wrong.

## Amendment 2 -- the severity floor is read on the ISSUER'S tier, not on ours

**The defect, and it is the serious one.** Rule 3 gives `storm` and `flood` a
floor of `severe`. This product's own CLAUDE.md says, of Meteoalarm:

> For Meteoalarm only, the colour is a floor: orange >= MODERATE, red >= SEVERE.

Put together: a Meteoalarm **orange** warning normalizes to `moderate`, the floor
for its kind is `severe`, and therefore **no orange European warning can alarm on
any surface** -- not the browser, not the desktop agent, not the phone. Lane A hit
it as a failing drill (`tools/drills/05-relocated-out.json`, a UK Met Office
orange) and correctly refused to "fix" the drill to make the red go away.

Orange is the second of Meteoalarm's four tiers and it is the tier most of Europe
spends most of its severe weather in. Silencing it is a bigger failure than the
NWS advisory noise the floor was built to stop, and it violates this product's
written rule that **an official colour is never contradicted on screen**.

**Why a flat floor cannot work.** The floor was calibrated against NWS
`moderate` products -- wind advisories, coastal flood advisories, 35 of them in
lane A's 72 h capture -- which genuinely are not alarms. But our normalized
`moderate` now holds two different things:

- an **advisory**: the issuer itself placed it below its warning tier;
- a **warning the CAP rule demoted**: the issuer called it a warning, and we
  lowered it one rung for being a forecast.

A number that cannot tell those apart will always either wake people for
advisories or silence real warnings. We have been doing the second.

**The rule.** The floor is evaluated against the **issuer's own tier** where the
issuer publishes one, and against our normalized severity only as a fallback:

```
floor_rank = severity_rank(severity_floor[kind])
subject     = official_rank if official_tier is not None else severity_rank(severity)
alarms      = subject >= floor_rank
```

`official_tier` is what the issuing service called it, carried through the
pipeline unmodified and never mapped onto our palette:

| issuer | field read | `official_tier` |
|---|---|---|
| Meteoalarm | `awareness_level` colour | green=info, yellow=minor, **orange=severe**, red=extreme |
| NWS / WMO relays of NWS | the event name's own word | Advisory=minor, Watch=moderate, **Warning=severe**, Emergency=extreme |
| CAP generally | `<severity>` | as published, before our demotion |
| everything else | -- | `None`, so our severity is used |

An orange Meteoalarm storm warning therefore clears a `severe` floor, because
the Met Office called it a warning. An NWS *Advisory* does not, because the NWS
called it an advisory. **The demotion still governs what colour appears on
screen** -- amendment 2 changes only what is allowed to make a noise, so the CAP
rule and the "never contradict an official colour" rule both stand unchanged.

**This must be measured before it ships**, on the same captures the lanes already
took, and the measurement reported as gained/lost with every gain judged by eye.
The expected shape: Europe's orange tier returns, the NWS advisory tier stays
silent. If the count of gained alarms per city per day is not small, the band is
wrong and it comes back here, not into a client.

`tools/drills/05-relocated-out.json` stays an **orange** warning. It was right
all along; it was the floor that was wrong. The drill's expectation stands and
the `bbox`-by-area cover it provides is kept.

## What these two amendments change downstream

- `backend/app/alert_rules.py` grows `reach_min_km`/`reach_max_km` per kind and
  `official_tier` handling; `alert-rules.json` is regenerated and **re-vendored**
  to all three clients. Every contract test is expected to fail until it is.
- The pipeline must carry `official_tier` on the event; sources that know their
  issuer's tier must set it (Meteoalarm, NWS, the CAP readers, the WMO relay).
- The clients read the band and the tier; none of them re-derive either.

## Amendment 3 -- a tsunami flag RAISES a reach, it never narrows one

Lane N found a divergence it was right to keep rather than obey. The spec's
table reads "tsunami, or any event with `tsunami: true` -> 1000", and the agent
returns 1000 **first**, before the kind's own reach is considered. Android takes
the **max** instead. The two disagree only for an M7.6 or larger that carries a
tsunami flag: the agent narrows it from 2000 km to 1000, Android keeps 2000.

**Android is right and the spec was wrong.** A reach that *shrinks* when a
hazard gets worse is indefensible. The felt radius of an M8 is 2000 km because
the ground moves that far; a tsunami warning arriving on top of it does not
un-shake those people. The rule, consistent with amendment 1's band:

```
if event.tsunami or kind == tsunami:
    reach_min_km = max(reach_min_km[kind], 1000)
    reach_max_km = max(reach_max_km[kind], 1000)
```

The tsunami figure is a **floor applied to both bounds**, never a replacement.
It can only ever tell more people, which is the correct direction for the one
hazard where being told late is being told after the water.

This settles the divergence across all four surfaces: Android keeps what it
built, the agent and the server adopt the max, and the contract matrix gains a
case for M7.8 + tsunami (expected 2000, not 1000).

## Amendment 2 -- the measurement the amendment itself demanded (2026-12-20)

Run on the live feed, 2000 events, before anything shipped.

**Rule 3 as first written silences 150 events.** Their issuers:

| source | silenced | what the issuer actually called it |
|---|---|---|
| Meteoalarm | 96 | orange warnings -- the tier amendment 2 exists for |
| NWS | 42 | High Wind, Winter Storm, Heavy Freezing Spray, Red Flag, Freeze, Flood, Coastal Flood -- every one a **Warning** |
| ash / volcano | 11 | routine SIGMETs, no issuer tier, stay silent |
| NWS | 1 | a *Watch*, stays silent |

So the flat floor was not silencing an advisory tier at all. **138 of the 150
are their issuer's own warning tier**, demoted to `moderate` by our CAP rule for
being forecasts. Lane N measured the same cut from the other side and called it
"a 79 % reduction in what alarms"; this says what the 79 % was made of.

**Per city per day, which is the bar this spec set** (300 km default radius,
12 cities on three continents, the ~24 h the feed holds):

| | restored alarms | of which marine products |
|---|---|---|
| Seattle | 4 | 0 |
| Denver | 3 | 0 |
| Los Angeles | 2 | 0 |
| Miami | 1 | 0 |
| Anchorage, New York, Madrid, Paris, Berlin, Rome, Athens, London | 0 | 0 |
| **mean** | **0.8 / city / day** | **0.0** |

**Verdict: amendment 2 ships.** Under one extra alarm per city per day is small
by any reading, and **not one of them is a marine product** -- the Bering Sea
freezing-spray warnings that worried me sit more than 300 km off Anchorage and
reach nobody's alarm. The CLAUDE.md trap ("Hurricane Force Wind Warning is NOT
a hurricane") is not re-opened by this change.

The honest caveat: the European cities read 0 in this snapshot because
Meteoalarm's 96 open orange warnings happen not to sit within 300 km of the
twelve points chosen, not because the restoration does nothing there. The
feed-wide 96 is what those warnings are worth to the people actually under
them, and the whole reason amendment 2 exists.

## Amendment 1, CORRECTED -- ceilings only, and only where the hazard is local

Amendment 1 as first written gave every kind a `reach_min_km` as well as a
`reach_max_km`. That was wrong and it is withdrawn.

**Why it was wrong.** Those floors (flood 100, heat 150, volcano 100,
air_quality 100, other 100) were reasoned out, not measured, and they **widen**
what alarms for an owner who asked for less. Someone who set 50 km would have
begun receiving flood alarms at 100 km and heat alarms at 150 km, because the
spec decided on their behalf that the hazard "really" reaches further. Widening
an alarm radius without a measurement is exactly what this round exists to stop,
and the spec doing it is worse than a client doing it.

**Android caught it**, which is the cross-surface contract test earning its
keep on its first ever compiled run: `Round3Test.the_hazard_reach_table_is_the_specs`
asserts that `flood` and `heat` at a 50 km place return **50**, and that
`volcano` at a 600 km place returns **600**. The owner's radius deciding is the
original design and it is correct.

**The rule, corrected:**

```
reach_km = min(max(place.radius_km, hazard_reach_km[kind]), reach_ceiling_km[kind])
```

- `hazard_reach_km` -- **unchanged** from the original table: tsunami 1000,
  volcano 300, cyclone 500, earthquake = `felt_radius_km`, and **0 for every
  other kind**, so the owner's radius alone decides. A floor.
- `reach_ceiling_km` -- **infinite for every kind but two**: `avalanche: 30`,
  `landslide: 60`. A ceiling.

| kind | floor | ceiling | effect at a 50 km place | at a 600 km place |
|---|---|---|---|---|
| tsunami | 1000 | none | 1000 | 1000 |
| volcano | 300 | none | 300 | 600 |
| cyclone | 500 | none | 500 | 600 |
| earthquake | felt radius | none | felt radius | max(600, felt) |
| **avalanche** | 30 | **30** | **30** | **30** |
| **landslide** | 60 | **60** | **60** | **60** |
| everything else | 0 | none | 50 | 600 |

That is the entire fix for the defect lane A found. The avalanche row could
never bind because `max(300, 30)` is 300; a **ceiling** is what makes 30 mean
30. No other row needed to change.

Amendment 3 is unaffected: a tsunami flag raises the FLOOR to at least 1000 and
never narrows a wider one.

**Status: implemented and green on Android** (`Geo.kt` `reachCeilingKm`), whose
full suite now passes -- 587 tests, 0 failures, and it compiles, the first time
this round's Android code has been built. The server and the agent adopt this
shape; the clients do not re-derive it.
