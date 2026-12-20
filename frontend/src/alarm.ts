import type { Kind, Severity, SosEvent } from './types'
import { distanceKm } from './arrival'
import type { T } from './format'

/** Proximity alarms: an alert that matters where YOU are.
 *
 * The feed is worldwide, which is exactly what makes it useless as a warning:
 * a magnitude 6 on the other side of the planet and one 40 km away scroll past
 * at the same size. This module answers one question -- does this event concern
 * the place the user is standing in right now?
 *
 * Everything here is opt-in. The location is never guessed: the browser asks,
 * the user grants, and nothing leaves the device -- distances are computed in
 * the page, and the server is never told where anyone is.
 */

/** How far each hazard actually reaches.
 *
 * These are not arbitrary. An earthquake's felt radius grows with magnitude,
 * so it gets a formula rather than a constant. A tsunami concerns a whole
 * coastline. A flood warning is issued for a county. Using one radius for
 * everything would either drown the user in irrelevant alarms or stay silent
 * when it matters.
 */
export const REACH_KM: Record<Kind, number> = {
  earthquake: 0, // computed from magnitude, see reachOf
  tsunami: 600, // a tsunami travels along an entire coastline
  volcano: 150, // ashfall and pyroclastic reach
  cyclone: 500, // wind field of a mature storm
  flood: 100,
  storm: 120,
  wildfire: 80,
  heat: 200, // heat waves are regional by nature
  drought: 300,
  // A landslide destroys a slope, not a region: the hazard zone is a valley,
  // and a warning ten kilometres away concerns a different hillside.
  landslide: 40,
  // Tighter still. An avalanche bulletin is issued for one massif, and being
  // in the next valley is being somewhere else entirely.
  avalanche: 30,
  // A geomagnetic storm has no epicentre: it concerns a latitude band, and the
  // events carry no position at all. Proximity cannot decide anything here, so
  // it never raises a location alarm.
  space_weather: 0,
  other: 100,
}

/** Minimum severity worth waking someone for, per hazard.
 *
 * A tsunami advisory is worth an alarm anywhere. A "moderate" heat warning is
 * not -- and an alarm that fires for everything is an alarm people switch off,
 * which is the worst outcome for the one time it matters.
 */
const MIN_SEVERITY: Record<string, Severity> = {
  earthquake: 'moderate',
  tsunami: 'moderate',
  volcano: 'severe',
  // Both are issued when a real threshold has been crossed, and both kill
  // people who were a few hundred metres from safety. A moderate one is worth
  // knowing about if you are inside its very small radius.
  landslide: 'moderate',
  avalanche: 'moderate',
  cyclone: 'severe',
  flood: 'severe',
  storm: 'severe',
  wildfire: 'severe',
  heat: 'extreme',
  drought: 'extreme',
  space_weather: 'extreme',
  other: 'severe',
  // Kinds the spec's table names that this server does not publish yet
  // (spec-alert-rules-round3.md, rule 3). Listed so that the day one
  // arrives it lands on its own floor instead of the `other` default, and
  // so the four surfaces agree on the whole table, not on its intersection.
  cold: 'extreme',
  air_quality: 'extreme',
}

/** The floor for one kind, by name: a kind this build does not know falls
 * back to `severe`, never to `info`. */
export function minSeverityOf(kind: string): Severity {
  return MIN_SEVERITY[kind] ?? 'severe'
}

const RANK: Record<Severity, number> = { info: 0, minor: 1, moderate: 2, severe: 3, extreme: 4 }

/** The rank an alarm is remembered at: the severity, plus half a step for
 * the tsunami flag (rule 7).
 *
 * A quake that rang at EXTREME and then gains its tsunami flag (a BMKG
 * update setting `Potensi`) stays EXTREME, and only the flag says "go to
 * high ground": the server counts that change as an escalation
 * (pipeline.py), so does this. Half a step keeps every rank saved before it
 * comparable, and a fall and climb back to a rank already announced does
 * not ring again (the memory keeps the HIGHEST). */
export function rankOf(event: SosEvent): number {
  return RANK[event.severity] + (event.tsunami ? 0.5 : 0)
}

/** CAP statuses that mean "this is not a real alert", lower-cased for the
 * comparison: the issuer's own vocabulary is capitalised, a relay's is not. */
const TEST_STATUS = new Set(['test', 'exercise', 'draft', 'system'])

/** Why this event must never alarm, whatever the distance, or null.
 *
 * Rule 6 of the spec, and defence in depth: the server purges on `expires`
 * and the drill server is loopback-only, but a tab holds its events between
 * two purges, and a CAP AllClear relayed at Severe used to arrive here as a
 * brand-new severe alert.
 *
 * The returned string is the reason, for a test and for a log -- never for
 * the reader: a refusal is silence, and silence needs no sentence. */
export function refusalFor(event: SosEvent, now: number): string | null {
  // The warning is over. `now` is the SERVER clock (clockSkew): an expiry is
  // a server-side instant and the browser's own clock has no business in it.
  if (event.expires) {
    const end = Date.parse(event.expires)
    if (Number.isFinite(end) && end <= now) return 'expired'
  }
  // The issuer lifted it. One word, a closed CAP vocabulary.
  if (event.response_type && event.response_type.toLowerCase() === 'allclear') return 'all_clear'
  // A drill is not an emergency: refused by source, and by the marker the
  // drill harness puts in front of its titles.
  if (event.source === 'drill') return 'drill'
  if (event.title?.startsWith('[DRILL]')) return 'drill'
  // ... and refused at the source, when the source says so itself.
  if (event.status && TEST_STATUS.has(event.status.toLowerCase())) return 'test_status'
  // JMA EEW: a training message, or one the agency cancelled.
  if (event.is_training) return 'training'
  if (event.is_cancel) return 'cancelled'
  return null
}

/** The event's `bbox` when it is four usable numbers, null otherwise: a box
 * we cannot read must not stop the point from being judged.
 *
 * The same validation as the agent's `proximity._box`. */
export function readBbox(value: unknown): [number, number, number, number] | null {
  if (!Array.isArray(value) || value.length !== 4) return null
  const [west, south, east, north] = value.map(Number)
  if (![west, south, east, north].every((v) => Number.isFinite(v))) return null
  if (!(south <= north)) return null
  if (Math.abs(south) > 90 || Math.abs(north) > 90) return null
  if (Math.abs(west) > 180 || Math.abs(east) > 180) return null
  return [west, south, east, north]
}

function lonWithin(lon: number, west: number, east: number): boolean {
  if (west <= east) return west <= lon && lon <= east
  return lon >= west || lon <= east // the box crosses the antimeridian
}

/** The shorter way round between two longitudes, in degrees: 170 and -170
 * are 20 degrees apart, not 340. */
function lonGap(a: number, b: number): number {
  const wrapped = (((a - b + 180) % 360) + 360) % 360
  return Math.abs(wrapped - 180)
}

/** Great-circle distance from a point to the nearest point of an area's box
 * (west, south, east, north; `west > east` crosses the antimeridian), 0
 * inside it.
 *
 * The SAME rule as the server's `Zone.touches` (backend/app/scope.py) and
 * the agent's `distance_to_box_km` (proximity.py), so the three agree on
 * what an area warning reaches: latitude and longitude are clamped
 * separately, which is exact across the north and south edges and
 * overstates the gap to an east or west edge far from the equator by a few
 * tens of km at most -- never for a box that contains the place. */
export function distanceToBoxKm(
  lat: number,
  lon: number,
  bbox: readonly [number, number, number, number],
): number {
  const [west, south, east, north] = bbox
  const nearLat = Math.min(Math.max(lat, south), north)
  const nearLon = lonWithin(lon, west, east)
    ? lon
    : lonGap(lon, west) <= lonGap(lon, east)
      ? west
      : east
  return distanceKm(lat, lon, nearLat, nearLon)
}

/** How far this event is from a place: to the edge of its drawn AREA when
 * the source published one, else to its point, else null (rule 2).
 *
 * **The box wins over the point**: the box is the warned area, the point is
 * only its centre. Judging an area warning by its centre kept a Paris agent
 * silent on a UK amber area reaching 232 km from it, while the zoned app
 * (same radius) got it. */
export function eventDistanceKm(event: SosEvent, lat: number, lon: number): number | null {
  const box = readBbox(event.bbox)
  if (box) return distanceToBoxKm(lat, lon, box)
  if (event.lat === null || event.lon === null) return null
  return distanceKm(lat, lon, event.lat, event.lon)
}

/** The rules above, as one readable list: what the watch panel offers in
 * its "what to watch" step and shows under "Show more", so the reader knows
 * what WILL and will not wake them. The same tables, not a copy -- a rule the
 * panel describes is the rule that fires. Earthquakes carry `reachKm: 0`
 * because their reach is computed from the magnitude (`reachOf`). Space
 * weather is left out: it has no position, so it never alarms by proximity,
 * and offering it as a choice would promise an alarm that cannot happen. */
export const ALARM_RULES: { kind: Kind; reachKm: number; minSeverity: Severity }[] = (
  Object.keys(REACH_KM) as Kind[]
)
  .filter((kind) => kind !== 'space_weather')
  .map((kind) => ({ kind, reachKm: REACH_KM[kind], minSeverity: MIN_SEVERITY[kind] }))

/** A tsunami alarms whatever the reader unticked: it is the one hazard where
 * the minutes between the alert and the water decide everything. */
export function alwaysAlarms(event: SosEvent): boolean {
  return event.tsunami || event.kind === 'tsunami'
}

/** How far back an event can be and still be worth an alarm. Beyond an hour,
 * you already know: you felt it, or it is not about you. Ongoing alerts are
 * exempt (see `concerns`). */
export const ALARM_MAX_AGE_S = 3600

/** An earthquake's felt radius, roughly. Empirical and deliberately generous:
 * missing a quake that was felt is worse than one alarm too many. */
export function reachOf(event: SosEvent): number {
  if (event.kind !== 'earthquake') return REACH_KM[event.kind]
  const mag = event.magnitude ?? 0
  if (mag < 4) return 60
  // grows fast with magnitude, as felt intensity does
  return Math.min(1500, 10 ** (0.55 * mag - 0.6))
}

export interface Alarm {
  event: SosEvent
  /** Distance to the event: to the nearest edge of its AREA when it has one
   * (`area` below says so), else to its point. **Null** for an event with
   * neither -- it was matched by country, not by distance (rule 4), and
   * nothing on screen may print a number for it. */
  distanceKm: number | null
  reachKm: number
  /** `distanceKm` is to the edge of the warned area, not to a point. */
  area: boolean
  /** Matched by country alone, because the source published no geometry at
   * all. The reader is told so in place: "Spain, no exact area". */
  countryWide: boolean
}

/** What a place knows about itself, beyond its coordinates (rule 4).
 *
 * `countries` are the ISO alpha-2 codes of the countries the place is in or
 * next to, found IN THE PAGE (countries.ts: a point-in-polygon test on
 * Natural Earth, no geocoding call, the position never leaves the device).
 * `null` means NOT KNOWN YET -- the table is still loading -- and is not the
 * same as an empty list (open sea): neither alarms, but only one of them is
 * an answer. */
export interface PlaceScope {
  /** Ids the SERVER flagged `breaking` or `escalated` on the wire (the
   * store's `fresh` set). Rule 5 counts those as news whatever their age:
   * an UPDATE that revises a quake from M5.9 to M7.1 two hours later is the
   * most urgent thing on the feed, and the age test alone threw it away.
   * The flags travel on the MESSAGE, not on the event, so the surface that
   * received them has to hand them back here. */
  breaking?: ReadonlySet<string> | null
  countries?: readonly string[] | null
  /** Does this place accept alarms for events with no geometry at all?
   * Default OFF -- see `COUNTRY_WIDE_DEFAULT`. */
  countryWide?: boolean
}

/** Rule 4's severity gate: a positionless event alarms at `severe` or above,
 * never below. */
export const COUNTRY_WIDE_MIN_RANK = RANK.severe

/** Is a place allowed to alarm on events with no geometry, unless it says
 * otherwise?
 *
 * **Measured, and the answer is no.** The spec proposes ON (Android's
 * shipped default) and requires the claim to be checked before it ships. On
 * a real capture of the live aggregate (2026-12-20, 2069 events, 141 with no
 * geometry at all, 41 of them at severe or above) the per-kind floor of rule
 * 3 does NOT close the false alarms it was hoped to close:
 *
 *  - Spain: 11 severe `flood` alarms in one day, every one of them an
 *    "Extreme coastal event warning" for a named stretch of the Galician,
 *    Asturian, Cantabrian or Basque coast. For a reader in Madrid, 500 km
 *    inland, all eleven are about somewhere else.
 *  - Portugal: 10 "Red Coastal Event Warning", one per district, Viana do
 *    Castelo to Faro. For a reader in Lisbon, one applies and nine do not.
 *  - Australia: 2 heatwave warnings, one for Tasmania and one for Western
 *    Australia -- 3000 km apart, same country.
 *
 * The reason the floor cannot help: a positionless severe warning is almost
 * never NATIONAL. It is a REGIONAL warning whose region the source names in
 * words and draws nowhere, replicated once per administrative area. Country
 * is the only locator it carries and the country is far too coarse a match.
 *
 * The server lane measured the same thing on its own capture, from its own
 * side (`country_wide.measured` in data/alertRules.json: 23 of 35 from Los
 * Angeles, every one an NWS Bering Sea or Aleutian marine zone product),
 * and reached the same verdict. Two captures, two methods, one answer.
 *
 * So the rule is implemented in full and offered per place, and it is OFF
 * until the reader asks for it -- the agent's default, for the agent's
 * reason. The warnings are not lost: they are in the feed, where a list can
 * be scanned and an alarm cannot. */
export const COUNTRY_WIDE_DEFAULT = false

/** Is this event still news, or has the reader already lived through it?
 *
 * `ongoing` is exempt for as long as it runs, and an event dated in the
 * FUTURE -- a warning published before its onset, which is the whole point of
 * a warning -- clamps to age 0, so it is news (rule 5). */
export function isNews(
  event: SosEvent,
  now: number,
  maxAgeSeconds: number,
  breaking = false,
): boolean {
  if (event.ongoing || breaking) return true
  const age = Math.max(0, (now - Date.parse(event.time)) / 1000)
  return age <= maxAgeSeconds
}

/** Does this event clear its kind's severity floor (rule 3)?
 *
 * A tsunami flag overrides the scale: it is the one thing worth an alarm
 * whatever the label says.
 *
 * The floor is measured against the ISSUER'S own tier when the source
 * published one, not against the severity we show. The two differ on purpose:
 * the CAP rule demotes a forecast one rung and `certainty: Possible` one more,
 * which is right on screen -- a warning that may not happen should not look
 * like one that is happening -- but applying it to the floor as well made this
 * client quieter than the agency. A Met Office AMBER wind warning comes out
 * `moderate` here while the floor for a storm is `severe`, so an amber warning
 * made no sound at all.
 *
 * The colour on screen is untouched. This decides only what may ring.
 * `severity_floor.subject` in the vendored table says exactly this, and the
 * table is what every surface agrees to. */
export function clearsFloor(event: SosEvent): boolean {
  if (event.tsunami) return true
  // An unknown word is not a reason to go quiet: fall back to our own.
  const subject = (event.official_tier && RANK[event.official_tier] !== undefined)
    ? RANK[event.official_tier]
    : RANK[event.severity]
  return subject >= RANK[minSeverityOf(event.kind)]
}

/** Does this event concern the watched place, right now?
 *
 * `kinds` is what the reader chose to watch; absent means everything.
 * `place` carries what rule 4 needs for an event with no geometry at all;
 * absent, such an event never alarms, exactly as before. */
export function concerns(
  event: SosEvent,
  lat: number,
  lon: number,
  maxAgeSeconds: number,
  now: number,
  kinds?: readonly Kind[],
  place: PlaceScope = {},
): Alarm | null {
  // Rule 6, FIRST: an expired, lifted, cancelled or drill event is refused
  // before anything else is asked about it. A CAP AllClear relayed at
  // Severe used to arrive here as a brand-new severe alert.
  if (refusalFor(event, now) !== null) return null
  if (kinds && !kinds.includes(event.kind) && !alwaysAlarms(event)) return null
  if (!isNews(event, now, maxAgeSeconds, place.breaking?.has(event.id) ?? false)) return null
  if (!clearsFloor(event)) return null

  const km = eventDistanceKm(event, lat, lon)

  // Rule 4: no point and no box. Country is the only locator such an alert
  // carries, so it is the one that decides -- and only at severe or above,
  // and only for a place that asked for it.
  if (km === null) {
    if (place.countryWide !== true) return null
    if (RANK[event.severity] < COUNTRY_WIDE_MIN_RANK) return null
    const code = event.country_code?.toUpperCase()
    if (!code) return null
    if (!place.countries?.includes(code)) return null
    return { event, distanceKm: null, reachKm: 0, area: false, countryWide: true }
  }

  const reach = reachOf(event)
  if (km > reach) return null

  return {
    event,
    distanceKm: km,
    reachKm: reach,
    area: readBbox(event.bbox) !== null,
    countryWide: false,
  }
}

/** Every event that concerns the place, nearest first. The ones matched by
 * country alone come last: they carry no distance to sort on, and a list
 * that put them first would rank what we cannot place above what we can. */
export function alarmsFor(
  events: SosEvent[],
  lat: number,
  lon: number,
  maxAgeSeconds: number,
  now: number,
  kinds?: readonly Kind[],
  place: PlaceScope = {},
): Alarm[] {
  return events
    .map((event) => concerns(event, lat, lon, maxAgeSeconds, now, kinds, place))
    .filter((a): a is Alarm => a !== null)
    .sort((a, b) => (a.distanceKm ?? Infinity) - (b.distanceKm ?? Infinity))
}

/** A one-line reason, for the notification body and for the watch list.
 *
 * TRANSLATED. It used to be built here in English in all five languages
 * ("12 km away" under a Japanese title), while the title beside it went
 * through the dictionary. */
export function alarmText(t: T, alarm: Alarm): string {
  const mag = alarm.event.magnitude !== null ? `M${alarm.event.magnitude} ` : ''
  const where = alarm.countryWide
    ? alarm.event.country_code
      ? t('feed.countrywide', { country: alarm.event.country_code })
      : t('feed.noarea')
    : alarm.area
      ? t('alarm.area', { km: Math.round(alarm.distanceKm ?? 0).toLocaleString() })
      : t('feed.distance', { km: Math.round(alarm.distanceKm ?? 0).toLocaleString() })
  return `${mag}${alarm.event.place} -- ${where}`
}
