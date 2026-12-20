"""SOSForge configuration, driven by the environment (SOS_ prefix)."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SOS_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "SOSForge"
    host: str = "0.0.0.0"
    port: int = 8300
    log_level: str = "INFO"

    cors_origins: str = "http://localhost:5380,http://127.0.0.1:5380"

    # --- storage ---
    data_dir: Path = Path("./data")
    ring_size: int = 5000
    snapshot_size: int = 300
    persist_jsonl: bool = True

    # --- sources ---
    enable_emsc_ws: bool = True
    enable_usgs: bool = True
    enable_tsunami: bool = True
    enable_gdacs: bool = True
    enable_nws: bool = True
    enable_volcano: bool = True
    # regional agencies: they bring what EMSC does not have (Japanese shindo,
    # BMKG tsunami potential, very low local detection threshold)
    enable_jma: bool = True
    enable_bmkg: bool = True
    enable_geonet: bool = True
    enable_ingv: bool = True
    enable_afad: bool = True
    # high-value non-seismic hazards: NHC cyclones, volcanic ash
    enable_nhc: bool = True
    enable_ash: bool = True
    enable_geofon: bool = True
    enable_eonet: bool = True
    # official alerts outside the USA
    enable_meteoalarm: bool = True
    enable_wmo: bool = True
    # Unofficial third-party relay (Wolfx): enriches, is authoritative on
    # nothing. The Japanese early warning is the only information in this
    # product that can still be used to take cover.
    enable_jma_eew: bool = True
    enable_cenc: bool = True
    # anticipation: official aftershock probabilities, and the only hazard with
    # a genuine 1-3 day operational forecast
    enable_aftershock: bool = True
    enable_space: bool = True

    emsc_ws_url: str = "wss://www.seismicportal.eu/standing_order/websocket"
    usgs_feed_url: str = (
        "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_hour.geojson"
    )
    usgs_poll_seconds: float = 5.0
    tsunami_poll_seconds: float = 30.0
    gdacs_poll_seconds: float = 120.0
    # beyond this, a green GDACS event (typically a fire) is no longer current
    # news and only clutters the map. Orange and red always pass.
    gdacs_max_age_days: float = 1.0
    nws_poll_seconds: float = 20.0
    volcano_poll_seconds: float = 300.0
    jma_poll_seconds: float = 45.0
    bmkg_poll_seconds: float = 60.0
    geonet_poll_seconds: float = 60.0
    ingv_poll_seconds: float = 60.0
    afad_poll_seconds: float = 60.0
    nhc_poll_seconds: float = 300.0
    ash_poll_seconds: float = 180.0
    geofon_poll_seconds: float = 60.0
    eonet_poll_seconds: float = 600.0
    meteoalarm_poll_seconds: float = 300.0
    wmo_poll_seconds: float = 300.0
    # an EEW is measured in seconds; stay reasonable with a third-party service
    jma_eew_poll_seconds: float = 5.0
    cenc_poll_seconds: float = 120.0
    aftershock_poll_seconds: float = 600.0
    space_poll_seconds: float = 600.0
    # Meteoalarm: 1 green, 2 yellow, 3 orange, 4 red. Below orange it is
    # weather-bulletin material, and there are over 2000 per cycle across ten
    # countries.
    meteoalarm_min_level: int = 3
    # WMO: how many CAP severity TIERS to keep, counting down from Extreme
    # (1 = Extreme only, 2 = Severe and above). This is NOT the value of the
    # feed's `s` field, which grows WITH the severity (0 Unknown .. 4 Extreme,
    # lesson 27); the figures once quoted here were measured under the
    # inverted reading and are gone with it. The scale is still not
    # homogeneous between countries, so we keep the top tier as each country
    # declares it rather than trusting the scale across borders.
    wmo_max_severity_rank: int = 1

    # backfill at startup: we do not want an empty map
    backfill_url: str = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson"

    # --- nearby live views (optional) ---
    # without a key, the API only returns deep links (Windy, YouTube,
    # Worldview, Google Maps) that work everywhere; with a key, the real
    # webcam list.
    windy_api_key: str = ""
    nearby_radius_km: int = 100

    # --- broadcasting ---
    heartbeat_seconds: float = 1.0
    # below this age, an event is announced as "breaking" on the UI side
    # (halo, blinking, sound). Beyond it, it is added silently.
    breaking_seconds: float = 900.0
    min_magnitude: float = 0.0
    # ingestion horizon: beyond it, an event is no longer current news. The
    # JMA list goes back more than nine months, GDACS keeps its alerts for
    # weeks. Severe and extreme severities are never cut off.
    max_event_age_days: float = 3.0
    # an "ongoing" alert that no source has mentioned for this long is
    # considered over. The slowest polling cycle is 300 s, so 6 h leave a very
    # wide margin before concluding silence.
    # clock-lead tolerance before declaring a timestamp wrong
    future_tolerance_seconds: float = 120.0
    stale_after_hours: float = 6.0
    sweep_seconds: float = 300.0

    # Open websockets allowed per client address. Generous on purpose: a shared
    # NAT, a university or a mobile carrier legitimately puts many real readers
    # behind one address, and several tabs each open their own connection.
    max_ws_per_ip: int = 24
    # journal retention: about 5 MB per day, on a disk shared with the other
    # products of the suite
    journal_keep_days: int = 7

    # --- internal stats (GET /api/v1/internal/stats, round 3 lane B2) ---
    # The bearer token GStatsForge reads with. EMPTY MEANS THE ROUTE DOES NOT
    # EXIST: it answers 404, so a deployment that never set it publishes
    # nothing, rather than publishing an open endpoint or a 500. Set on the
    # helper VPS by the owner, never committed.
    stats_token: str = ""
    # Where `latest.json` lives, for `apk_version_live`. In the compose stack
    # `./downloads` is mounted into the nginx container only, so this path
    # does not exist in the API container and the field answers null: mount
    # it read-only there to fill it in.
    downloads_dir: Path = Path("./downloads")

    # --- swarm detection (computed on our own feed, no extra source) ---
    # Conservative on purpose: a tracker that cries "swarm" over five ordinary
    # aftershocks teaches its readers to ignore it.
    # Japan's own tsunami advisories, which the two US centres do not cover.
    # Canada and Greece: 87% and 96% of their events exist nowhere else in
    # this feed.
    # PHIVOLCS bulletins appear about ten minutes after the event, so polling
    # faster buys nothing and costs 138 KB a go.
    enable_phivolcs: bool = True
    phivolcs_poll_seconds: float = 120.0
    enable_igp: bool = True
    igp_poll_seconds: float = 60.0

    enable_nrcan: bool = True
    nrcan_poll_seconds: float = 60.0
    enable_noa: bool = True
    noa_poll_seconds: float = 60.0
    # Felt-report counts from EMSC, applied as revisions to events already
    # stored. A detail, not a headline: 4% of events overall carry one.
    enable_felt_reports: bool = True

    enable_jma_tsunami: bool = True
    jma_tsunami_poll_seconds: float = 30.0
    # SSN UNAM: the only national seismic coverage for Mexico. No HTTPS at all
    # on this host, and the server is flaky under rapid-fire requests -- do not
    # poll it faster than 60 s.
    enable_ssn: bool = True
    ssn_poll_seconds: float = 60.0
    # GeoNet volcanic alert levels. Level 0 is literally "no volcanic unrest"
    # and ten of the twelve volcanoes sit there permanently: publishing them
    # would put ten "nothing is happening" markers on an emergency map.
    enable_geonet_volcano: bool = True
    geonet_volcano_poll_seconds: float = 300.0
    geonet_volcano_min_level: int = 1

    enable_swarm_detection: bool = True
    swarm_radius_km: float = 30.0
    swarm_window_hours: float = 24.0
    swarm_min_count: int = 8

    # --- cross-source dedup ---
    dedupe_window_seconds: float = 90.0
    dedupe_radius_km: float = 250.0
    dedupe_mag_delta: float = 1.2

    # --- place report (GET /api/place, app/place/) ---
    enable_place: bool = True
    # what one report waits for its 22 blocks; what has not finished comes
    # back `budget` and keeps filling the cache for the panel's refetch
    place_budget_seconds: float = 8.0
    # upstream requests in flight for the whole process
    place_max_upstream: int = 16
    # per client address: a report that starts at least one NEW upstream
    # fetch spends a token (a fully cached report spends nothing)
    place_rate_burst: float = 4.0
    place_rate_per_second: float = 0.0667
    place_cache_entries: int = 4096
    place_history_cache_mb: float = 64.0

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
