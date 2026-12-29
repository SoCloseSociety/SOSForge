package co.soclose.sosforge.feature.detail

import co.soclose.sosforge.ui.kit.windowDp
import co.soclose.sosforge.ui.kit.Breakpoints
import co.soclose.sosforge.ui.kit.readingColumn
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.widthIn
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.Map
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Fmt
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.feed.isCurrentAlert
import co.soclose.sosforge.core.feed.isEnded
import co.soclose.sosforge.core.geo.Geo
import co.soclose.sosforge.core.live.Link
import co.soclose.sosforge.core.net.GuidanceLine
import co.soclose.sosforge.core.net.Kind
import co.soclose.sosforge.core.net.SosEvent
import co.soclose.sosforge.feature.common.FeedStatusRules
import co.soclose.sosforge.feature.common.Known
import co.soclose.sosforge.feature.common.rememberLink
import co.soclose.sosforge.ui.kit.BackRow
import co.soclose.sosforge.ui.kit.Card
import co.soclose.sosforge.ui.kit.KeyValue
import co.soclose.sosforge.ui.kit.LinkText
import co.soclose.sosforge.ui.kit.LoadingState
import co.soclose.sosforge.ui.kit.MetaRow
import co.soclose.sosforge.ui.kit.PrimaryButton
import co.soclose.sosforge.ui.kit.ScreensMode
import co.soclose.sosforge.ui.kit.SecondaryButton
import co.soclose.sosforge.ui.kit.Section
import co.soclose.sosforge.ui.kit.SeverityBadge
import co.soclose.sosforge.ui.kit.ShowMore
import co.soclose.sosforge.ui.kit.StateBlock
import co.soclose.sosforge.ui.kit.StatusPill
import co.soclose.sosforge.ui.kit.TextAction
import co.soclose.sosforge.ui.kit.Tone
import co.soclose.sosforge.ui.kit.rememberNow
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space
import java.net.URLEncoder

/** The web's deep link (frontend/src/deeplink.ts: `#e/<encoded id>`), so a shared link opens the same event. */
fun eventLink(origin: String, id: String): String = origin.trimEnd('/') + "/#e/" + URLEncoder.encode(id, "UTF-8").replace("+", "%20")

fun openUrl(ctx: Context, url: String) {
    if (!url.startsWith("https://") && !url.startsWith("http://")) return
    try {
        ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
        // no browser: nothing to open, nothing to break
    }
}

/**
 * One event: what, where, when (server clock), how far from each place, what the agency says to do,
 * what to do before / during / after (official sources), and who reported it. ONE primary action:
 * show it on the map. A withdrawn event says so instead of showing stale data.
 */
@Composable
fun EventDetail(id: String, onBack: () -> Unit, onMap: () -> Unit, showBack: Boolean = true, pane: Boolean = false) {
    // alone on an unfolded screen: a reading column, and its two buttons kept left of the fold
    val wide = !pane && windowDp().first >= Breakpoints.RAIL_DP
    val ctx = LocalContext.current
    val app = ctx.app
    val feed by app.feed.collectAsStateWithLifecycle()
    val places by app.prefs.places.collectAsStateWithLifecycle()
    val guidance by app.guidance.collectAsStateWithLifecycle()
    val version by app.version.collectAsStateWithLifecycle()
    val deviceNow = rememberNow(1_000L)
    val now = feed.serverNow(deviceNow)
    val link = rememberLink()
    val world by app.world.collectAsStateWithLifecycle()
    // an event opened from the world list (a zoned server) is not in the zoned feed
    val e = feed.byId(id) ?: world?.events?.firstOrNull { it.id == id }
    // no zone to listen to: the only place this event can come from is the world list, read once here
    val zonedWorld = version?.wsScope == true && link == Link.NOT_WANTED
    LaunchedEffect(id, zonedWorld) { if (e == null && zonedWorld && !ScreensMode.on) app.refreshWorld() }
    LaunchedEffect(version) { if (guidance == null && version != null) app.refreshGuidance() }

    Column(Modifier.fillMaxHeight().readingColumn().fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = Space.gutter, vertical = Space.s)) {
        if (showBack) {
            BackRow(onBack)
        }
        if (e == null) {
            // "withdrawn" is a claim about the source: only a feed that was really read may make it
            when (if (zonedWorld) FeedStatusRules.known(world?.at, world?.error != null, deviceNow) else FeedStatusRules.known(link, feed)) {
                Known.YES -> StateBlock(stringResource(R.string.detail_gone_title), body = stringResource(R.string.detail_gone_body), icon = Icons.Outlined.WarningAmber)
                Known.NO -> StateBlock(stringResource(R.string.detail_unread_title), body = stringResource(R.string.detail_unread_body), icon = Icons.Outlined.CloudOff, tone = Tone.WATCH)
                Known.LOADING -> LoadingState()
            }
            return@Column
        }
        Header(e, now)
        Spacer(Modifier.height(Space.l))
        // wraps at Extra large on the 360 dp cover instead of pushing Share off the card
        MetaRow(if (wide) Modifier.widthIn(max = 212.dp) else Modifier) {
            PrimaryButton(stringResource(R.string.detail_show_map), onMap, enabled = e.hasPosition, icon = Icons.Outlined.Map)
            SecondaryButton(stringResource(R.string.detail_share), { share(ctx, e, app.prefs.origin.value) }, icon = Icons.Outlined.Share)
        }

        Section(stringResource(R.string.detail_where)) {
            Card {
                Text(e.displayPlace, style = Sos.type.bodyStrong, color = Sos.colors.t1)
                e.region?.takeIf { it.isNotBlank() && it != e.place }?.let { Text(it, style = Sos.type.small, color = Sos.colors.t2) }
                // the ISO code first (it is what a flag and a translation need), then the name the
                // source published: half the traps in CLAUDE.md are feeds that name a country and
                // never code it, and such an event showed no country at all until 0.1.4
                val country = Fmt.country(e.countryCode, LocalConfiguration.current.locales[0]) ?: e.countryName
                if (country != null) KeyValue(stringResource(R.string.detail_country), listOfNotNull(Fmt.flag(e.countryCode), country).joinToString(" "))
                if (e.hasPosition) KeyValue(stringResource(R.string.detail_position), Fmt.latLon(e.lat!!, e.lon!!))
                else if (e.boxOf == null) Text(stringResource(R.string.detail_no_position), style = Sos.type.small, color = Sos.colors.t3)
                // the warned AREA, when the source published a shape: the box is what the alerting
                // rule matches on, so it is said here rather than hidden behind the centre point
                e.boxOf?.let { b ->
                    KeyValue(
                        stringResource(R.string.detail_area),
                        Fmt.latLon(b[1], b[0]) + "  ·  " + Fmt.latLon(b[3], b[2]),
                    )
                }
                e.depthKm?.let { KeyValue(stringResource(R.string.detail_depth), Fmt.km(ctx, it)) }
            }
        }

        Numbers(e, now)

        if (places.isNotEmpty()) {
            Section(stringResource(R.string.detail_from_places)) {
                Card {
                    places.forEach { p ->
                        val d = Geo.distanceKm(p, e)
                        val inside = d != null && d <= Geo.reachKm(p, e)
                        KeyValue(
                            p.name,
                            when {
                                d == null && p.countryWide && p.countryCode != null && p.countryCode.equals(e.countryCode, ignoreCase = true) ->
                                    stringResource(R.string.detail_country_wide, Fmt.country(e.countryCode, LocalConfiguration.current.locales[0]) ?: p.countryCode)
                                d == null -> stringResource(R.string.detail_distance_unknown)
                                inside -> stringResource(R.string.detail_inside, Fmt.km(ctx, d))
                                else -> stringResource(R.string.detail_outside, Fmt.km(ctx, d), p.radiusKm)
                            },
                            valueColor = if (inside) Sos.colors.t1 else Sos.colors.t2,
                        )
                    }
                }
            }
        }

        Section(stringResource(R.string.detail_todo)) {
            Card {
                val resp = Words.response(e.responseType)
                if (resp != null) Text(stringResource(resp), style = Sos.type.heading, color = Sos.colors.t1)
                else if (!e.responseType.isNullOrBlank()) Text(e.responseType, style = Sos.type.heading, color = Sos.colors.t1)
                if (!e.instruction.isNullOrBlank()) {
                    Spacer(Modifier.height(Space.xs))
                    ShowMore(co.soclose.sosforge.core.net.Entities.decode(e.instruction), collapsedLines = 4, color = Sos.colors.t1)
                }
                if (!e.description.isNullOrBlank()) {
                    Spacer(Modifier.height(Space.s))
                    ShowMore(co.soclose.sosforge.core.net.Entities.decode(e.description), collapsedLines = 3)
                }
                if (resp == null && e.responseType.isNullOrBlank() && e.instruction.isNullOrBlank() && e.description.isNullOrBlank()) {
                    Text(stringResource(R.string.detail_no_instruction), style = Sos.type.small, color = Sos.colors.t3)
                }
                if (e.waveMaxM != null) KeyValue(stringResource(R.string.detail_wave_max), "%.1f m".format(e.waveMaxM) + (e.waveMaxSite?.let { " · $it" } ?: ""))
                if (e.waveEta != null) KeyValue(stringResource(R.string.detail_wave_eta), (e.waveEtaSite?.let { "$it · " } ?: "") + e.waveEta)
            }
        }

        Section(stringResource(R.string.detail_guidance)) {
            val g = guidance?.of(e.kind) ?: if (e.tsunami) guidance?.of(Kind.TSUNAMI.key) else null
            if (g == null) {
                Text(
                    stringResource(if (version?.has(co.soclose.sosforge.core.net.ApiVersion.GUIDANCE) == true) R.string.detail_guidance_none_kind else R.string.detail_guidance_absent),
                    style = Sos.type.small, color = Sos.colors.t3,
                )
            } else {
                Phase(stringResource(R.string.phase_before), g.before)
                Phase(stringResource(R.string.phase_during), g.during)
                Phase(stringResource(R.string.phase_after), g.after)
            }
        }

        Section(stringResource(R.string.detail_sources)) {
            Card {
                KeyValue(stringResource(R.string.detail_reported_by), Words.source(e.source))
                val also = e.clusterId?.let { feed.clusterSources[it] }.orEmpty().filter { it != e.source }.map { Words.source(it) }
                if (also.isNotEmpty()) KeyValue(stringResource(R.string.detail_also), also.joinToString(", "))
                e.timeMs?.let { KeyValue(stringResource(R.string.detail_time_utc), Fmt.utc(it)) }
                // the agency's own id: what you quote when you call them
                e.sourceId.takeIf { it.isNotBlank() }?.let { KeyValue(stringResource(R.string.detail_source_id), it) }
                if (e.revision > 0) KeyValue(stringResource(R.string.detail_revision), e.revision.toString())
                co.soclose.sosforge.core.net.Iso.ms(e.updatedAt)?.let {
                    KeyValue(stringResource(R.string.detail_updated), Fmt.age(ctx, (now - it) / 1000))
                }
                co.soclose.sosforge.core.net.Iso.ms(e.receivedAt)?.let {
                    KeyValue(stringResource(R.string.detail_received), Fmt.age(ctx, (now - it) / 1000))
                }
                e.url?.takeIf { it.startsWith("http") }?.let { u -> TextAction(stringResource(R.string.detail_official), { openUrl(ctx, u) }) }
            }
        }
        Spacer(Modifier.height(Space.xxl))
    }
}

/**
 * The figures that already arrive on every event and that no screen showed until 0.1.4.
 *
 * `alert` is the USGS PAGER level, the agency's own estimate of fatalities and economic losses, and
 * the single most decision-relevant field a USGS quake carries. `intensity_mmi` is what the shaking
 * FELT like, which is more use to a person than a magnitude. `expires` was a boolean "Ended" pill,
 * while the most asked question about a warning in force is when it ends.
 */
@Composable
private fun Numbers(e: SosEvent, now: Long) {
    val ctx = LocalContext.current
    val pager = Words.pager(e.alert)
    val details = remember(e.details) { co.soclose.sosforge.core.net.Details.read(e.details) }
    val expires = e.expiresMs
    val has = pager != null || !e.alert.isNullOrBlank() || e.intensityMmi != null || e.intensityCdi != null ||
        e.feltReports != null || expires != null || details.isNotEmpty()
    if (!has) return
    Section(stringResource(R.string.detail_numbers)) {
        Card {
            // `alert` is the USGS PAGER colour ONLY when it IS one of the four colours. Measured on
            // production on 2026-12-20: not one of 300 events carried a colour, and the field held
            // each source's own word instead (Meteoalarm "Severe", NWS "expected" / "immediate" /
            // "future", JMA "shindo 1", WMO "landslide warning", "ash", "swarm"). Labelling those
            // "PAGER level" would be this product telling a reader something the agency never said.
            if (pager != null) {
                KeyValue(
                    stringResource(R.string.detail_pager),
                    stringResource(pager),
                    valueColor = when (e.alert?.lowercase()) {
                        "red" -> Sos.colors.red
                        "orange" -> Sos.colors.amber
                        else -> null
                    },
                )
                Text(stringResource(R.string.detail_pager_note), style = Sos.type.meta, color = Sos.colors.t3)
            } else if (!e.alert.isNullOrBlank()) {
                KeyValue(stringResource(R.string.detail_alert_word), e.alert)
            }
            e.intensityMmi?.let { KeyValue(stringResource(R.string.detail_mmi), Fmt.magnitude(it)) }
            e.intensityCdi?.let { KeyValue(stringResource(R.string.detail_cdi), Fmt.magnitude(it)) }
            e.feltReports?.let { KeyValue(stringResource(R.string.detail_felt), it.toString()) }
            if (expires != null) {
                // an END TIME, not a boolean: "in 2 h" while it runs, "2 h ago" once it is over
                KeyValue(
                    stringResource(if (expires > now) R.string.detail_expires else R.string.detail_expired),
                    Fmt.age(ctx, (now - expires) / 1000) + " · " + Fmt.utc(expires),
                )
            }
            details.forEach { d ->
                if (d.rows.isEmpty()) {
                    KeyValue(Words.detailLabel(ctx, d.key), d.value)
                } else {
                    Text(Words.detailLabel(ctx, d.key), style = Sos.type.small, color = Sos.colors.t2)
                    ShowMore(d.rows.joinToString("\n"), collapsedLines = 3, mono = true)
                }
            }
        }
    }
}

@Composable
private fun Header(e: SosEvent, now: Long) {
    val ctx = LocalContext.current
    MetaRow {
        SeverityBadge(e.severityOf, pill = true)
        Text(stringResource(Words.kind(e.kindOf)), style = Sos.type.label, color = Sos.colors.t2)
        if (e.tsunami && e.kindOf != Kind.TSUNAMI) StatusPill(stringResource(R.string.tag_tsunami), Tone.ALERT)
        when {
            e.isEnded(now) -> StatusPill(stringResource(R.string.tag_ended), Tone.NEUTRAL)
            e.isUpcoming(now) -> StatusPill(stringResource(R.string.tag_upcoming), Tone.INFO)
            e.isCurrentAlert(now) -> StatusPill(stringResource(R.string.tag_running), Tone.INFO)
        }
    }
    Spacer(Modifier.height(Space.s))
    Text(e.displayPlace, style = Sos.type.display, color = Sos.colors.t1, modifier = Modifier.semantics { heading() })
    if (e.magnitude != null) {
        Text(
            "M" + Fmt.magnitude(e.magnitude) + (e.magType?.let { " $it" } ?: ""),
            style = Sos.type.figure, color = Sos.colors.sev.of(e.severityOf),
        )
    }
    val t = e.timeMs
    if (t != null) {
        Text(
            Fmt.age(ctx, (now - t) / 1000) + " · " + Fmt.utc(t) + " · " + stringResource(R.string.detail_local, Fmt.localClock(t)),
            style = Sos.type.meta, color = Sos.colors.t3,
        )
    }
    if (e.isEnded(now)) {
        Spacer(Modifier.height(Space.xs))
        Text(stringResource(R.string.detail_ended), style = Sos.type.small, color = Sos.colors.t2)
    }
    if (e.preliminary) {
        Spacer(Modifier.height(Space.xs))
        Text(stringResource(R.string.detail_preliminary), style = Sos.type.small, color = Sos.colors.t2)
    }
}

@Composable
private fun Phase(title: String, lines: List<GuidanceLine>) {
    if (lines.isEmpty()) return
    val ctx = LocalContext.current
    var all by rememberSaveable(title) { mutableStateOf(false) }
    val shown = remember(lines, all) { if (all) lines else lines.take(3) }
    Card(Modifier.padding(bottom = Space.s)) {
        Text(title, style = Sos.type.heading, color = Sos.colors.t1)
        shown.forEach { l ->
            Spacer(Modifier.height(Space.s))
            Row {
                Text("•", style = Sos.type.body, color = Sos.colors.t3)
                Spacer(Modifier.width(Space.s))
                Column(Modifier.weight(1f)) {
                    Text(l.text, style = Sos.type.body, color = Sos.colors.t1)
                    if (l.url != null) {
                        LinkText(
                            stringResource(R.string.guidance_source, l.source ?: Uri.parse(l.url).host ?: l.url),
                            { openUrl(ctx, l.url) },
                        )
                    }
                }
            }
        }
        if (lines.size > 3) TextAction(stringResource(if (all) R.string.show_less else R.string.show_more), { all = !all })
    }
}

private fun share(ctx: Context, e: SosEvent, origin: String) {
    val sev = ctx.getString(Words.severity(e.severityOf))
    val kind = ctx.getString(Words.kind(e.kindOf))
    val time = e.timeMs?.let { Fmt.utc(it) } ?: ""
    val mag = e.magnitude?.let { " M" + Fmt.magnitude(it) } ?: ""
    val text = "$sev · $kind$mag · ${e.displayPlace} · $time\n${eventLink(origin, e.id)}"
    val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)
    try {
        ctx.startActivity(Intent.createChooser(send, null).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
    }
}
