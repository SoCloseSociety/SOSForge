import { create } from "zustand";
import type {
  ServerMessage,
  SosEvent,
  SourceHealth,
  Stats,
  Kind,
  Severity,
} from "./types";
import { detectLang, persistLang, translate, type Lang } from "./i18n";
import { closeNotification } from "./notify";
import { ALARM_MAX_AGE_S, alarmsFor, rankOf } from "./alarm";

const MAX_EVENTS = 1000;

/** How long a server-clock sample is kept. In TIME, not in messages: a
 * slow snapshot delivers ~18 chunks and then ~20 queued ticks, and a
 * 30-message window dropped the one good sample (the first chunk) while the
 * queue was still draining -- the clock was still 8 s behind (measured). */
const SKEW_WINDOW_MS = 60_000;

/** The server clock offset, from a message's server_time and its arrival.
 *
 * A message can wait in the socket: on a slow link the snapshot chunks are
 * sent at once and received over twenty seconds, and the ticks emitted
 * meanwhile queue behind them. Each of those, read on its own, said the
 * server clock was up to 20 s late -- the header showed a time 20 s in the
 * past and every "N s ago" was 20 s too young (measured in Chrome, Slow 3G).
 * A transit delay can only make the server look BEHIND, never ahead, so the
 * least delayed recent message is the truest: the offset is the max of the
 * samples of the last minute. A new snapshot (a new connection) starts a new
 * window. The price: if the browser clock jumps forward, the old offset holds
 * for up to a minute. */
function nextSkew(
  samples: [number, number][],
  serverTime: string,
  arrival: number,
  fresh = false,
): { clockSkew: number; skewSamples: [number, number][] } {
  const sample = new Date(serverTime).getTime() - arrival;
  const kept = (fresh ? [] : samples).filter(([at]) => arrival - at <= SKEW_WINDOW_MS);
  const next: [number, number][] = Number.isFinite(sample)
    ? [...kept, [arrival, sample]]
    : kept;
  return {
    clockSkew: next.length ? Math.max(...next.map(([, value]) => value)) : 0,
    skewSamples: next,
  };
}

/** The buffer cap, applied to what is OVER only. The list is sorted by event
 * time, so a plain `slice` dropped the OLDEST first -- which is exactly where
 * a volcano alert open for a month or a tsunami advisory issued this morning
 * sits. They are still in force; the server keeps them in its snapshot, and
 * the client must not quietly cut them on the next quake. Ongoing events are
 * kept whatever their age, and the cap applies to the rest. */
function capEvents(events: SosEvent[]): SosEvent[] {
  if (events.length <= MAX_EVENTS) return events;
  let kept = 0;
  return events.filter((event) => {
    if (event.ongoing) return true;
    kept += 1;
    return kept <= MAX_EVENTS;
  });
}

export interface Filters {
  kinds: Set<Kind>;
  minMagnitude: number;
  /** lowest severity shown; `info` = everything */
  minSeverity: Severity;
  sources: Set<string>;
  /** time window in minutes; 0 = all available history */
  windowMinutes: number;
  /** free-text search: place, title, country */
  query: string;
}

/** The offered windows, in minutes (0 = all available history).
 *
 * Only the values live here: the labels come from i18n (`t('window.15')`,
 * ...). Labels stored alongside would be hardcoded French that would bypass
 * translation the day someone displays them. "Live" (15 min) is the
 * product's real promise: what just happened; the others are for regaining
 * context without leaving the page.
 */
export const WINDOWS: number[] = [15, 60, 360, 1440, 0];

/** The place the user wants to be warned about.
 *
 * `kinds` is what the reader chose to be alarmed for, in step 2 of the watch
 * funnel. ABSENT means "not chosen yet": every kind alarms (the safe default)
 * and the panel asks the question. A watch armed from the search bar arrives
 * without it, and so does one saved before the funnel existed. */
export interface Watch {
  lat: number;
  lon: number;
  name: string;
  kinds?: Kind[];
  /** Alarm for the alerts this place's country carries but that no source
   * draws an area for (rule 4 of spec-alert-rules-round3.md). Absent means
   * the default, which is OFF and measured: see `COUNTRY_WIDE_DEFAULT` in
   * alarm.ts. They are in the FEED either way; this is only about ringing. */
  countryWide?: boolean;
}

/** What the feed and the map show: around the reader, or the whole world. */
export type Scope = "near" | "world" | "place";

/** A place the reader CHOSE (a search result): not their position. Its
 * coordinates come from the geocoder, so keeping them is no privacy matter,
 * and it survives a reload like the watch does. */
export interface Place {
  lat: number;
  lon: number;
  name: string;
  /** the geocoder's own ISO alpha-2 code, when it gave one: a place whose
   * point is at sea keeps its country's alerts (final review of PR #5) */
  country?: string | null;
}

/** Where the location request stands, said in place by the scope bar.
 * `idle`: never asked this visit; `asking`: the browser prompt is up;
 * `locating`: permission given, waiting for a fix; `ok`: we have one; the
 * rest are the honest reasons the world view is showing instead. */
export type LocateState =
  | "idle"
  | "asking"
  | "locating"
  | "ok"
  | "denied"
  | "unavailable"
  | "timeout"
  | "insecure";

/** The reader's position, COARSE: two decimals (about 1 km). Enough to say
 * what is near, not enough to say which house. */
export interface Here {
  lat: number;
  lon: number;
}

interface State {
  events: SosEvent[];
  connected: boolean;
  reconnectIn: number;
  stats: Stats | null;
  sources: SourceHealth[];
  /** connected clients, from the 1 Hz tick; null until the first tick says */
  clients: number | null;
  /** has a snapshot arrived on this page yet? Until it has, every count is
   * UNKNOWN, not zero: "0 tsunami alerts" before the feed has spoken would be
   * a statement about data we do not have (owner: nothing may be fake). */
  received: boolean;
  /** browser clock -> server clock offset, in ms */
  clockSkew: number;
  /** [arrival, server_time - arrival] of the last minute; `clockSkew` is
   * the max of their values */
  skewSamples: [number, number][];
  lastMessageAt: number;
  selected: string | null;
  soundOn: boolean;
  lang: Lang;
  filters: Filters;
  fresh: Set<string>;
  /** area the map should fly to (search result) */
  focus: { lat: number; lon: number; zoom: number; name: string } | null;
  /** the place the user wants to be warned about. Wave arrival is computed
   * against this point, so it is opt-in and never guessed silently. */
  watch: Watch | null;
  /** ids of the events that already raised a watch alarm for this place.
   * In the store, and persisted, because the component that used to keep it
   * (the watch panel) mounts and unmounts with the phone filter sheet: every
   * opening forgot it and the whole last hour alarmed again. */
  alarmed: Map<string, number | null>;
  /** the EVENT time each alarmed id was remembered at: what the 2000-entry
   * cap evicts by (rule 12), so a still-running alert is not pushed out by
   * a week of quakes and rung again. */
  alarmedAt: Map<string, number>;
  /** ids the server PURGED. A retired id never alarms again, even when its
   * source re-lists it (rule 11). */
  retired: Set<string>;
  /** when each alarm of the rolling hour was handed to the system (rule 9) */
  notifyLog: number[];
  /** The events the system REFUSED to announce -- a permission revoked
   * between two events, or never granted. Counted and said in place in the
   * watch panel: a silent alarm is the one failure this product may not
   * hide, and Android counts these in its own settings too.
   *
   * Kept as a SET of ids, not as a tally, for two reasons: the alarm runs
   * once a second, so a tally would climb by one a second for as long as
   * the permission is denied; and the ids are what lets the alarm offer
   * them again the moment notifications are allowed. Not persisted -- a new
   * page asks the browser itself. */
  refusedIds: Set<string>;
  /** has the first COMPLETE snapshot of this page session been absorbed as
   * history yet (rule 8)? Until it has, what is already running alarms for
   * nothing: it was running before the reader arrived. */
  baselined: boolean;
  /** snapshot events still on their way (`snapshot.more`, then each chunk's
   * `remaining`). While above zero, nothing on screen may claim the picture
   * is complete: no "no event", no final count. */
  snapshotRemaining: number;
  /** what the reader wants to see; `near` falls back to the world view by
   * itself when there is no position (see `effectiveScope`) */
  scope: Scope;
  here: Here | null;
  /** the chosen place the "place" scope centres on */
  place: Place | null;
  locate: LocateState;
  /** bumped when the reader ASKS for Near me: an explicit ask may show the
   * browser prompt again, where an automatic one never shows it twice */
  locateRequest: number;

  ingest: (message: ServerMessage) => void;
  setConnected: (value: boolean) => void;
  select: (id: string | null) => void;
  toggleSound: () => void;
  toggleKind: (kind: Kind) => void;
  setMinMagnitude: (value: number) => void;
  setWindow: (minutes: number) => void;
  setQuery: (query: string) => void;
  setFocus: (focus: State["focus"]) => void;
  setMinSeverity: (severity: Severity) => void;
  /** every kind back on */
  resetKinds: () => void;
  setScope: (scope: Scope) => void;
  /** a place picked from the search: the feed scopes to it, like Near me;
   * null goes back to Near me */
  setPlace: (place: Place | null) => void;
  setHere: (here: Here | null) => void;
  setLocate: (state: LocateState) => void;
  /** the reader pressed "Near me": switch, and ask for the position now */
  requestNearMe: () => void;
  setWatch: (watch: State["watch"]) => void;
  /** remember what rang, at which rank (the highest wins). `at` is the
   * event time the eviction order reads (rule 12); absent, now. */
  markAlarmed: (rung: { id: string; rank: number; at?: number }[]) => void;
  /** No longer concerns the watched place: forgotten, so it rings again if
   * it comes back in reach. */
  forgetAlarmed: (ids: string[]) => void;
  /** Record that N alarms were handed to the system just now (rule 9). */
  recordAlarms: (count: number, now?: number) => void;
  /** The system refused to announce this event: remembered once, however
   * many times the alarm tries. */
  recordRefusal: (id: string) => void;
  /** Notifications are allowed again: everything the browser refused is
   * forgotten, so it rings on the next pass. */
  retryRefused: () => void;
  /** Rule 8: absorb what is already running as HISTORY -- remembered at its
   * current rank, rung for nothing. Called when a place is newly armed and
   * when the first complete snapshot of the session lands. */
  baseline: (watch: Watch | null, events: SosEvent[], now?: number) => void;
  setLang: (lang: Lang) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
}

const ALL_KINDS: Kind[] = [
  "earthquake",
  "tsunami",
  "volcano",
  "cyclone",
  "flood",
  "wildfire",
  "storm",
  "heat",
  "drought",
  "landslide",
  "avalanche",
  "space_weather",
  "other",
];

const SEVERITY_RANK: Record<Severity, number> = {
  info: 0,
  minor: 1,
  moderate: 2,
  severe: 3,
  extreme: 4,
};

/** A synthesized beep: no audio file to bundle, and the pitch rises with
 * severity. The browser requires a user gesture before playing sound, hence
 * the explicit enable button in the header. */
let audioContext: AudioContext | null = null;

export function playAlert(severity: Severity) {
  try {
    audioContext ||= new AudioContext();
    if (audioContext.state === "suspended") void audioContext.resume();
    const now = audioContext.currentTime;
    const gain = audioContext.createGain();
    gain.connect(audioContext.destination);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(
      severity === "extreme" ? 0.25 : 0.12,
      now + 0.02,
    );
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.9);

    const beeps = severity === "extreme" ? 3 : 1;
    for (let i = 0; i < beeps; i += 1) {
      const osc = audioContext.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(
        severity === "extreme" ? 880 : 587,
        now + i * 0.22,
      );
      osc.connect(gain);
      osc.start(now + i * 0.22);
      osc.stop(now + i * 0.22 + 0.18);
    }
  } catch {
    /* no sound available: not a reason to break the feed */
  }
}

const FILTERS_KEY = "sosforge.filters";
const WATCH_KEY = "sosforge.watch";

/** The watched place survives a reload: an alert you have to re-arm on every
 * visit is an alert you will not have when it matters. */
function loadWatch(): Watch | null {
  try {
    const raw = localStorage.getItem(WATCH_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    if (typeof saved?.lat !== "number" || typeof saved?.lon !== "number")
      return null;
    const watch: Watch = {
      lat: saved.lat,
      lon: saved.lon,
      name: String(saved.name ?? ""),
    };
    // Only kinds this build knows: a hand-edited or future value must not
    // smuggle an unknown kind into the alarm filter.
    if (Array.isArray(saved.kinds)) {
      watch.kinds = saved.kinds.filter((k: unknown): k is Kind =>
        ALL_KINDS.includes(k as Kind),
      );
    }
    if (typeof saved.countryWide === "boolean") watch.countryWide = saved.countryWide;
    return watch;
  } catch {
    return null;
  }
}

function saveWatch(watch: Watch | null): void {
  try {
    if (watch) localStorage.setItem(WATCH_KEY, JSON.stringify(watch));
    else localStorage.removeItem(WATCH_KEY);
  } catch {
    /* private mode: it just will not persist */
  }
}

const ALARMED_KEY = "sosforge.alarmed";
/** Rule 12 of spec-alert-rules-round3.md. 500 was not enough: a heat wave
 * running for days rang once, and 500 newer insertions later its id had
 * fallen out of the window and it rang again. */
const ALARMED_MAX = 2000;

/** Ids the server PURGED, which must never alarm again (rule 11).
 *
 * A purge used to forget the id entirely, so a source that re-lists its
 * event produced one "Ended" follow-up AND one fresh "take cover" per
 * cycle. CLAUDE.md records the pattern for JMA tsunami: two forecasts
 * "purged by every sweep and put back by the next poll ... announced to
 * every open tab as new events every five minutes". */
const RETIRED_KEY = "sosforge.retired";
const RETIRED_MAX = 2000;

/** Rule 12's prune. An alarm memory older than this is dropped whatever the
 * cap says. The trade is named: an alert in force for more than a week (a
 * volcano level, a drought) can announce itself once more after it, which
 * is a far smaller defect than the 500-entry cap it replaces -- and it is
 * the figure the other three surfaces prune on. */
const PRUNE_MS = 7 * 86_400_000;

/** When each notification was handed to the system, for the rolling-hour
 * rate limit (rule 9). Persisted: a reload is not a fresh hour. */
const NOTIFY_LOG_KEY = "sosforge.notifylog";
/** At most this many alarms per rolling hour. Beyond it they are COALESCED
 * into one digest, never dropped silently -- and an `extreme` is never
 * coalesced. */
export const ALARM_RATE_PER_HOUR = 12;
const RATE_WINDOW_MS = 3_600_000;

/** What already rang, and at which RANK, survives a reload too.
 *
 * Keyed on the id AND the highest rank already rung (the macOS agent's
 * rule): an escalation -- M6.4 revised to M7.3, an EEW from 5- to 6- --
 * rings once more, a revision at the same rank stays silent. Keyed on the id
 * alone, lane N's browser drill showed the escalation never rang.
 *
 * An ongoing alert stays alarm-worthy for as long as it runs (days, for a
 * heat wave): without the persistence, every reload of the tab rang it again.
 * The old format (ids only) loads with an UNKNOWN rank (null): the first
 * look at the event records its rank without ringing. */
function loadAlarmed(): { alarmed: Map<string, number | null>; alarmedAt: Map<string, number> } {
  const alarmed = new Map<string, number | null>();
  const alarmedAt = new Map<string, number>();
  try {
    const saved = JSON.parse(localStorage.getItem(ALARMED_KEY) ?? "[]");
    if (!Array.isArray(saved)) return { alarmed, alarmedAt };
    for (const entry of saved) {
      if (typeof entry === "string") alarmed.set(entry, null);
      // [id, null] is an old-format id saved again before its rank was seen:
      // still remembered, or it rang again at the next reload (review of PR #5)
      else if (
        Array.isArray(entry) &&
        typeof entry[0] === "string" &&
        (typeof entry[1] === "number" || entry[1] === null)
      ) {
        alarmed.set(entry[0], entry[1]);
        // [id, rank, at]: the third element is the event time the eviction
        // order and the 7-day prune read (rule 12). The two older formats
        // carry none, and are taken as CURRENT rather than as ancient: we
        // do not know when they rang, and guessing "long ago" would prune a
        // memory whose whole job is to stop an alert ringing twice.
        alarmedAt.set(
          entry[0],
          typeof entry[2] === "number" && Number.isFinite(entry[2]) ? entry[2] : Date.now(),
        );
      }
    }
    return { alarmed, alarmedAt };
  } catch {
    return { alarmed: new Map(), alarmedAt: new Map() };
  }
}

/** Rule 12: the cap drops the entries whose EVENT is oldest, not the ones
 * inserted longest ago. An alert still running must not fall out of memory
 * and ring again, and insertion order said nothing about that -- a warning
 * in force for a week was pushed out by a week of quakes.
 *
 * For an `ongoing` event the time recorded is the moment it was last seen
 * alarm-worthy, not its onset: an alert that is still running is current,
 * whatever date it started on. */
function evictAlarmed(
  alarmed: Map<string, number | null>,
  alarmedAt: Map<string, number>,
  now = Date.now(),
): void {
  for (const [id, at] of alarmedAt) {
    if (now - at > PRUNE_MS) {
      alarmed.delete(id);
      alarmedAt.delete(id);
    }
  }
  if (alarmed.size <= ALARMED_MAX) return;
  const order = [...alarmed.keys()].sort(
    (a, b) => (alarmedAt.get(a) ?? 0) - (alarmedAt.get(b) ?? 0),
  );
  for (const id of order.slice(0, alarmed.size - ALARMED_MAX)) {
    alarmed.delete(id);
    alarmedAt.delete(id);
  }
}

/** The time rule 12 orders an alarmed id by. An `ongoing` alert is CURRENT,
 * whatever date it started on, so it keeps `now`; everything else keeps its
 * own instant, and a future-dated warning keeps that future instant (it is
 * the most current thing in the memory until it starts). */
export function baselineTime(event: SosEvent, now: number): number {
  if (event.ongoing) return now;
  const own = Date.parse(event.updated_at ?? event.time);
  return Number.isFinite(own) ? own : now;
}

function saveAlarmed(
  rung: Map<string, number | null>,
  at: Map<string, number>,
): void {
  try {
    localStorage.setItem(
      ALARMED_KEY,
      JSON.stringify([...rung].map(([id, rank]) => [id, rank, at.get(id) ?? 0])),
    );
  } catch {
    /* private mode: alarms may repeat after a reload, nothing worse */
  }
}

function loadIdSet(key: string): Set<string> {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "[]");
    return new Set(Array.isArray(saved) ? saved.filter((id) => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

function saveIdSet(key: string, ids: Set<string>, max: number): void {
  try {
    localStorage.setItem(key, JSON.stringify([...ids].slice(-max)));
  } catch {
    /* private mode: a retired id may ring once more after a reload */
  }
}

function loadNotifyLog(): number[] {
  try {
    const saved = JSON.parse(localStorage.getItem(NOTIFY_LOG_KEY) ?? "[]");
    if (!Array.isArray(saved)) return [];
    const cutoff = Date.now() - RATE_WINDOW_MS;
    return saved.filter((at) => typeof at === "number" && at > cutoff);
  } catch {
    return [];
  }
}

function saveNotifyLog(log: number[]): void {
  try {
    localStorage.setItem(NOTIFY_LOG_KEY, JSON.stringify(log));
  } catch {
    /* private mode: the hour restarts on a reload, which can only be
       generous, never silent */
  }
}

/** The alarms of the last rolling hour, the older ones dropped. */
export function recentAlarms(log: readonly number[], now: number): number[] {
  const cutoff = now - RATE_WINDOW_MS;
  return log.filter((at) => at > cutoff);
}

/** Filters survive a reload: coming back to the page and finding
 * "Live + earthquakes only" already set avoids redoing three clicks on
 * every visit. Text search, though, is NOT persisted -- finding an invisible
 * filter that hides the whole feed would be confusing. */
function loadFilters(): Pick<
  Filters,
  "kinds" | "minMagnitude" | "windowMinutes" | "minSeverity"
> | null {
  try {
    const raw = localStorage.getItem(FILTERS_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    const kinds: Kind[] = Array.isArray(saved.kinds) ? saved.kinds : ALL_KINDS;
    return {
      kinds: new Set(kinds.filter((k) => ALL_KINDS.includes(k))),
      minMagnitude: Number(saved.minMagnitude) || 0,
      windowMinutes: WINDOWS.includes(Number(saved.windowMinutes))
        ? Number(saved.windowMinutes)
        : 1440,
      minSeverity:
        saved.minSeverity in SEVERITY_RANK ? (saved.minSeverity as Severity) : "info",
    };
  } catch {
    return null;
  }
}

function saveFilters(filters: Filters): void {
  try {
    localStorage.setItem(
      FILTERS_KEY,
      JSON.stringify({
        kinds: [...filters.kinds],
        minMagnitude: filters.minMagnitude,
        windowMinutes: filters.windowMinutes,
        minSeverity: filters.minSeverity,
      }),
    );
  } catch {
    /* private mode: filters won't survive, that's all */
  }
}

const SCOPE_KEY = "sosforge.scope";

/** Two decimals: about a kilometre, the only precision the page keeps. The
 * position itself is never stored: only the mode and whether the prompt was
 * already shown are. */
export function coarse(value: number): number {
  return Math.round(value * 100) / 100;
}

function loadScope(): { scope: Scope; asked: boolean; place: Place | null } {
  try {
    const saved = JSON.parse(localStorage.getItem(SCOPE_KEY) ?? "null");
    const p = saved?.place;
    const place: Place | null =
      p && typeof p.lat === "number" && typeof p.lon === "number" &&
      Math.abs(p.lat) <= 90 && Math.abs(p.lon) <= 180
        ? {
            lat: p.lat,
            lon: p.lon,
            name: String(p.name ?? ""),
            country: typeof p.country === "string" && /^[A-Z]{2}$/.test(p.country) ? p.country : null,
          }
        : null;
    const scope: Scope =
      saved?.scope === "world" ? "world" : saved?.scope === "place" && place ? "place" : "near";
    return { scope, asked: saved?.asked === true, place };
  } catch {
    return { scope: "near", asked: false, place: null };
  }
}

/** Saves the mode, the chosen place and whether the browser prompt has
 * already been shown once (so a dismissed prompt is not shown on every
 * visit: no nagging). Never the reader's own position. */
export function saveScope(patch: { scope?: Scope; asked?: boolean; place?: Place | null }): void {
  try {
    const next = { ...loadScope(), ...patch };
    localStorage.setItem(
      SCOPE_KEY,
      JSON.stringify({ scope: next.scope, asked: next.asked, place: next.place }),
    );
  } catch {
    /* private mode: the mode is not remembered, the default applies */
  }
}

/** Was the browser's location prompt already shown on an earlier visit? */
export function promptAlreadyShown(): boolean {
  return loadScope().asked;
}

const SAVED_SCOPE = loadScope();
const SAVED_ALARMED = loadAlarmed();

/** Rule 8, the launch half: the first COMPLETE snapshot of this page session
 * is history for the watched place.
 *
 * Only the first, and only of the SESSION. A later reconnection does NOT
 * baseline again, on purpose: the alarm memory from before the outage is
 * still here, so what already rang stays silent anyway, and anything in the
 * new snapshot that did not ring arrived WHILE the link was down -- it is
 * news the reader has not seen. Baselining every reconnection would make a
 * tab that reconnects on every tab resume -- which phones do -- silent about
 * everything but what lands while it happens to be watching. */
function absorbFirstSnapshot(get: () => State, now: number): void {
  const state = get();
  if (state.baselined || state.snapshotRemaining > 0) return;
  // No place armed: there is nothing to absorb, and arming one later
  // baselines itself (setWatch).
  state.baseline(state.watch, state.events, now);
}
// The position is NEVER restored from a previous visit: the reader may have
// moved, and a view centred on where they were would be a guess presented
// as their location (owner: nothing may be fake). Near me waits for a real
// fix from the browser, and shows the world until then.

export const useStore = create<State>((set, get) => ({
  events: [],
  connected: false,
  reconnectIn: 0,
  stats: null,
  sources: [],
  clients: null,
  received: false,
  clockSkew: 0,
  skewSamples: [],
  lastMessageAt: 0,
  selected: null,
  soundOn: false,
  lang: detectLang(),
  filters: {
    kinds: new Set(ALL_KINDS),
    minMagnitude: 0,
    sources: new Set(),
    // 24 h by default: enough for context, short enough that the map shows
    // current events rather than a catalog
    windowMinutes: 1440,
    query: "",
    minSeverity: "info",
    ...(loadFilters() ?? {}),
  },
  fresh: new Set(),
  focus: null,
  watch: loadWatch(),
  ...SAVED_ALARMED,
  retired: loadIdSet(RETIRED_KEY),
  notifyLog: loadNotifyLog(),
  refusedIds: new Set(),
  baselined: false,
  snapshotRemaining: 0,
  scope: SAVED_SCOPE.scope,
  here: null,
  place: SAVED_SCOPE.place,
  locate: "idle",
  locateRequest: 0,

  setConnected: (value) => set({ connected: value }),
  select: (id) => set({ selected: id }),
  toggleSound: () => {
    const next = !get().soundOn;
    if (next) playAlert("info");
    set({ soundOn: next });
  },
  toggleKind: (kind) =>
    set((state) => {
      const kinds = new Set(state.filters.kinds);
      if (kinds.has(kind)) kinds.delete(kind);
      else kinds.add(kind);
      const next = { ...state.filters, kinds };
      saveFilters(next);
      return { filters: next };
    }),
  setMinMagnitude: (value) =>
    set((state) => {
      const next = { ...state.filters, minMagnitude: value };
      saveFilters(next);
      return { filters: next };
    }),
  setWindow: (minutes) =>
    set((state) => {
      const next = { ...state.filters, windowMinutes: minutes };
      saveFilters(next);
      return { filters: next };
    }),
  setQuery: (query) =>
    set((state) => ({ filters: { ...state.filters, query } })),
  setFocus: (focus) => set({ focus }),
  setMinSeverity: (severity) =>
    set((state) => {
      const next = { ...state.filters, minSeverity: severity };
      saveFilters(next);
      return { filters: next };
    }),
  resetKinds: () =>
    set((state) => {
      const next = { ...state.filters, kinds: new Set(ALL_KINDS) };
      saveFilters(next);
      return { filters: next };
    }),
  setPlace: (place) => {
    const scope: Scope = place ? "place" : "near";
    saveScope({ scope, place });
    // a place is not the reader: the fix stops being followed (see setScope)
    set(place ? { place, scope, here: null, locate: "idle" } : { place, scope });
  },
  setScope: (scope) => {
    saveScope({ scope });
    // Leaving Near me stops following the reader (useNearMe): the last fix
    // no longer says where they are. Kept, "Use my location" armed the watch
    // on Paris for a reader since gone to Lyon, and Near me came back on the
    // old fix (review of PR #5, #11).
    set(scope === "near" ? { scope } : { scope, here: null, locate: "idle" });
  },
  setHere: (here) => {
    const next = here ? { lat: coarse(here.lat), lon: coarse(here.lon) } : null;
    const current = get().here;
    // the same kilometre again: no new object, no re-render of the feed
    if (current && next && current.lat === next.lat && current.lon === next.lon) return;
    set({ here: next });
  },
  setLocate: (locate) => set({ locate }),
  requestNearMe: () => {
    saveScope({ scope: "near" });
    set((state) => ({ scope: "near", locateRequest: state.locateRequest + 1 }));
  },
  setWatch: (watch) => {
    saveWatch(watch);
    // A NEW place starts with a clean memory: an event already alarmed for
    // Osaka has never been announced for Sendai. Changing what is watched at
    // the same place keeps it.
    const previous = get().watch;
    const moved =
      !watch ||
      !previous ||
      previous.lat !== watch.lat ||
      previous.lon !== watch.lon;
    if (moved) {
      // what rang for the old place is about the old place: off the tray
      for (const id of get().alarmed.keys()) void closeNotification(id);
      const alarmed = new Map<string, number | null>();
      const alarmedAt = new Map<string, number>();
      saveAlarmed(alarmed, alarmedAt);
      set({ watch, alarmed, alarmedAt });
      // Rule 8: the first read of a NEW place is history. Pressing "Use my
      // location" in a region with running severe warnings used to deliver
      // one notification per warning, at once, with no rate limit. What is
      // already in the buffer was already running before this place existed.
      if (watch) get().baseline(watch, get().events);
    } else {
      set({ watch });
      // Rule 8 again, for the switch rather than the place: turning the
      // no-area alerts ON must not ring for every warning already in force
      // in this country. What is running when the switch is thrown was
      // running before it was thrown.
      if (watch?.countryWide && !previous?.countryWide) {
        get().baseline(watch, get().events);
      }
    }
  },
  markAlarmed: (rung) => {
    if (rung.length === 0) return;
    const alarmed = new Map(get().alarmed);
    const alarmedAt = new Map(get().alarmedAt);
    const now = Date.now();
    for (const { id, rank, at } of rung) {
      const before = alarmed.get(id) ?? -1;
      alarmed.delete(id);
      alarmed.set(id, Math.max(before, rank));
      alarmedAt.set(id, at ?? now);
    }
    evictAlarmed(alarmed, alarmedAt);
    saveAlarmed(alarmed, alarmedAt);
    set({ alarmed, alarmedAt });
  },
  forgetAlarmed: (ids) => {
    const current = get().alarmed;
    if (!ids.some((id) => current.has(id))) return;
    const alarmed = new Map(current);
    const alarmedAt = new Map(get().alarmedAt);
    for (const id of ids) {
      alarmed.delete(id);
      alarmedAt.delete(id);
    }
    saveAlarmed(alarmed, alarmedAt);
    set({ alarmed, alarmedAt });
  },
  recordAlarms: (count, now = Date.now()) => {
    if (count <= 0) return;
    const log = recentAlarms(get().notifyLog, now);
    for (let i = 0; i < count; i += 1) log.push(now);
    saveNotifyLog(log);
    set({ notifyLog: log });
  },
  recordRefusal: (id) => {
    if (get().refusedIds.has(id)) return;
    set((s) => ({ refusedIds: new Set(s.refusedIds).add(id) }));
  },
  retryRefused: () => {
    const ids = [...get().refusedIds];
    if (ids.length === 0) return;
    set({ refusedIds: new Set() });
    get().forgetAlarmed(ids);
  },
  baseline: (watch, events, now = Date.now()) => {
    set({ baselined: true });
    if (!watch || events.length === 0) return;
    const already = alarmsFor(
      events,
      watch.lat,
      watch.lon,
      ALARM_MAX_AGE_S,
      now,
      watch.kinds,
      // The widest reading of "already running": country-wide included,
      // whatever this place has asked for. Turning the option ON later must
      // not then ring for a warning that was already in force when it was
      // turned on.
      { countries: null, countryWide: true },
    );
    // Country-wide matching needs the country table, which is loaded lazily
    // and may not be in yet; `countries: null` above matches nothing, so
    // positionless events are baselined separately, by severity alone.
    const positionless = events.filter(
      (e) =>
        e.lat === null &&
        e.lon === null &&
        !e.bbox &&
        SEVERITY_RANK[e.severity] >= SEVERITY_RANK.severe,
    );
    get().markAlarmed([
      ...already.map((alarm) => ({
        id: alarm.event.id,
        rank: rankOf(alarm.event),
        at: baselineTime(alarm.event, now),
      })),
      ...positionless.map((event) => ({
        id: event.id,
        rank: rankOf(event),
        at: baselineTime(event, now),
      })),
    ]);
  },
  setLang: (lang) => {
    persistLang(lang);
    document.documentElement.lang = lang;
    set({ lang });
  },
  t: (key, vars) => translate(get().lang, key, vars),

  ingest: (message) => {
    const now = Date.now();
    if (message.type === "snapshot") {
      set({
        events: message.events,
        stats: message.stats,
        sources: message.sources,
        ...nextSkew(get().skewSamples, message.server_time, now, true),
        lastMessageAt: now,
        connected: true,
        // a reconnection starts from a clean state: without this, "just
        // happened" halos would survive an outage of several minutes
        fresh: new Set(),
        snapshotRemaining: Math.max(0, Number(message.more) || 0),
        received: true,
      });
      absorbFirstSnapshot(get, now);
      return;
    }

    if (message.type === "snapshot_more") {
      // The rest of the snapshot: HISTORY, upserted like the snapshot's own
      // events -- no halo, no sound, nothing "breaking" about an event that
      // was already in the buffer before this tab connected.
      set((s) => {
        const byId = new Map(s.events.map((e) => [e.id, e]));
        for (const event of message.events ?? []) byId.set(event.id, event);
        const events = [...byId.values()].sort(
          (a, b) => Date.parse(b.time) - Date.parse(a.time),
        );
        return {
          events: capEvents(events),
          ...nextSkew(s.skewSamples, message.server_time, now),
          lastMessageAt: now,
          snapshotRemaining: Math.max(0, Number(message.remaining) || 0),
        };
      });
      absorbFirstSnapshot(get, now);
      return;
    }


    if (message.type === "tick") {
      set({
        stats: message.stats,
        sources: message.sources,
        clients: message.clients,
        ...nextSkew(get().skewSamples, message.server_time, now),
        lastMessageAt: now,
      });
      return;
    }

    if (message.type === "purge") {
      const gone = new Set(message.ids);
      // Rule 11: the server lifted, cancelled or expired these. What rang
      // for one comes off the tray, and the id is RETIRED -- never alarmed
      // for again, even if its source re-lists it on the next poll. It used
      // to be forgotten instead, so the JMA-tsunami purge-and-re-add cycle
      // produced one "Ended" and one fresh "take cover" every five minutes.
      const retired = new Set(get().retired);
      const alarmed = get().alarmed;
      for (const id of message.ids) {
        retired.add(id);
        if (alarmed.has(id)) void closeNotification(id);
      }
      while (retired.size > RETIRED_MAX) {
        const oldest = retired.values().next().value;
        if (oldest === undefined) break;
        retired.delete(oldest);
      }
      saveIdSet(RETIRED_KEY, retired, RETIRED_MAX);
      set((s) => ({
        events: s.events.filter((e) => !gone.has(e.id)),
        // a selected event that just disappeared must not keep the detail
        // panel open on something that no longer exists
        selected: s.selected && gone.has(s.selected) ? null : s.selected,
        fresh: new Set([...s.fresh].filter((id) => !gone.has(id))),
        retired,
        lastMessageAt: now,
      }));
      return;
    }

    // A frame type this build does not know (a newer server): alive, but
    // not an event. Reading it as one threw on `undefined.id`.
    if (message.type !== "event" && message.type !== "update") {
      set({ lastMessageAt: now });
      return;
    }

    // The initial snapshot is filtered `primary_only` server-side, but each
    // broadcast arrived as-is: secondary solutions for the same earthquake
    // (BMKG and USGS for an Indonesian event, for example) showed up as
    // duplicates until the next reconnection.
    if (message.primary === false) return;

    const incoming = message.event;
    const state = get();
    const known = state.events.findIndex((e) => e.id === incoming.id);
    const events =
      known >= 0
        ? state.events.map((e, i) => (i === known ? incoming : e))
        : [incoming, ...state.events];

    events.sort((a, b) => Date.parse(b.time) - Date.parse(a.time));

    // `breaking` comes from the server: it distinguishes "just happened"
    // from "just arrived in the buffer". Without it, the first GDACS cycle
    // would make a hundred alerts several days old flash.
    // `escalated` is the same urgency reached by an UPDATE: a quake revised
    // from M5.9 to M7.1 two minutes after it struck, a bulletin that gained
    // its tsunami flag. Checking `breaking` alone let those pass in silence.
    let fresh = state.fresh;
    if (message.breaking || message.escalated) {
      fresh = new Set(state.fresh);
      fresh.add(incoming.id);
      // the halo fades out on its own after 30 s
      window.setTimeout(() => {
        const current = new Set(useStore.getState().fresh);
        current.delete(incoming.id);
        useStore.setState({ fresh: current });
      }, 30000);

      if (
        state.soundOn &&
        SEVERITY_RANK[incoming.severity] >= SEVERITY_RANK.severe
      ) {
        playAlert(incoming.severity);
      }
    }

    set({ events: capEvents(events), lastMessageAt: now, fresh });
  },
}));

/** Pure function, to be memoized on the component side (`useMemo`).
 *
 * Never pass this straight to `useStore`: a selector that returns a fresh
 * array on every call sends `useSyncExternalStore` into an infinite loop
 * under React 19, and the component never mounts.
 */
export function filterEvents(
  events: SosEvent[],
  filters: Filters,
  now: number,
  /** What passes the window whatever its onset. The scoped views (Near me,
   * a place) keep an alert still IN FORCE and what the banner names: a
   * severe WMO storm for Guayas, issued two days ago and in force, was
   * missing 45 km from the reader under the 24 h window, and Padang under
   * the Live window read "Nothing in this window" below "TSUNAMI ALERT"
   * (reviews of PR #5). The world view keeps the window strict: there, it
   * would flood "Live" with every warning running on the planet. */
  options: { keep?: (event: SosEvent) => boolean } = {},
): SosEvent[] {
  const { kinds, minMagnitude, windowMinutes, query } = filters;
  const keep = options.keep;
  const minRank = SEVERITY_RANK[filters.minSeverity ?? "info"];
  const cutoff = windowMinutes > 0 ? now - windowMinutes * 60_000 : null;
  const needle = query.trim().toLowerCase();
  return events.filter((event) => {
    if (needle) {
      // we search in what the user SEES (place, title) plus the country,
      // which is only shown as a flag but is still what gets typed
      const haystack = `${event.place} ${event.title} ${event.country ?? ""} ${event.country_code ?? ""}`;
      if (!haystack.toLowerCase().includes(needle)) return false;
    }
    // window first: it's what separates live from historical
    if (cutoff !== null && Date.parse(event.time) < cutoff && !keep?.(event)) return false;
    if (!kinds.has(event.kind)) return false;
    // a tsunami flag is never filtered away by rank: it is the one alert
    // whose label can lag behind the danger
    if (minRank > 0 && !event.tsunami && SEVERITY_RANK[event.severity] < minRank) return false;
    // an event without a magnitude (alert, volcano) is not filtered by the
    // magnitude slider: it simply doesn't have that dimension
    // `magnitude: null` is NOT zero: it means "not yet published" (early
    // EMSC revision). Treating it as 0 was making a real earthquake
    // disappear as soon as the slider left the minimum.
    if (
      minMagnitude > 0 &&
      event.kind === "earthquake" &&
      event.magnitude !== null &&
      event.magnitude < minMagnitude
    ) {
      return false;
    }
    return true;
  });
}

export { ALL_KINDS, SEVERITY_RANK };
