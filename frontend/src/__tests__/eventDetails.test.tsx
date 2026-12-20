/** "Il nous manque beaucoup d'infos, points de data" (owner, round 3).
 *
 * The sources publish a great deal the panel used to drop: GDACS population
 * exposure, the NWS impact tags, the aftershock probability table, ash plume
 * height, NHC central pressure, the CAP ranks verbatim, the PAGER level.
 * The server routes them into one `details` field; this is the panel reading
 * it, and the rule that governs the reading: TOLERANTLY. An older server
 * sends none of it, a newer one sends keys this build has never heard of,
 * and neither may throw or render an empty shell.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LivePanel } from '../components/LivePanel'
import { WatchPanel } from '../components/WatchPanel'
import { useStore } from '../store'
import { NOW, makeEvent, resetStore } from './helpers'
import type { EventDetails, SosEvent } from '../types'

beforeEach(() => {
  resetStore()
  useStore.getState().setLang('en')
  // the nearby request is not what this file is about: it never answers
  vi.stubGlobal('fetch', () => new Promise(() => undefined))
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const withDetails = (details: EventDetails | null | undefined): SosEvent =>
  makeEvent({ id: 'usgs:q1', lat: 35.6, lon: 139.7, details })

describe('the detail view shows what already arrives', () => {
  it('renders the impact tags a warning carries', () => {
    render(
      <LivePanel
        event={withDetails({
          impact: [
            { key: 'max_wind_gust', label: 'Max wind gust', value: 70, unit: 'mph' },
            { key: 'tornado_detection', label: 'Tornado', value: 'RADAR INDICATED' },
          ],
        })}
        now={NOW}
      />,
    )
    expect(screen.getByText('More data')).toBeInTheDocument()
    expect(screen.getByText('Max wind gust')).toBeInTheDocument()
    expect(screen.getByText('70 mph')).toBeInTheDocument()
    expect(screen.getByText('RADAR INDICATED')).toBeInTheDocument()
  })

  it('opens on the first group and keeps the rest behind "Show more"', () => {
    render(
      <LivePanel
        event={withDetails({
          pager: 'orange',
          exposure: [{ key: 'mmi_7', label: 'Strong shaking', value: '1.2M people' }],
          cap: [{ key: 'urgency', label: 'Urgency', value: 'Immediate' }],
        })}
        now={NOW}
      />,
    )
    // the headline group is open: the PAGER level is the first thing said
    expect(screen.getByText('PAGER alert level')).toBeInTheDocument()
    // the rest waits: a card that scrolls past the instruction has buried it
    expect(screen.queryByText('Strong shaking')).toBeNull()
    const more = screen.getAllByRole('button', { name: 'Show more' })
    expect(more.length).toBeGreaterThan(0)
  })

  it('prints a probability with the window it is about, as a percentage', () => {
    render(
      <LivePanel
        event={withDetails({
          aftershocks: [{ magnitude: 5, probability: 0.27, window: '1 week' }],
        })}
        now={NOW}
      />,
    )
    // the only group is the aftershock table, so it is behind Show more
    fireEvent.click(screen.getAllByRole('button', { name: 'Show more' })[0])
    expect(screen.getByText('M5.0 or above: 27% over 1 week')).toBeInTheDocument()
  })

  it('renders NOTHING at all for an older server, and never throws', () => {
    for (const details of [undefined, null, {} as EventDetails]) {
      const { unmount } = render(<LivePanel event={withDetails(details)} now={NOW} />)
      expect(screen.queryByText('More data')).toBeNull()
      unmount()
    }
  })

  it('survives a shape it has never seen: unknown keys, nulls, wrong types', () => {
    const hostile = {
      impact: [
        { key: 'known', label: 'Known', value: 42 },
        { key: 'empty', label: 'Empty', value: null },
        { key: 'blank', label: 'Blank', value: '' },
      ],
      exposure: 'not a list',
      aftershocks: [{ magnitude: null, probability: 'nope' }],
      a_field_from_2027: { deeply: { nested: true } },
    } as unknown as EventDetails
    render(<LivePanel event={withDetails(hostile)} now={NOW} />)
    expect(screen.getByText('42')).toBeInTheDocument()
    // a row with no value is not rendered: an empty row would say "we
    // measured nothing", which is not "nobody published it"
    expect(screen.queryByText('Empty')).toBeNull()
    expect(screen.queryByText('Blank')).toBeNull()
  })

  it('falls back to the server label when the dictionary has no entry', () => {
    render(
      <LivePanel
        event={withDetails({ other: [{ key: 'swell_period_s', label: 'Swell period', value: 14 }] })}
        now={NOW}
      />,
    )
    expect(screen.getByText('Swell period')).toBeInTheDocument()
    expect(screen.queryByText('detail.item.swell_period_s')).toBeNull()
  })
})

describe('the watch panel says what rule 4 does, and what the browser refused', () => {
  it('offers the no-area alerts as an explicit, OFF-by-default choice', () => {
    vi.stubGlobal('Notification', class {
      static permission = 'denied'
    })
    useStore.setState({ watch: { lat: 35.68, lon: 139.69, name: 'Tokyo' } })
    render(<WatchPanel alarms={[]} />)
    const toggle = screen.getByRole('button', { name: /Alerts with no area/ })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText(/regional warnings nobody draws/)).toBeInTheDocument()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(useStore.getState().watch?.countryWide).toBe(true)
  })

  it('says how many the browser refused to show: a silent alarm is never hidden', () => {
    vi.stubGlobal('Notification', class {
      static permission = 'denied'
    })
    useStore.setState({
      watch: { lat: 35.68, lon: 139.69, name: 'Tokyo', kinds: ['earthquake', 'tsunami'] },
      refusedIds: new Set(['a', 'b', 'c']),
      received: true,
      connected: true,
    })
    render(<WatchPanel alarms={[]} />)
    expect(screen.getByText(/3 alert\(s\) your browser refused to show/)).toBeInTheDocument()
  })
})
