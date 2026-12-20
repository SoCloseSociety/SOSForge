/** Round 3 of the alerting work (tasks/spec-alert-rules-round3.md), on the
 * web surface. Each block names the rule it closes and the defect that
 * motivated it. */
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ALARM_MAX_AGE_S,
  alarmText,
  concerns,
  distanceToBoxKm,
  eventDistanceKm,
  readBbox,
} from '../alarm'
import { useStore } from '../store'
import { useWatchAlarms } from '../useWatchAlarms'
import { makeEvent, makeStats, resetStore } from './helpers'
import type { SosEvent } from '../types'

const TOKYO = { lat: 35.68, lon: 139.69 }
const PARIS = { lat: 48.8566, lon: 2.3522 }

const shown: { tag: string; body: string; title: string }[] = []
const closed: string[] = []
let permission: 'granted' | 'denied' = 'granted'
class FakeNotification {
  static get permission() {
    return permission
  }
  tag: string
  constructor(title: string, opts: { tag: string; body: string }) {
    this.tag = opts.tag
    shown.push({ tag: opts.tag, body: opts.body, title })
  }
  close() {
    closed.push(this.tag)
  }
}

const flush = () =>
  act(async () => {
    for (let i = 0; i < 10; i += 1) await Promise.resolve()
  })

/** A clock that always moves.
 *
 * `useWatchAlarms` is driven by the server's one-second tick and keys effects
 * on `now` -- among them "notifications are allowed again, so forget what the
 * browser refused". A test that rerendered with `Date.now()` twice in a row
 * could hand it the SAME millisecond twice; React then skips the effect, the
 * refusal is never forgotten and nothing rings. That test failed about one run
 * in three, on machine speed alone, and the product was never at fault: its
 * `now` comes from a tick that always advances.
 *
 * Every test that RERENDERS takes its `now` from here, so a second pass is
 * always a later instant. A test that renders once does not need it. */
const clock = () => {
  let t = Date.now()
  return () => {
    t += 1000
    return t
  }
}

beforeEach(() => {
  resetStore()
  localStorage.clear()
  shown.length = 0
  closed.length = 0
  permission = 'granted'
  vi.stubGlobal('Notification', FakeNotification)
})
afterEach(() => vi.unstubAllGlobals())

// ---------------------------------------------------------------- rule 2
describe('rule 2: an area warning is judged by its AREA, not by its centre', () => {
  it('distance_to_box_km is 0 inside the box and grows outside it', () => {
    const box: [number, number, number, number] = [-2, 50, 2, 54] // the UK midlands
    expect(distanceToBoxKm(52, 0, box)).toBe(0)
    expect(distanceToBoxKm(55, 0, box)).toBeGreaterThan(100)
    expect(distanceToBoxKm(55, 0, box)).toBeLessThan(120)
  })

  it('wraps the antimeridian: a box 179E..-179E contains 180', () => {
    const box: [number, number, number, number] = [179, -38, -179, -36]
    expect(distanceToBoxKm(-37, 180, box)).toBe(0)
    expect(distanceToBoxKm(-37, -179.5, box)).toBe(0)
    // and the gap to it is measured the short way round, not 358 degrees
    expect(distanceToBoxKm(-37, 178, box)).toBeLessThan(120)
  })

  it('the box WINS over the point: the point is only its centre', () => {
    const area = makeEvent({ kind: 'storm', lat: 53, lon: 1, bbox: [-1, 49.5, 3, 53] })
    const byCentre = eventDistanceKm({ ...area, bbox: null }, PARIS.lat, PARIS.lon) ?? 0
    const byBox = eventDistanceKm(area, PARIS.lat, PARIS.lon) ?? 0
    expect(Math.round(byCentre)).toBeGreaterThan(400)
    expect(Math.round(byBox)).toBeLessThan(80)
    // and a place INSIDE the box is at zero, whatever its centre says
    expect(eventDistanceKm(area, 51, 1)).toBe(0)
  })

  it('a place outside an area alarms on its EDGE, and did not before', () => {
    // The agent's own measurement: a Paris agent silent on a UK amber area
    // reaching 232 km from it, while the zoned app got it. Measured again
    // on the live capture of 2026-12-20: of the 123 events carrying a box,
    // 101 have an area reaching more than 50 km beyond the point the server
    // publishes as its centre, and 73 more than 100 km.
    const area = makeEvent({
      id: 'meteoalarm:north-sea-storm',
      kind: 'storm',
      severity: 'severe',
      ongoing: true,
      lat: 53,
      lon: 1, // the centre, 470 km from Paris: beyond the storm reach of 120
      bbox: [-1, 49.5, 3, 53],
    })
    const alarm = concerns(area, PARIS.lat, PARIS.lon, ALARM_MAX_AGE_S, Date.now())
    expect(alarm).not.toBeNull()
    expect(alarm?.area).toBe(true)
    expect(alarm?.distanceKm ?? 999).toBeLessThan(120)
    // judged by the centre alone -- what the web did before -- it is silent
    const byCentre = concerns(
      { ...area, bbox: null },
      PARIS.lat,
      PARIS.lon,
      ALARM_MAX_AGE_S,
      Date.now(),
    )
    expect(byCentre).toBeNull()
  })

  it('a box we cannot read does not stop the point from being judged', () => {
    for (const bad of [null, [], [1, 2, 3], [0, 95, 1, 96], ['a', 1, 2, 3]]) {
      expect(readBbox(bad)).toBeNull()
    }
    const event = makeEvent({ lat: 35.7, lon: 139.7, bbox: [1, 2, 3] as never })
    expect(eventDistanceKm(event, TOKYO.lat, TOKYO.lon)).toBeLessThan(10)
  })
})

// ---------------------------------------------------------------- rule 4
describe('rule 4: an alert with no geometry at all, matched by country', () => {
  const national = (overrides: Partial<SosEvent> = {}) =>
    makeEvent({
      id: 'meteoalarm:fr-flood',
      kind: 'flood',
      severity: 'severe',
      ongoing: true,
      lat: null,
      lon: null,
      country_code: 'FR',
      ...overrides,
    })

  const judge = (event: SosEvent, place: { countries?: string[] | null; countryWide?: boolean }) =>
    concerns(event, PARIS.lat, PARIS.lon, ALARM_MAX_AGE_S, Date.now(), undefined, place)

  it('alarms when the place asked for it, in the right country, at severe', () => {
    const alarm = judge(national(), { countries: ['FR'], countryWide: true })
    expect(alarm).not.toBeNull()
    expect(alarm?.countryWide).toBe(true)
    expect(alarm?.distanceKm).toBeNull()
  })

  it('stays silent by default: the switch is off until the reader asks', () => {
    expect(judge(national(), { countries: ['FR'] })).toBeNull()
  })

  it('refuses below severe, whatever the switch says', () => {
    expect(judge(national({ severity: 'moderate' }), { countries: ['FR'], countryWide: true })).toBeNull()
  })

  it('refuses another country, and refuses while the country is UNKNOWN', () => {
    expect(judge(national({ country_code: 'ES' }), { countries: ['FR'], countryWide: true })).toBeNull()
    // null is "the table has not loaded yet", not "no country": neither
    // alarms, but only one of them is an answer
    expect(judge(national(), { countries: null, countryWide: true })).toBeNull()
    expect(judge(national({ country_code: null }), { countries: ['FR'], countryWide: true })).toBeNull()
  })

  it('a placed event is never decided by country', () => {
    const placed = national({ lat: -33, lon: 151, country_code: 'FR' })
    expect(judge(placed, { countries: ['FR'], countryWide: true })).toBeNull()
  })
})

// ---------------------------------------------------------------- rule 8
describe('rule 8: the first read is history', () => {
  const running = (id: string) =>
    makeEvent({
      id,
      kind: 'flood',
      severity: 'extreme',
      ongoing: true,
      lat: 35.7,
      lon: 139.7,
      time: new Date(Date.now() - 6 * 3600_000).toISOString(),
    })

  it('arming a place in a region full of running warnings delivers no burst', () => {
    useStore.setState({ events: [running('a'), running('b'), running('c')] })
    useStore.getState().setWatch({ ...TOKYO, name: 'Tokyo' })
    const { alarmed } = useStore.getState()
    expect([...alarmed.keys()].sort()).toEqual(['a', 'b', 'c'])
    // remembered at their rank, so an escalation still rings later
    expect(alarmed.get('a')).toBe(4)
  })

  it('an UPDATE the server calls escalated rings however old the event is', async () => {
    const twoHoursOld = makeEvent({
      id: 'usgs:q1',
      severity: 'extreme',
      magnitude: 7.1,
      lat: 35.6,
      lon: 139.6,
      ongoing: false,
      time: new Date(Date.now() - 2 * 3600_000).toISOString(),
    })
    useStore.setState({
      watch: { ...TOKYO, name: 'Tokyo' },
      received: true,
      snapshotRemaining: 0,
      baselined: true,
    })
    // outside the hour and not ongoing: silence, as the recency rule says
    const tick = clock()
    const { rerender } = renderHook(({ events }) => useWatchAlarms(events, tick()), {
      initialProps: { events: [twoHoursOld] },
    })
    await flush()
    expect(shown).toHaveLength(0)
    // ... until the server says this very id just escalated (M5.9 -> M7.1)
    act(() => {
      useStore.setState({ fresh: new Set(['usgs:q1']) })
    })
    rerender({ events: [twoHoursOld] })
    await flush()
    expect(shown.map((n) => n.tag)).toEqual(['usgs:q1'])
  })

  it('what arrives AFTER the first read still rings', async () => {
    useStore.setState({ events: [running('a')] })
    useStore.getState().setWatch({ ...TOKYO, name: 'Tokyo' })
    useStore.setState({ received: true, snapshotRemaining: 0 })
    renderHook(() => useWatchAlarms([running('a'), running('new')], Date.now()))
    await flush()
    expect(shown.map((n) => n.tag)).toEqual(['new'])
  })

  it('turning the no-area alerts ON is a first read of its own', () => {
    const national = makeEvent({
      id: 'meteoalarm:fr-flood',
      kind: 'flood',
      severity: 'severe',
      ongoing: true,
      lat: null,
      lon: null,
      country_code: 'FR',
    })
    useStore.setState({ events: [national], baselined: true });
    useStore.getState().setWatch({ lat: 48.86, lon: 2.35, name: 'Paris' })
    expect(useStore.getState().alarmed.has('meteoalarm:fr-flood')).toBe(true)
    // ... and the switch itself re-reads, so a warning already in force
    // when it is thrown does not ring
    useStore.getState().forgetAlarmed(['meteoalarm:fr-flood'])
    useStore.getState().setWatch({ lat: 48.86, lon: 2.35, name: 'Paris', countryWide: true })
    expect(useStore.getState().alarmed.has('meteoalarm:fr-flood')).toBe(true)
  })

  it('the first COMPLETE snapshot of the session is history too', () => {
    useStore.setState({ watch: { ...TOKYO, name: 'Tokyo' } })
    useStore.getState().ingest({
      type: 'snapshot',
      server_time: new Date().toISOString(),
      events: [running('a'), running('b')],
      stats: makeStats(),
      sources: [],
    })
    expect(useStore.getState().baselined).toBe(true)
    expect([...useStore.getState().alarmed.keys()].sort()).toEqual(['a', 'b'])
  })

  it('a CHUNKED snapshot is history only once its last chunk has landed', () => {
    useStore.setState({ watch: { ...TOKYO, name: 'Tokyo' } })
    const store = useStore.getState()
    store.ingest({
      type: 'snapshot',
      server_time: new Date().toISOString(),
      events: [running('a')],
      stats: makeStats(),
      sources: [],
      more: 1,
    })
    expect(useStore.getState().baselined).toBe(false)
    expect(useStore.getState().alarmed.size).toBe(0)
    store.ingest({
      type: 'snapshot_more',
      server_time: new Date().toISOString(),
      events: [running('b')],
      remaining: 0,
    })
    expect([...useStore.getState().alarmed.keys()].sort()).toEqual(['a', 'b'])
  })
})

// ---------------------------------------------------------------- rule 9
describe('rule 9: twelve an hour, then a digest -- never silence', () => {
  const quake = (id: string, severity: SosEvent['severity'] = 'severe') =>
    makeEvent({
      id,
      severity,
      magnitude: 6,
      lat: 35.6,
      lon: 139.6,
      time: new Date(Date.now() - 60_000).toISOString(),
    })

  it('fifteen at once: twelve rung, three coalesced into one digest', async () => {
    useStore.setState({
      watch: { ...TOKYO, name: 'Tokyo' },
      received: true,
      snapshotRemaining: 0,
      baselined: true,
    })
    const events = Array.from({ length: 15 }, (_, i) => quake(`q${i}`))
    renderHook(() => useWatchAlarms(events, Date.now()))
    await flush()
    expect(shown).toHaveLength(13)
    expect(shown.filter((n) => n.tag === 'sosforge-digest')).toHaveLength(1)
    expect(shown.at(-1)?.body).toContain('3')
    // the budget is spent: the hour's log holds thirteen handed over
    expect(useStore.getState().notifyLog).toHaveLength(13)
  })

  it('an extreme is never held back by the budget', async () => {
    useStore.setState({
      watch: { ...TOKYO, name: 'Tokyo' },
      received: true,
      snapshotRemaining: 0,
      baselined: true,
      // the hour is already spent
      notifyLog: Array.from({ length: 12 }, () => Date.now()),
    })
    renderHook(() =>
      useWatchAlarms([quake('severe-one'), quake('extreme-one', 'extreme')], Date.now()),
    )
    await flush()
    const tags = shown.map((n) => n.tag)
    expect(tags).toContain('extreme-one')
    expect(tags).not.toContain('severe-one')
    expect(tags).toContain('sosforge-digest')
  })
})

// --------------------------------------------------------------- rule 11
describe('rule 11: a retired id never alarms again', () => {
  const tsunamiForecast = () =>
    makeEvent({
      id: 'jma:tsunami-forecast',
      kind: 'tsunami',
      severity: 'moderate',
      tsunami: true,
      ongoing: true,
      lat: 35.5,
      lon: 139.8,
    })

  it('a purge closes the notification, retires the id, and the re-add is silent', async () => {
    useStore.setState({
      watch: { ...TOKYO, name: 'Tokyo' },
      received: true,
      snapshotRemaining: 0,
      baselined: true,
    })
    const tick = clock()
    const { rerender } = renderHook(({ events }) => useWatchAlarms(events, tick()), {
      initialProps: { events: [tsunamiForecast()] },
    })
    await flush()
    expect(shown.map((n) => n.tag)).toEqual(['jma:tsunami-forecast'])

    // the sweep purges it ...
    act(() => {
      useStore.getState().ingest({
        type: 'purge',
        ids: ['jma:tsunami-forecast'],
        reason: 'stale',
      })
    })
    await flush()
    expect(closed).toContain('jma:tsunami-forecast')
    expect(useStore.getState().retired.has('jma:tsunami-forecast')).toBe(true)

    // ... and the next poll puts it straight back. It must not ring again:
    // purged and re-added every five minutes is the measured JMA pattern.
    rerender({ events: [tsunamiForecast()] })
    await flush()
    expect(shown).toHaveLength(1)
  })

  it('the retired set survives a reload', () => {
    useStore.getState().ingest({ type: 'purge', ids: ['x', 'y'], reason: 'lifted' })
    expect(JSON.parse(localStorage.getItem('sosforge.retired') ?? '[]')).toEqual(['x', 'y'])
  })
})

// --------------------------------------------------------------- rule 12
describe('rule 12: the alarm memory holds 2000 and evicts the OLDEST EVENT', () => {
  it('a running alert is not pushed out by six days of quakes', () => {
    const now = Date.now()
    // the quakes span the last six days, oldest first
    const spread = (i: number) => now - 6 * 86_400_000 + i * 60_000
    useStore.getState().markAlarmed([
      // an alert still in force, remembered as CURRENT (see baselineTime)
      { id: 'heatwave', rank: 4, at: now },
      ...Array.from({ length: 2000 }, (_, i) => ({ id: `q${i}`, rank: 3, at: spread(i) })),
    ])
    const { alarmed } = useStore.getState()
    expect(alarmed.size).toBe(2000)
    expect(alarmed.has('heatwave')).toBe(true)
    // the oldest quake went first, the newest stayed
    expect(alarmed.has('q0')).toBe(false)
    expect(alarmed.has('q1999')).toBe(true)
  })

  it('prunes a memory older than seven days, cap or no cap', () => {
    const now = Date.now()
    useStore.getState().markAlarmed([
      { id: 'last-year', rank: 4, at: now - 400 * 86_400_000 },
      { id: 'six-days', rank: 4, at: now - 6 * 86_400_000 },
    ])
    expect(useStore.getState().alarmed.has('last-year')).toBe(false)
    expect(useStore.getState().alarmed.has('six-days')).toBe(true)
  })

  it('a memory saved before the time was kept is taken as CURRENT, not as ancient', async () => {
    localStorage.setItem('sosforge.alarmed', JSON.stringify([['usgs:q1', 3]]))
    vi.resetModules()
    const fresh = await import('../store')
    expect(fresh.useStore.getState().alarmed.get('usgs:q1')).toBe(3)
    expect(fresh.useStore.getState().alarmedAt.get('usgs:q1')).toBeGreaterThan(
      Date.now() - 10_000,
    )
  })
})

// ------------------------------------------------- the notification itself
describe('the notification says it in the reader\'s language', () => {
  it('the body goes through the dictionary, like the title', () => {
    // `t` reads the CURRENT language out of the store, so the two readings
    // are taken with the store set to each language in turn.
    useStore.getState().setLang('en')
    const t = useStore.getState().t
    const english = (alarm: Parameters<typeof alarmText>[1]) => alarmText(t, alarm)
    useStore.getState().setLang('fr')
    const frT = useStore.getState().t
    const alarm = concerns(
      makeEvent({
        kind: 'earthquake',
        severity: 'severe',
        magnitude: 6,
        place: 'Honshu',
        lat: 35.6,
        lon: 139.6,
        time: new Date(Date.now() - 60_000).toISOString(),
      }),
      TOKYO.lat,
      TOKYO.lon,
      ALARM_MAX_AGE_S,
      Date.now(),
    )
    expect(alarm).not.toBeNull()
    expect(alarmText(frT, alarm!)).toContain('à ')
    expect(alarmText(frT, alarm!)).not.toContain('away')
    useStore.getState().setLang('en')
    expect(english(alarm!)).toContain('away')
  })

  it('an area says it is the AREA that is that far, and a country-wide one says no area', () => {
    const t = useStore.getState().t
    const area = concerns(
      makeEvent({
        kind: 'storm',
        severity: 'severe',
        ongoing: true,
        lat: 53,
        lon: 1,
        bbox: [-1, 49.5, 3, 53],
        magnitude: null,
        place: 'Southern North Sea',
      }),
      PARIS.lat,
      PARIS.lon,
      ALARM_MAX_AGE_S,
      Date.now(),
    )
    expect(alarmText(t, area!)).toContain('from its area')

    const wide = concerns(
      makeEvent({
        kind: 'flood',
        severity: 'severe',
        ongoing: true,
        lat: null,
        lon: null,
        magnitude: null,
        country_code: 'FR',
        place: 'France',
      }),
      PARIS.lat,
      PARIS.lon,
      ALARM_MAX_AGE_S,
      Date.now(),
      undefined,
      { countries: ['FR'], countryWide: true },
    )
    expect(alarmText(t, wide!)).toContain('no exact area')
  })
})

describe('a notification the system REFUSES is not remembered as rung', () => {
  const quake = () =>
    makeEvent({
      id: 'usgs:q1',
      severity: 'severe',
      magnitude: 6,
      lat: 35.6,
      lon: 139.6,
      time: new Date(Date.now() - 60_000).toISOString(),
    })

  it('is forgotten and counted, and rings once the permission comes back', async () => {
    permission = 'denied'
    useStore.setState({
      watch: { ...TOKYO, name: 'Tokyo' },
      received: true,
      snapshotRemaining: 0,
      baselined: true,
    })
    const tick = clock()
    const { rerender } = renderHook(({ events }) => useWatchAlarms(events, tick()), {
      initialProps: { events: [quake()] },
    })
    await flush()
    expect(shown).toHaveLength(0)
    // the event stays marked, so the sound and the list announce it ONCE
    expect(useStore.getState().alarmed.has('usgs:q1')).toBe(true)
    expect(useStore.getState().refusedIds.has('usgs:q1')).toBe(true)

    // ... and the count does not climb by one a second while it is denied
    rerender({ events: [quake()] })
    await flush()
    expect(useStore.getState().refusedIds.size).toBe(1)

    // the permission comes back: forgotten, and rung on the next pass
    permission = 'granted'
    rerender({ events: [quake()] })
    await flush()
    rerender({ events: [quake()] })
    await flush()
    expect(shown.map((n) => n.tag)).toEqual(['usgs:q1'])
    expect(useStore.getState().refusedIds.size).toBe(0)
  })
})
