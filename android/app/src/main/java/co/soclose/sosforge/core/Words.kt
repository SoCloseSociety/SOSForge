package co.soclose.sosforge.core

import android.content.Context
import android.content.res.Configuration
import androidx.appcompat.app.AppCompatDelegate
import co.soclose.sosforge.R
import co.soclose.sosforge.core.net.Kind
import co.soclose.sosforge.core.net.Severity
import java.util.Locale

/** Resource ids for the closed vocabularies (frontend/src/i18n.ts `sev.*`, `kind.*`, `response.*`). */
object Words {
    fun severity(s: Severity): Int = when (s) {
        Severity.INFO -> R.string.sev_info
        Severity.MINOR -> R.string.sev_minor
        Severity.MODERATE -> R.string.sev_moderate
        Severity.SEVERE -> R.string.sev_severe
        Severity.EXTREME -> R.string.sev_extreme
    }

    /** Plural, for filters ("Earthquakes"). */
    fun kinds(k: Kind): Int = when (k) {
        Kind.EARTHQUAKE -> R.string.kind_earthquake
        Kind.TSUNAMI -> R.string.kind_tsunami
        Kind.VOLCANO -> R.string.kind_volcano
        Kind.CYCLONE -> R.string.kind_cyclone
        Kind.FLOOD -> R.string.kind_flood
        Kind.WILDFIRE -> R.string.kind_wildfire
        Kind.STORM -> R.string.kind_storm
        Kind.HEAT -> R.string.kind_heat
        Kind.DROUGHT -> R.string.kind_drought
        Kind.LANDSLIDE -> R.string.kind_landslide
        Kind.AVALANCHE -> R.string.kind_avalanche
        Kind.SPACE_WEATHER -> R.string.kind_space_weather
        Kind.OTHER -> R.string.kind_other
    }

    /** Singular, for one event ("Earthquake"). */
    fun kind(k: Kind): Int = when (k) {
        Kind.EARTHQUAKE -> R.string.kind1_earthquake
        Kind.TSUNAMI -> R.string.kind1_tsunami
        Kind.VOLCANO -> R.string.kind1_volcano
        Kind.CYCLONE -> R.string.kind1_cyclone
        Kind.FLOOD -> R.string.kind1_flood
        Kind.WILDFIRE -> R.string.kind1_wildfire
        Kind.STORM -> R.string.kind1_storm
        Kind.HEAT -> R.string.kind1_heat
        Kind.DROUGHT -> R.string.kind1_drought
        Kind.LANDSLIDE -> R.string.kind1_landslide
        Kind.AVALANCHE -> R.string.kind1_avalanche
        Kind.SPACE_WEATHER -> R.string.kind1_space_weather
        Kind.OTHER -> R.string.kind1_other
    }

    /** CAP responseType, a closed vocabulary; null for a value we have no words for (shown as is). */
    fun response(r: String?): Int? = when (r?.lowercase()) {
        "shelter" -> R.string.response_shelter
        "evacuate" -> R.string.response_evacuate
        "avoid" -> R.string.response_avoid
        "prepare" -> R.string.response_prepare
        "execute" -> R.string.response_execute
        "monitor" -> R.string.response_monitor
        "assess" -> R.string.response_assess
        else -> null
    }

    /**
     * Display name of a backend source, FALLBACK ONLY (frontend/src/format.ts SOURCE_LABEL).
     *
     * `/api/sources` carries the display name in `label`, so [source] reads that first. This table had
     * 29 entries for 33 sources and rendered `imo`, `imo-volcano`, `jma-volcano`, `ncs` and `usdm` as
     * raw lowercase keys; reading the server's own name closes that class of bug for good, including
     * for every source added after this build.
     */
    val SOURCE_LABEL: Map<String, String> = mapOf(
        "emsc" to "EMSC", "usgs" to "USGS", "tsunami" to "NOAA tsunami", "gdacs" to "GDACS", "nws" to "NWS",
        "volcano" to "USGS volcanoes", "jma" to "JMA", "bmkg" to "BMKG", "geonet" to "GeoNet", "ingv" to "INGV",
        "geofon" to "GEOFON", "eonet" to "NASA EONET", "meteoalarm" to "Meteoalarm", "wmo" to "WMO", "nhc" to "NHC",
        "ash" to "Ash SIGMET", "afad" to "AFAD", "jma_eew" to "JMA EEW", "cenc" to "CENC", "swarm" to "Swarm detection",
        "aftershock" to "USGS aftershock", "space" to "NOAA SWPC", "jma-tsunami" to "JMA tsunami", "ssn" to "SSN (Mexico)",
        "nrcan" to "NRCan", "noa" to "NOA (Greece)", "phivolcs" to "PHIVOLCS", "igp" to "IGP (Peru)",
        "geonet-volcano" to "GeoNet volcanoes",
    )

    fun source(name: String): String = SOURCE_LABEL[name] ?: name

    /**
     * The server's `last_error` ("HTTPStatusError: Server error '504 Gateway Time-out' for url ...") said in
     * words. Pure. The text itself stays behind "Show more" (owner rule: no technical text on screen).
     */
    fun sourceError(raw: String): Int {
        val t = raw.lowercase()
        val status = Regex("""(?:error|status|code|http(?:/[0-9.]+)?)[^0-9]{0,3}([45][0-9]{2})(?![0-9])""").find(t)?.groupValues?.get(1)?.toIntOrNull()
        return when {
            "timeout" in t || "timed out" in t || "time-out" in t || status == 504 || status == 408 -> R.string.source_error_timeout
            status == 429 || "too many requests" in t || "rate limit" in t -> R.string.source_error_rate
            status != null && status >= 500 -> R.string.source_error_server
            status != null -> R.string.source_error_refused
            "connect" in t || "dns" in t || "name or service" in t || "unreachable" in t || "ssl" in t || "certificate" in t || "reset" in t -> R.string.source_error_network
            "json" in t || "decode" in t || "parse" in t || "xml" in t || "validation" in t || "keyerror" in t || "valueerror" in t -> R.string.source_error_format
            else -> R.string.source_error_other
        }
    }

    /** The server's own display name when it sent one, this build's table otherwise, the key last. */
    fun source(s: co.soclose.sosforge.core.net.SourceHealth): String =
        s.label?.trim()?.takeIf { it.isNotEmpty() } ?: source(s.name)

    /**
     * USGS PAGER, the agency's own estimate of fatalities and economic losses for a quake: green,
     * yellow, orange, red. The single most decision-relevant field a USGS event carries, and until
     * 0.1.4 it was parsed and never shown. Null for a value we have no words for.
     */
    fun pager(level: String?): Int? = when (level?.lowercase()) {
        "green" -> R.string.pager_green
        "yellow" -> R.string.pager_yellow
        "orange" -> R.string.pager_orange
        "red" -> R.string.pager_red
        else -> null
    }

    /**
     * The keys of `Event.details` this build has words for (backend/app/models/event.py DETAIL_KEYS).
     * Anything not here is shown under its own name by [detailLabel]: a source that declares a new key
     * must still reach the reader, and a figure with an ugly label beats a figure nobody sees.
     */
    val DETAIL_LABEL: Map<String, Int> = mapOf(
        // GDACS: the number that agency exists to compute
        "population_exposed" to R.string.d_population_exposed,
        "source_severity_text" to R.string.d_source_severity,
        // CAP, verbatim from the issuer
        "cap_severity" to R.string.d_cap_severity,
        "cap_urgency" to R.string.d_cap_urgency,
        "cap_certainty" to R.string.d_cap_certainty,
        "issuer" to R.string.d_issuer,
        "message_type" to R.string.d_message_type,
        "onset" to R.string.d_onset,
        // NWS impact-based-warning tags
        "max_wind_gust" to R.string.d_max_wind_gust,
        "max_hail_size" to R.string.d_max_hail_size,
        "tornado_detection" to R.string.d_tornado_detection,
        "thunderstorm_damage_threat" to R.string.d_storm_threat,
        "hail_threat" to R.string.d_hail_threat,
        "wind_threat" to R.string.d_wind_threat,
        "flash_flood_damage_threat" to R.string.d_flood_threat,
        "event_motion" to R.string.d_event_motion,
        // earthquakes, and the USGS aftershock forecast
        "significance" to R.string.d_significance,
        "station_count" to R.string.d_station_count,
        "shindo_max" to R.string.d_shindo_max,
        "probabilities" to R.string.d_probabilities,
        "observed_aftershocks" to R.string.d_observed_aftershocks,
        "advisory_window" to R.string.d_advisory_window,
        "mainshock_magnitude" to R.string.d_mainshock_magnitude,
        // cyclones
        "pressure_mb" to R.string.d_pressure_mb,
        "movement_dir" to R.string.d_movement_dir,
        "movement_speed_kt" to R.string.d_movement_speed,
        "classification" to R.string.d_classification,
        // volcanoes, and the ash plume aviation reads
        "alert_level" to R.string.d_alert_level,
        "color_code" to R.string.d_color_code,
        "observatory" to R.string.d_observatory,
        "top_ft" to R.string.d_plume_top,
        "base_ft" to R.string.d_plume_base,
        // space weather, floods, drought, tsunami
        "peak_kp" to R.string.d_peak_kp,
        "current_g" to R.string.d_current_g,
        "severity_level" to R.string.d_severity_level,
        "river" to R.string.d_river,
        "drought_category" to R.string.d_drought_category,
        "category" to R.string.d_category,
        "centre" to R.string.d_centre,
    )

    /** A detail key in the owner's language, or the key itself made readable ("max_wind_gust"). */
    fun detailLabel(ctx: Context, key: String): String =
        DETAIL_LABEL[key]?.let(ctx::getString)
            ?: key.replace('_', ' ').replaceFirstChar { it.uppercase() }

    /** The 22 blocks of the place report (backend/app/place/), by their own ids. */
    val PLACE_BLOCK: Map<String, Int> = mapOf(
        "alerts_now" to R.string.pb_alerts_now,
        "weather_now" to R.string.pb_weather_now,
        "forecast_hourly" to R.string.pb_forecast_hourly,
        "forecast_daily" to R.string.pb_forecast_daily,
        "wind" to R.string.pb_wind,
        "sea.waves" to R.string.pb_sea_waves,
        "sea.level" to R.string.pb_sea_level,
        "sea.temperature" to R.string.pb_sea_temperature,
        "sea.buoy" to R.string.pb_sea_buoy,
        "air" to R.string.pb_air,
        "pollen" to R.string.pb_pollen,
        "drought" to R.string.pb_drought,
        "fire.hotspots" to R.string.pb_fire_hotspots,
        "fire.danger" to R.string.pb_fire_danger,
        "risk.water" to R.string.pb_risk_water,
        "risk.country" to R.string.pb_risk_country,
        "history.earthquakes" to R.string.pb_history_earthquakes,
        "history.significant_earthquakes" to R.string.pb_history_significant,
        "history.tsunamis" to R.string.pb_history_tsunamis,
        "history.eruptions" to R.string.pb_history_eruptions,
        "history.volcanoes" to R.string.pb_history_volcanoes,
        "history.cyclones" to R.string.pb_history_cyclones,
    )

    /** A block id in the owner's language; a block added after this build keeps its own name. */
    fun placeBlock(ctx: Context, id: String): String =
        PLACE_BLOCK[id]?.let(ctx::getString) ?: id.replace('.', ' ').replace('_', ' ').replaceFirstChar { it.uppercase() }

    /**
     * What kind of time a block's `as_of` is: when it was OBSERVED, when the bulletin was ISSUED, the
     * model RUN it comes from... A forecast dated "2 h ago" and an observation dated "2 h ago" are two
     * different facts, and saying only the age would merge them.
     */
    fun asOfKind(ctx: Context, kind: String?): String = ctx.getString(
        when (kind) {
            "observed" -> R.string.as_of_observed
            "issued" -> R.string.as_of_issued
            "model_run" -> R.string.as_of_model_run
            "valid_for" -> R.string.as_of_valid_for
            "period_start" -> R.string.as_of_period_start
            "through" -> R.string.as_of_through
            "published" -> R.string.as_of_published
            else -> R.string.as_of_live
        },
    )

    /**
     * A context in the language the owner picked in Settings. Before Android 13 the per-app locale only
     * reaches activities; a notification built from the Application context would speak the phone's
     * language instead. This is the one place that fixes it.
     */
    fun localized(ctx: Context): Context {
        val tags = AppCompatDelegate.getApplicationLocales()
        if (tags.isEmpty) return ctx
        val loc: Locale = tags[0] ?: return ctx
        val cfg = Configuration(ctx.resources.configuration)
        cfg.setLocale(loc)
        return ctx.createConfigurationContext(cfg)
    }
}
