/**
 * The feed credits the agencies it reads.
 *
 * Reading these 34 sources is free; twelve of them require attribution in
 * return. Until 2026-12-20 this surface had none: `/api/sources` carried
 * health and nothing else, while the place report and the climate panel each
 * carried a proper "Attribution and licence" block. The feed is the product,
 * so it was the one surface showing no credit at all.
 *
 * What these tests pin down is the part a refactor would quietly lose: that
 * the credit renders, that `commercial` and `note` do NOT (they answer "may we
 * sell this", which is the operator's question, not the reader's), and that a
 * server too old to send the field degrades instead of blanking the panel.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SourcesBar } from '../components/SourcesBar'
import { resetLicences } from '../licences'
import { useStore } from '../store'
import type { SourceHealth, SourceLicence } from '../types'

const now = Date.UTC(2026, 11, 20, 12, 0, 0)

const licence = (extra: Partial<SourceLicence> = {}): SourceLicence => ({
  licence: 'CC BY 4.0',
  credit:
    'Event locations were obtained from the GEOFON program of the GFZ ' +
    'Helmholtz Centre for Geosciences using data from the GEVN partner networks',
  terms_url: 'https://geofon.gfz.de/eqinfo/faq/',
  commercial: 'yes',
  modified: true,
  note: 'GFZ renamed; the old name is a defective attribution.',
  ...extra,
})

const source = (extra: Partial<SourceHealth> = {}): SourceHealth => ({
  name: 'geofon',
  label: 'GEOFON',
  connected: true,
  last_ok: new Date(now - 40_000).toISOString(),
  last_error: null,
  events_seen: 15,
  errors: 0,
  ...extra,
})

const openDetail = (s: SourceHealth) => {
  useStore.setState({ received: true, connected: true, sources: [s] })
  render(<SourcesBar now={now} />)
  fireEvent.click(screen.getByRole('button', { name: new RegExp(s.label ?? s.name) }))
}

const detail = () => document.querySelector('.source-detail')?.textContent ?? ''

describe('the credit an agency asks for is on screen', () => {
  beforeEach(() => {
    useStore.setState({ received: false, connected: false, sources: [] })
    resetLicences()
    vi.unstubAllGlobals()
  })

  it('names the licence and links its terms', () => {
    openDetail(source({ licence: licence() }))
    expect(detail()).toContain('CC BY 4.0')
    const link = document.querySelector('.source-licence a') as HTMLAnchorElement
    expect(link.href).toBe('https://geofon.gfz.de/eqinfo/faq/')
    // a credit link opens away from an emergency feed, and carries no referrer
    expect(link.target).toBe('_blank')
    expect(link.rel).toContain('noopener')
  })

  it('prints the credit verbatim, by the current name of the centre', () => {
    openDetail(source({ licence: licence() }))
    const credit = document.querySelector('.source-credit')?.textContent ?? ''
    expect(credit).toContain('GFZ Helmholtz Centre for Geosciences')
    expect(credit).not.toContain('German Research Centre')
  })

  it('discloses that we reprocessed the data, which CC BY requires', () => {
    openDetail(source({ licence: licence({ modified: true }) }))
    expect(document.querySelector('.source-modified')?.textContent).toMatch(/SOSForge/)
  })

  it('says nothing about reprocessing when we changed nothing', () => {
    openDetail(source({ licence: licence({ modified: false }) }))
    expect(document.querySelector('.source-modified')).toBeNull()
  })

  it('never shows the reader whether we may SELL it', () => {
    openDetail(source({ licence: licence({ commercial: 'no', note: 'resale refused' }) }))
    expect(detail()).not.toMatch(/resale refused/)
    expect(detail()).not.toMatch(/\bno\b.*sell|commercial/i)
  })

  it('a source that requires no credit shows the licence and no credit row', () => {
    openDetail(
      source({
        name: 'nws',
        label: 'NWS',
        licence: licence({ licence: 'US Government work (public domain)', credit: null }),
      }),
    )
    expect(detail()).toContain('US Government work (public domain)')
    expect(document.querySelector('.source-credit')).toBeNull()
  })

  it('an older server that sends no licence still renders the panel', () => {
    openDetail(source({ licence: undefined }))
    expect(document.querySelector('.source-detail')).not.toBeNull()
    expect(document.querySelector('.source-licence')).toBeNull()
  })

  it('null is "we have no idea", not "no credit needed"', () => {
    // The two must not collapse: a source whose terms we never found would
    // otherwise render exactly like one that needs no attribution.
    openDetail(source({ licence: null }))
    expect(document.querySelector('.source-licence')).toBeNull()
  })
})

describe('the table is fetched once, because the tick must not carry it', () => {
  /**
   * The footer's rows come from the websocket tick, which happens every
   * second. ~400 bytes a source times 34 sources is 13 KB/s per connected
   * client on a feed whose whole promise is keeping up, so the credits are
   * fetched once from `/api/licences` instead. This is the half the first
   * deploy got wrong: `/api/sources` carried the licence, the tick did not,
   * and the panel showed nothing on the live site while every test passed.
   */
  beforeEach(() => {
    useStore.setState({ received: false, connected: false, sources: [] })
    resetLicences()
  })
  afterEach(() => vi.unstubAllGlobals())

  it('a source with no licence on its row still gets its credit', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ version: 1, licences: { geofon: licence() } }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    openDetail(source({ licence: undefined }))
    await waitFor(() =>
      expect(document.querySelector('.source-credit')?.textContent).toContain(
        'GFZ Helmholtz Centre for Geosciences',
      ),
    )
    expect(fetchMock).toHaveBeenCalledWith('/api/licences')
  })

  it('a dead table costs the credit, never the panel', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('offline')
      }),
    )
    openDetail(source({ licence: undefined }))
    await new Promise((r) => setTimeout(r, 10))
    expect(document.querySelector('.source-detail')).not.toBeNull()
    expect(document.querySelector('.source-licence')).toBeNull()
  })

  it('a row that already carries one is believed over the table', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({ version: 1, licences: { geofon: licence({ licence: 'FROM THE TABLE' }) } }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      ),
    )
    openDetail(source({ licence: licence({ licence: 'FROM THE ROW' }) }))
    await new Promise((r) => setTimeout(r, 10))
    expect(document.querySelector('.source-licence')?.textContent).toContain('FROM THE ROW')
  })
})
