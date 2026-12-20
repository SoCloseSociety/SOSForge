/** What each source lets us do, and the credit it asks for in return.
 *
 * Fetched ONCE per session from `/api/licences`, not carried on the feed.
 * `/api/sources` serves the same object per source, but the footer's rows come
 * from the websocket tick, and a tick happens every second: ~400 bytes a
 * source times 34 sources would be 13 KB/s per connected client, on a product
 * whose whole promise is keeping up. A credit does not change between two
 * ticks.
 *
 * It is a CREDIT, not an alarm: a failed fetch degrades to showing none, never
 * to blocking anything. The table is cached for an hour behind an ETag, so a
 * reload is a 304.
 */
import { useEffect, useState } from 'react'
import type { SourceLicence } from './types'

export type LicenceMap = Record<string, SourceLicence>

let pending: Promise<LicenceMap> | null = null

/** The table, fetched at most once while it succeeds. A failure clears the
 * cache so the next reader tries again rather than inheriting an empty map
 * for the whole session. */
export function fetchLicences(): Promise<LicenceMap> {
  if (!pending) {
    pending = fetch('/api/licences')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: { licences?: LicenceMap }) => d?.licences ?? {})
      .catch(() => {
        pending = null
        return {}
      })
  }
  return pending
}

/** For tests, and for a reader who switches server. */
export function resetLicences(): void {
  pending = null
}

/** The table, once this component wants it. Returns `{}` until it arrives and
 * if it never does. */
export function useLicences(): LicenceMap {
  const [map, setMap] = useState<LicenceMap>({})
  useEffect(() => {
    let alive = true
    void fetchLicences().then((m) => {
      if (alive) setMap(m)
    })
    return () => {
      alive = false
    }
  }, [])
  return map
}
