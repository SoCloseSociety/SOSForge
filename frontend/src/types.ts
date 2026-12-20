export type Kind =
  | "earthquake"
  | "tsunami"
  | "volcano"
  | "cyclone"
  | "flood"
  | "wildfire"
  | "drought"
  | "storm"
  | "heat"
  | "landslide"
  | "avalanche"
  | "space_weather"
  | "other";

export type Severity = "info" | "minor" | "moderate" | "severe" | "extreme";

export interface SosEvent {
  id: string;
  source: string;
  source_id: string;
  kind: Kind;
  time: string;
  received_at: string;
  updated_at: string | null;
  lat: number | null;
  lon: number | null;
  /** The EXTENT of an area warning when its source draws one (NWS, WMO CAP,
   * UK Meteoalarm, ash): [west, south, east, north], west > east across the
   * antimeridian. lat/lon stay its centre, for the map; a distance from a
   * place must be measured to this box, not to the centre. Null for a point
   * (an older server omits it). */
  bbox?: [number, number, number, number] | null;
  depth_km: number | null;
  magnitude: number | null;
  mag_type: string | null;
  place: string;
  region: string | null;
  country: string | null;
  country_code: string | null;
  severity: Severity;
  /** The tier the ISSUING agency itself published, when it published one: the
   * Meteoalarm colour, the NWS product word ("Warning", "Watch", "Advisory"),
   * the CAP `<severity>` as sent. Absent on a server that predates it, and
   * null for a source that publishes no tier of its own.
   *
   * It NEVER changes the colour on screen -- `severity` stays what this
   * product derived, demotions and all. It decides only what may make a
   * noise: see `clearsFloor`. */
  official_tier?: Severity | null;
  /** declared ONGOING by its source (active fire, live storm, running warning).
   * It stays relevant while it runs, unlike a past earthquake. */
  ongoing: boolean;
  /** an automatic solution, not yet reviewed by a human. The first automatic
   * magnitude of a large quake is routinely off by up to a full unit and
   * relocated by tens of km in the minutes that follow -- every agency labels
   * it, and so must we. */
  preliminary: boolean;
  /** shaking, as opposed to size: the quantity that answers "how strong was it
   * HERE", which magnitude does not. */
  intensity_mmi: number | null;
  /** how many people reported feeling it. Null is NOT zero: most of the planet
   * has no reporters. */
  felt_reports: number | null;
  /** What the issuing agency told people to DO. The actionable core of an
   * alert, and the reason CAP has the field at all. Attacker-influenced text
   * from feeds we do not control: render it through a text node, NEVER through
   * dangerouslySetInnerHTML. Nothing strips `<` on the way in, because real
   * alerts say "temperatures < 32F". */
  instruction: string | null;
  /** The agency's own prose description of the hazard. */
  description: string | null;
  /** CAP responseType, a closed vocabulary: Shelter, Evacuate, Avoid, Monitor,
   * Prepare, Execute. One word, present on ~100% of NWS and Meteoalarm alerts,
   * which is what makes it the one new field dense enough for the list. */
  response_type: string | null;
  /** What people REPORTED feeling, as opposed to intensity_mmi which is what
   * the model estimates. Never average the two: they measure different things. */
  intensity_cdi: number | null;
  /** Tsunami: when the first wave reaches a named site, and the largest height
   * a gauge has actually measured. The height is the only measurement in the
   * set, and the one that deserves to be loud. */
  wave_eta: string | null;
  wave_eta_site: string | null;
  wave_max_m: number | null;
  wave_max_site: string | null;
  /** when the source states an end (NWS and the CAP feeds do). The server
   * purges on it; the UI can show the remaining time. */
  expires: string | null;
  tsunami: boolean;
  alert: string | null;
  title: string;
  url: string | null;
  /** forecast positions, when the source publishes them (NHC cyclone tracks) */
  forecast_track:
    | {
        tau?: number;
        valid?: string;
        lat?: number;
        lon?: number;
        wind_kt?: number;
        category?: number;
      }[]
    | null;
  cluster_id: string | null;
  revision: number;

  // ------------------------------------------------------------------
  // Added by the round-3 alerting work (spec-alert-rules-round3.md).
  // Every field below is OPTIONAL on purpose: an older server omits them
  // all, and nothing here may throw on a missing one.
  // ------------------------------------------------------------------

  /** CAP `status`. `Test`, `Exercise`, `Draft` and `System` are the issuer
   * saying "this is not a real alert": refused by rule 6, on every surface. */
  status?: string | null;
  /** JMA EEW drill flag: a training message must never alarm, whatever its
   * magnitude. */
  is_training?: boolean | null;
  /** JMA EEW cancellation: the warning was withdrawn by its issuer. */
  is_cancel?: boolean | null;

  /** Everything a source publishes that has no field of its own: GDACS
   * population exposure, NWS impact tags, the aftershock probability table,
   * ash plume height, NHC central pressure, the CAP ranks verbatim, PAGER.
   *
   * Read TOLERANTLY. Every key is optional, an unknown key is ignored, and
   * the panel must render with `details` absent, `{}` or half filled: the
   * server that fills it is newer than the browser that reads it, and the
   * reverse happens too. */
  details?: EventDetails | null;
}

/** One labelled number or string from `details`, as a source published it.
 * `unit` and `label` come from the server because only the server knows what
 * the source called it; the dictionary translates what it knows and shows
 * the server's own words for the rest. */
export interface DetailItem {
  /** stable key, for the dictionary (`detail.item.<key>`) */
  key?: string | null;
  /** the server's own label, shown when the dictionary has no entry */
  label?: string | null;
  value?: string | number | boolean | null;
  unit?: string | null;
}

/** The aftershock forecast table, as USGS publishes it: one row per
 * magnitude, the probability of at least one such event in the window. */
export interface AftershockRow {
  magnitude?: number | null;
  /** 0..1, NOT a percentage: the renderer multiplies */
  probability?: number | null;
  /** expected count, when the source gives one */
  expected?: number | null;
  /** the window the row is about ("1 week") */
  window?: string | null;
}

export interface EventDetails {
  /** How many people live inside which shaking band (GDACS, PAGER). */
  exposure?: DetailItem[] | null;
  /** NWS impact tags: maxWindGust, maxHailSize, tornadoDetection, ... */
  impact?: DetailItem[] | null;
  /** The CAP ranks verbatim, never re-interpreted: severity, urgency,
   * certainty as the issuer wrote them. */
  cap?: DetailItem[] | null;
  /** Anything else the source published, already labelled. */
  other?: DetailItem[] | null;
  /** USGS PAGER alert level: green, yellow, orange, red. A fatality and
   * loss estimate, not a severity: never mapped onto our own scale. */
  pager?: string | null;
  /** Ash plume: the top of the cloud, in feet, as the SIGMET gives it. */
  ash_top_ft?: number | null;
  ash_base_ft?: number | null;
  /** NHC central pressure, in hPa: the one number that ranks a cyclone
   * better than its category. */
  central_pressure_hpa?: number | null;
  max_wind_kt?: number | null;
  /** The aftershock probability table, when the source publishes one. */
  aftershocks?: AftershockRow[] | null;
  /** Where intensity came from, when more than one source measured it. */
  intensity_source?: string | null;
}

export interface Stats {
  total_buffered: number;
  last_hour: number;
  earthquakes_last_hour: number;
  max_magnitude_last_hour: number | null;
  tsunami_active: number;
  by_source: Record<string, number>;
  server_time: string;
}

/** One feed of a multi-feed source failing right now, as /api/sources
 * sends it: `{"feed": "PAAQ", "error": "TimeoutError: "}`. */
export interface FailedFeed {
  feed: string;
  error?: string | null;
}

export interface SourceHealth {
  name: string;
  connected: boolean;
  last_ok: string | null;
  last_error: string | null;
  events_seen: number;
  /** what actually made it into the store (events_seen counts reads) */
  ingested?: number;
  errors: number;
  /** some of the source's feeds failed while others answered (an API that
   * predates it omits the field). Read through `degradedFeeds()`, which
   * accepts the shapes a server may send: a flag, a list, an object. */
  degraded?: boolean | string[] | { failed?: string[]; feeds?: string[] } | null;
  /** The server sends `{feed, error}` objects (sources/base.py); a bare
   * name is still read, for an older server. */
  failed_feeds?: (string | FailedFeed)[] | null;
  /** The source's own display name ("NCS (India)", "US Drought Monitor"):
   * the client's SOURCE_LABEL wins, this covers a source it does not know. */
  label?: string;
  /** when this source first handed over an event NEVER seen before: the
   * last NEW event. Null until one arrives after the server started. A
   * re-listed old event is not news (lane Q, defect 7). */
  last_event_at?: string | null;
  /** the newest event's OWN time, whatever it was first seen */
  newest_event_time?: string | null;
  /** a poll returned anything (the old meaning of "last event"): never shown
   * as an event time */
  last_delivery_at?: string | null;
  /** the terms this agency publishes and the credit it asks for in return.
   * Absent on a server that predates it; `null` for a source the server's
   * own table does not know, which is NOT the same as "no credit required"
   * (that is a real object with `credit: null`). */
  licence?: SourceLicence | null;
}

/** What one agency lets us do, as read from its own terms. Mirrors
 * `backend/app/sources/licences.py`, itself a transcription of
 * `tasks/spec-licences-sources.md`. */
export interface SourceLicence {
  /** short name of the instrument: "CC BY 4.0", "OGL v3", "terms not found" */
  licence: string;
  /** the attribution to show, verbatim where the agency publishes wording.
   * `null` means none is required, not that none is welcome. */
  credit: string | null;
  terms_url: string;
  /** the audit's verdict on commercial redistribution. Operator data: it is
   * served so the question has one answer, and it is NOT rendered. */
  commercial: "yes" | "no" | "unknown";
  /** do we change the agency's output? CC BY, GDACS, JMA and Meteoalarm each
   * require that this be disclosed, so when true the UI says so. */
  modified: boolean;
  /** the one caveat that bites a paid tier or a white-label. Operator data. */
  note: string | null;
}

export type ServerMessage =
  | {
      type: "snapshot";
      server_time: string;
      events: SosEvent[];
      stats: Stats;
      sources: SourceHealth[];
      /** events still to come in `snapshot_more` chunks; 0 or absent (an
       * older server) means this snapshot is complete */
      more?: number;
    }
  | {
      /** the rest of the snapshot, in chunks small enough to land between
       * two watchdog checks on a slow link. All of them arrive before any
       * delta; `remaining: 0` closes the snapshot. */
      type: "snapshot_more";
      server_time: string;
      events: SosEvent[];
      remaining: number;
    }
  | {
      type: "event" | "update";
      event: SosEvent;
      primary: boolean;
      /** the event actually just happened (as opposed to: just arrived in
       * the buffer). Only this case deserves a halo, flash, and sound. */
      breaking: boolean;
      /** an UPDATE whose severity rose (or whose tsunami flag turned on)
       * inside the breaking window: as urgent as a new event. Always present
       * on the v2 API (feature `escalated`); optional here for an older one. */
      escalated?: boolean;
    }
  | {
      /** the server removed events: a lifted warning, a cancelled early
       * warning, an alert whose source went silent. Without this message the
       * protocol could only add and update, so a tab left open since the
       * morning kept a dissipated cyclone on screen indefinitely -- dead data
       * shown as live, which is the one direction of the freshness rule that
       * is easy to miss. */
      type: "purge";
      ids: string[];
      /** `expired`: the alert's own end time passed; `out_of_scope`: a held
       * event left a zoned subscription. The client removes the ids whatever
       * the reason -- an expired warning is as gone as a lifted one. */
      reason: "stale" | "cancelled" | "lifted" | "expired" | "out_of_scope";
    }
  | {
      type: "tick";
      server_time: string;
      stats: Stats;
      sources: SourceHealth[];
      clients: number;
    };

/** `GET /api/version`: what this API is and which optional features it
 * serves. The frontend feature-detects on `features` and never assumes an
 * endpoint exists because a newer build would have it. */
export interface ApiVersion {
  /** the contract version (2 on the first API that has this endpoint) */
  api: number | string;
  features: string[];
}

/** One line of prevention guidance, with the official page it was taken
 * from. The URL is shown next to the line: advice without a source is an
 * opinion, and this product only relays authorities. */
export interface GuidanceLine {
  text: string;
  source_url: string;
  /** who publishes it, for display ("FEMA", "JMA"); the URL is the proof */
  source?: string | null;
  /** the wording is a judgement call, or the source is not in this
   * language: shown, but never presented as the authority's own words */
  needs_review: boolean;
}

/** The three moments of the guidance, in reading order. */
export type GuidancePhase = "before" | "during" | "after";

/** Before / during / after lines for one hazard kind, in one language.
 * `GET /api/guidance?lang=` returns these keyed by kind. */
export interface KindGuidance {
  kind: Kind;
  before: GuidanceLine[];
  during: GuidanceLine[];
  after: GuidanceLine[];
}

export interface GuidanceResponse {
  lang: string;
  kinds: Record<string, KindGuidance>;
}
