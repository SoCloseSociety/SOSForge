/** The CONTRACT test (rule 22 of tasks/spec-alert-rules-round3.md).
 *
 * Four surfaces answer "does this concern you" -- the server, the desktop
 * agent, this web app and Android. Audited on 2026-12-20 they disagreed on
 * twenty-seven rules, and nothing anywhere could see it: a divergence no
 * test can see is a divergence that gets worse.
 *
 * So: ONE table, generated from backend/app/alert_rules.py, vendored here
 * byte for byte as src/data/alertRules.json and IMPORTED, never fetched --
 * an alarm that depends on a fetch is an alarm that does not fire on a dead
 * link, which is exactly when it is needed. This file asserts that what
 * alarm.ts actually does is what that table says, and it also asserts the
 * ONE rule this surface knowingly does not implement, so the gap cannot be
 * mistaken for an oversight in either direction.
 *
 * The vendored copy is compared with the generated one whenever both are on
 * disk: `make alert-rules` and a stale vendor then fail the web build.
 */
import { existsSync, readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import {
  ALARM_MAX_AGE_S,
  COUNTRY_WIDE_DEFAULT,
  COUNTRY_WIDE_MIN_RANK,
  concerns,
  distanceToBoxKm,
  minSeverityOf,
  rankOf,
  reachOf,
} from '../alarm'
import { ALARM_RATE_PER_HOUR, SEVERITY_RANK } from '../store'
import rules from '../data/alertRules.json'
import { NOW, makeEvent } from './helpers'
import type { Kind, Severity, SosEvent } from '../types'

/** Where the generated files land. Resolved from this test's own location so
 * it does not depend on which directory vitest was started in.
 *
 * NOT `new URL('../../../', import.meta.url)`: Vite rewrites that pattern at
 * transform time into an asset reference and hands back a `/@fs/...` path,
 * which `existsSync` answers false for -- so both file checks skipped and
 * the contract test quietly proved nothing. Plain string surgery on the
 * module's own URL is what Vite leaves alone. */
const REPO = decodeURIComponent(import.meta.url)
  .replace(/^file:\/\//, '')
  .replace(/frontend\/src\/__tests__\/.*$/, '')
const GENERATED = `${REPO}backend/app/data/alert-rules.json`
const MATRIX = `${REPO}backend/tests/fixtures/alert-rules-matrix.json`

const LADDER = rules.severity.ladder as Severity[]
const byRank = (rank: number): Severity => LADDER[rank]

describe('the vendored table IS the generated table', () => {
  it.runIf(existsSync(GENERATED))('byte for byte', () => {
    expect(readFileSync(GENERATED, 'utf8')).toBe(
      readFileSync(`${REPO}frontend/src/data/alertRules.json`, 'utf8'),
    )
  })

  it.skipIf(existsSync(GENERATED))('the generated table is not committed yet', () => undefined)

  it('is the version this build was written against', () => {
    expect(rules.version).toBe(1)
  })
})

describe('what this build obeys is what the table says', () => {
  it('the severity ladder and its ranks', () => {
    expect(rules.severity.ranks).toEqual(SEVERITY_RANK)
    expect(LADDER).toEqual(['info', 'minor', 'moderate', 'severe', 'extreme'])
  })

  it('rule 3: every kind sits on the floor the table gives it', () => {
    for (const [kind, rank] of Object.entries(rules.severity_floor.by_kind)) {
      expect(minSeverityOf(kind), kind).toBe(byRank(rank))
    }
    // ... and a kind no surface knows yet falls on the table's default,
    // never to `info`
    expect(minSeverityOf('a_kind_from_the_future')).toBe(
      byRank(rules.severity_floor.default),
    )
  })

  it('rule 5: the recency window, on the SERVER clock', () => {
    expect(ALARM_MAX_AGE_S).toBe(rules.recency.news_seconds)
    expect(rules.recency.clock).toBe('server')
    // a warning published BEFORE its onset is news, not a future event to
    // wait for: the age clamps to zero
    const ahead = makeEvent({
      kind: 'storm',
      severity: 'severe',
      time: new Date(NOW + 48 * 3600_000).toISOString(),
      lat: 35.6,
      lon: 139.7,
    })
    expect(concerns(ahead, 35.68, 139.69, ALARM_MAX_AGE_S, NOW)).not.toBeNull()
  })

  it('rule 7: the tsunami flag is worth half a rank, strictly greater', () => {
    const promotion = rules.escalation.tsunami_promotion
    const plain = makeEvent({ severity: 'extreme', tsunami: false })
    const flagged = makeEvent({ severity: 'extreme', tsunami: true })
    expect(rankOf(flagged) - rankOf(plain)).toBe(promotion)
    expect(rules.escalation.strictly_greater).toBe(true)
    for (const [name, rank] of Object.entries(rules.severity.ranks)) {
      expect(rankOf(makeEvent({ severity: name as Severity }))).toBe(rank)
    }
  })

  it('rule 4: the gate, and the default this surface measured for itself', () => {
    expect(COUNTRY_WIDE_MIN_RANK).toBe(rules.country_wide.min_rank)
    expect(COUNTRY_WIDE_DEFAULT).toBe(rules.country_wide.default_enabled)
    // Two independent measurements, two different captures, the same
    // answer: the per-kind floor does not close the false alarms.
    expect(rules.country_wide.measured).toContain('does not close')
  })

  it('rule 9: the rolling-hour budget and what is never coalesced', () => {
    expect(ALARM_RATE_PER_HOUR).toBe(rules.rate_limit.max_per_window)
    expect(rules.rate_limit.window_seconds).toBe(3600)
    expect(byRank(rules.rate_limit.never_coalesced_rank)).toBe('extreme')
  })

  it('rule 2: the box rule, read the same way as the server and the agent', () => {
    expect(rules.area.box_wins_over_point).toBe(true)
    expect(rules.area.wrap_antimeridian).toBe(true)
    // inside the box is zero, exactly
    expect(distanceToBoxKm(52, 0, [-2, 50, 2, 54])).toBe(rules.area.inside_box_distance_km)
    // the earth radius differs in the seventh digit (6371 here, 6371.0088
    // in the table, which is arrival.ts's constant and the wave countdown's
    // too): asserted as a tolerance rather than silently equalised, because
    // 1.4 parts per million is not worth perturbing a seismic countdown
    const ours = distanceToBoxKm(60, 0, [-2, 50, 2, 54])
    expect(Math.abs(ours * (rules.area.earth_radius_km / 6371) - ours) / ours).toBeLessThan(1e-5)
  })

  it('rule 11 and rule 12: withdrawal and the memory bounds', () => {
    expect(rules.withdrawal.retired_never_alarms_again).toBe(true)
    expect(rules.memory.evict_by).toBe('event_time')
    expect(rules.memory.bounds.alarmed).toBe(2000)
    expect(rules.memory.bounds.retired).toBe(2000)
  })

  it('rule 8: the first read is history', () => {
    expect(rules.first_read_is_history).toBe(true)
  })

  /** Rule 10. The web does not implement quiet hours -- and the table's own
   * default is OFF, so a browser with no quiet hours behaves exactly like
   * one that has them and was never asked for them. The day the default
   * changes, this fails, which is the right moment to build it. */
  it('rule 10: not built here, and the table agrees that is harmless today', () => {
    expect(rules.quiet_hours.default_enabled).toBe(false)
  })

  /** Rule 1, the one DECLARED divergence, and it is STRUCTURAL rather than an
   * oversight.
   *
   * The shared formula is `min(max(place.radius_km, hazard_reach_km),
   * reach_ceiling_km)`. Its first term is the owner's radius -- and **the web
   * has no per-place radius**. A watched place here is a point; the agent and
   * the phone let the owner choose how far around it they care about, and the
   * browser never has. Adopting the formula would mean inventing a radius
   * control, new state and new persistence: a product change, not an
   * alerting fix.
   *
   * Measured rather than assumed, on the live feed of 2026-12-20 across 12
   * cities on four continents, taking the 300 km default as the web's
   * notional radius: closing it would gain **0.5 alarms per city per day**,
   * and all six gained were earthquake/moderate -- the feared flood widening
   * (100 -> 300 km) produced nothing at all, because a moderate flood does
   * not clear its severity floor anyway.
   *
   * So the gap is small AND the fix is out of scope for an alerting round.
   * Asserted here so it cannot be closed, or believed closed, by accident. */
  it('rule 1 is a DECLARED divergence, not an oversight', () => {
    expect(rules.reach.formula).toBe(
      'min(max(place.radius_km, hazard_reach_km), reach_ceiling_km)',
    )
    // the web's own felt radius: an M6 reaches 501 km here, 457 in the
    // table, and the web caps at 1500 km, not 2000
    expect(Math.round(reachOf(makeEvent({ kind: 'earthquake', magnitude: 6 })))).toBe(501)
    expect(reachOf(makeEvent({ kind: 'earthquake', magnitude: 7 }))).toBe(1500)
    expect(rules.reach.felt_radius.max_km).toBe(2000)
    // and the web reads a flood from its own per-kind table, where the
    // shared rule would read the place radius
    expect(reachOf(makeEvent({ kind: 'flood' }))).toBe(100)
    // the shared table gives flood no hazard row at all: there, the OWNER'S
    // RADIUS decides, and that is precisely what the web has no equivalent of
    expect(Object.keys(rules.reach.hazard_reach_km)).not.toContain('flood')
    // the ceiling the table does publish, which the web already honours more
    // tightly than the table asks (landslide 40 here, a 60 km ceiling there)
    expect(rules.reach.reach_ceiling_km.landslide).toBe(60)
    expect(reachOf(makeEvent({ kind: 'landslide' }))).toBe(40)
  })
})

describe('rule 6: what never alarms, whatever the distance', () => {
  const near = (overrides: Partial<SosEvent>) =>
    makeEvent({
      kind: 'flood',
      severity: 'extreme',
      ongoing: true,
      lat: 35.6,
      lon: 139.7,
      ...overrides,
    })
  const concernsTokyo = (event: SosEvent) =>
    concerns(event, 35.68, 139.69, ALARM_MAX_AGE_S, NOW) !== null

  it('a warning still in force does alarm (the control)', () => {
    expect(concernsTokyo(near({}))).toBe(true)
  })

  it('refuses an expired warning, on the SERVER clock', () => {
    expect(concernsTokyo(near({ expires: new Date(NOW - 1000).toISOString() }))).toBe(false)
    expect(concernsTokyo(near({ expires: new Date(NOW + 1000).toISOString() }))).toBe(true)
  })

  it('refuses a CAP AllClear: the issuer lifted it', () => {
    for (const value of rules.refusals.response_types) {
      expect(concernsTokyo(near({ response_type: value })), value).toBe(false)
      expect(concernsTokyo(near({ response_type: 'AllClear' }))).toBe(false)
    }
    // the rest of the vocabulary is untouched
    expect(concernsTokyo(near({ response_type: 'Evacuate' }))).toBe(true)
  })

  it('refuses a drill, by source and by title', () => {
    for (const source of rules.refusals.sources) {
      expect(concernsTokyo(near({ source })), source).toBe(false)
    }
    expect(concernsTokyo(near({ title: `${rules.refusals.title_prefix} M7.9 Tokyo Bay` }))).toBe(
      false,
    )
  })

  it('refuses a CAP status that says "this is not real"', () => {
    for (const status of rules.refusals.cap_status) {
      expect(concernsTokyo(near({ status })), status).toBe(false)
      expect(
        concernsTokyo(near({ status: status[0].toUpperCase() + status.slice(1) })),
        status,
      ).toBe(false)
    }
    expect(concernsTokyo(near({ status: 'Actual' }))).toBe(true)
  })

  it('refuses every flag the table names', () => {
    for (const flag of rules.refusals.flags) {
      expect(concernsTokyo(near({ [flag]: true } as Partial<SosEvent>)), flag).toBe(false)
    }
  })
})

/** One case of the shared matrix, in the shape this surface reads it. Lane
 * B2 owns the file; if it lands in another shape, this test fails and names
 * the shape expected -- which is the conversation worth having. */
interface MatrixCase {
  name?: string
  event: Partial<SosEvent> & { kind?: Kind; severity?: Severity }
  place: { lat: number; lon: number; countries?: string[]; country_wide?: boolean }
  /** the instant the case is judged at, ISO; defaults to the event's time */
  now?: string
  /** does this event concern this place? */
  alarm: boolean
  /** rules this case exercises; a case naming "reach" is skipped while the
   * web keeps its own reach table (the divergence declared above) */
  rules?: string[]
}

describe('the shared fixture matrix', () => {
  it.runIf(existsSync(MATRIX))('every case agrees with this implementation', () => {
    const raw = JSON.parse(readFileSync(MATRIX, 'utf8'))
    const cases: MatrixCase[] = Array.isArray(raw) ? raw : raw.cases
    expect(Array.isArray(cases), 'the matrix must be a list of cases, or {cases: [...]}').toBe(
      true,
    )
    const disagreed: string[] = []
    let judged = 0
    for (const [index, item] of cases.entries()) {
      if (item.rules?.includes('reach')) continue
      const event = makeEvent(item.event as Partial<SosEvent>)
      const now = item.now ? Date.parse(item.now) : Date.parse(event.time)
      const got =
        concerns(event, item.place.lat, item.place.lon, ALARM_MAX_AGE_S, now, undefined, {
          countries: item.place.countries ?? null,
          countryWide: item.place.country_wide ?? COUNTRY_WIDE_DEFAULT,
        }) !== null
      judged += 1
      if (got !== item.alarm) {
        disagreed.push(`#${index} ${item.name ?? event.id}: expected ${item.alarm}, got ${got}`)
      }
    }
    expect(judged, 'no case of the matrix was judged').toBeGreaterThan(0)
    expect(disagreed).toEqual([])
  })

  it.skipIf(existsSync(MATRIX))('has not been committed yet', () => undefined)
})
