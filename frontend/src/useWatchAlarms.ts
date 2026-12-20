import { useEffect, useMemo } from 'react'
import {
  ALARM_MAX_AGE_S,
  COUNTRY_WIDE_DEFAULT,
  alarmText,
  alarmsFor,
  rankOf,
  type Alarm,
} from './alarm'
import { eventUrl } from './deeplink'
import { kindLabel } from './format'
import { closeNotification, showNotification } from './notify'
import { ALARM_RATE_PER_HOUR, SEVERITY_RANK, baselineTime, playAlert, recentAlarms, useStore } from './store'
import { useCountries } from './useCountries'
import type { SosEvent } from './types'

const NONE: Alarm[] = []

/** The tag of the digest notification: ONE in the tray, replaced rather than
 * stacked, so a rate-limited burst reads as one line and not as a second
 * burst. */
const DIGEST_TAG = 'sosforge-digest'

export { rankOf }

/** The watch ALARM, mounted once at the top of the app.
 *
 * It used to live inside the watch panel, which on a phone sits in the filter
 * sheet -- collapsed by default. With the sheet closed the panel was not
 * mounted, so an M6 forty kilometres away rang nothing at all on the device
 * people carry. And each opening of the sheet remounted the panel with an
 * empty memory, so the whole last hour rang again. The alarm now runs
 * whatever is on screen, and what it already rang for lives in the store
 * (`alarmed`, persisted), not in a component.
 *
 * Returns the current alarms so the caller can show them; it never derives
 * them inside a `useStore` selector (lesson 1).
 */
export function useWatchAlarms(events: SosEvent[], now: number): Alarm[] {
  const watch = useStore((s) => s.watch)
  const soundOn = useStore((s) => s.soundOn)
  const t = useStore((s) => s.t)

  // Which countries the watched place is in or next to, found IN THE PAGE
  // (countries.ts: point-in-polygon on Natural Earth, no geocoding call, the
  // position never leaves the device). Rule 4 is the only thing here that
  // needs it, and the table is a 700 KB lazy chunk -- so it is asked for
  // only when this place has actually switched rule 4 on. Null means NOT
  // KNOWN YET (still loading) and matches nothing, which is the safe way
  // round: an alarm withheld for a second, never one invented.
  const countryWide = watch?.countryWide ?? COUNTRY_WIDE_DEFAULT
  const center = useMemo(
    () => (watch && countryWide ? { lat: watch.lat, lon: watch.lon } : null),
    [watch, countryWide],
  )
  const countries = useCountries(center)

  // What the SERVER flagged breaking or escalated on the wire. A stable
  // slice of the store, never a derived object (lesson 1).
  const breaking = useStore((s) => s.fresh)

  const place = useMemo(
    () => ({ countries, countryWide, breaking }),
    [countries, countryWide, breaking],
  )

  const alarms = useMemo(
    () =>
      watch
        ? alarmsFor(events, watch.lat, watch.lon, ALARM_MAX_AGE_S, now, watch.kinds, place)
        : NONE,
    [events, watch, now, place],
  )

  useEffect(() => {
    if (!watch || alarms.length === 0) return
    const { alarmed, retired, markAlarmed } = useStore.getState()
    // An event rings when it is new, or when it ESCALATED past the highest
    // rank already rung. A rank unknown (an old saved memory) is recorded
    // without ringing: it rang before, at a rank we did not keep.
    const silent: { id: string; rank: number; at: number }[] = []
    const fresh = alarms.filter((alarm) => {
      // Rule 11: the server purged this id once. It never alarms again,
      // whatever the source does with it afterwards.
      if (retired.has(alarm.event.id)) return false
      const rank = rankOf(alarm.event)
      const before = alarmed.get(alarm.event.id)
      if (before === undefined) return true
      if (before === null) {
        silent.push({ id: alarm.event.id, rank, at: baselineTime(alarm.event, now) })
        return false
      }
      return rank > before
    })
    if (silent.length) markAlarmed(silent)
    if (fresh.length === 0) return
    // remembered BEFORE anything is shown: a notification that throws must
    // not leave the event free to ring again on the next second. A system
    // that REFUSES it is a different matter, and is undone below.
    markAlarmed(
      fresh.map((alarm) => ({
        id: alarm.event.id,
        rank: rankOf(alarm.event),
        at: baselineTime(alarm.event, now),
      })),
    )

    if (soundOn) {
      // one sound for the batch, at the pitch of the worst: five beeps for
      // five alerts read as five separate emergencies
      const worst = fresh.reduce((a, b) =>
        SEVERITY_RANK[b.event.severity] > SEVERITY_RANK[a.event.severity] ? b : a,
      )
      playAlert(worst.event.severity)
    }

    // ------------------------------------------------------------- rule 9
    // At most ALARM_RATE_PER_HOUR alarms in a rolling hour. Past it the rest
    // are COALESCED into one digest -- "4 more alerts near Lyon" -- never
    // dropped in silence, and an `extreme` is never coalesced: the budget
    // exists to protect attention, not to ration the one rank that means
    // people die.
    const at = Date.now()
    const spent = recentAlarms(useStore.getState().notifyLog, at).length
    let budget = Math.max(0, ALARM_RATE_PER_HOUR - spent)
    const held: Alarm[] = []
    const ringing: Alarm[] = []
    for (const alarm of fresh) {
      if (budget > 0 || alarm.event.severity === 'extreme') {
        ringing.push(alarm)
        budget -= 1
      } else {
        held.push(alarm)
      }
    }

    void (async () => {
      let shown = 0
      const refused: string[] = []
      for (const alarm of ringing) {
        const ok = await showNotification(`${kindLabel(t, alarm.event.kind)} -- ${watch.name}`, {
          body: alarmText(t, alarm),
          tag: alarm.event.id,
          url: eventUrl(alarm.event.id),
          // an escalation replaces the notification already in the tray: it
          // must alert again, not be swapped in silently
          renotify: true,
        })
        if (ok) shown += 1
        // The system refused it -- a permission revoked between two events,
        // or never granted. Discarding this answer, as this hook used to,
        // left the event remembered as announced and it never rang again:
        // the one failure this product may not have.
        //
        // The event stays marked, so the sound and the watch list still
        // announce it ONCE rather than once a second. What is remembered
        // instead is the id, which the panel counts and which the retry
        // below hands back the moment notifications are allowed.
        else refused.push(alarm.event.id)
      }
      if (held.length > 0) {
        const ok = await showNotification(t('alarm.digest.title', { place: watch.name }), {
          body: t('alarm.digest', { n: held.length, place: watch.name }),
          tag: DIGEST_TAG,
          renotify: true,
        })
        if (ok) shown += 1
        else refused.push(...held.map((alarm) => alarm.event.id))
      }
      const store = useStore.getState()
      if (shown > 0) store.recordAlarms(shown, at)
      for (const id of refused) store.recordRefusal(id)
    })()
  }, [alarms, watch, soundOn, t, now])

  // Notifications allowed again: what the browser refused is forgotten, so
  // the next pass rings it. Read from the browser rather than from a
  // `permissionchange` listener, which Safari does not fire -- and the
  // alarm already runs on the one-second tick, so this costs one property
  // read a second and nothing else.
  useEffect(() => {
    if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return
    if (useStore.getState().refusedIds.size === 0) return
    useStore.getState().retryRefused()
  }, [now])

  // What rang and no longer concerns the place leaves the tray: purged
  // (cancelled, lifted, expired), or moved out of reach, or downgraded below
  // what alarms. NOT when it merely ages: an hour-old quake's notification
  // may be the one the reader has not seen yet. Judged only on a complete
  // picture -- before the snapshot is whole, "not in the list" means "not
  // received yet", and closing then would empty the tray at every reload.
  // And it is FORGOTTEN with its notification: back in reach (a revision
  // M6.0 -> M5.9 -> M6.0, a kind unticked and ticked again) it rings again,
  // instead of staying silent with nothing left in the tray (review of PR #5).
  // A PURGED id is forgotten here too, but it is also retired (rule 11), and
  // the retired set is what keeps it from ringing a second time.
  const complete = useStore((s) => s.received && s.snapshotRemaining === 0)
  useEffect(() => {
    if (!watch || !complete) return
    const reach = new Set(
      alarmsFor(
        events,
        watch.lat,
        watch.lon,
        Number.POSITIVE_INFINITY,
        Date.now(),
        watch.kinds,
        // The widest reading of "still in reach": an event held back only by
        // the country-wide switch has not gone anywhere, and closing its
        // notification because the switch is off would be a lie about the
        // alert, not about the setting.
        { countries, countryWide: true },
      ).map((alarm) => alarm.event.id),
    )
    const gone = [...useStore.getState().alarmed.keys()].filter((id) => !reach.has(id))
    for (const id of gone) void closeNotification(id)
    useStore.getState().forgetAlarmed(gone)
  }, [events, watch, complete, countries])

  return alarms
}
