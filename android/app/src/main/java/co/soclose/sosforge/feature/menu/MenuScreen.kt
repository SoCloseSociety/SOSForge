package co.soclose.sosforge.feature.menu

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.RestartAlt
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import co.soclose.sosforge.R
import co.soclose.sosforge.feature.settings.TextSizeChoice
import co.soclose.sosforge.ui.kit.Card
import co.soclose.sosforge.ui.kit.PageHero
import co.soclose.sosforge.ui.kit.Section
import co.soclose.sosforge.ui.nav.Routes
import co.soclose.sosforge.ui.theme.Sos
import co.soclose.sosforge.ui.theme.Space

/** Menu (closed screen only): every page that is not a door of the bar, then the text size. No figure lives here. */
@Composable
fun MenuScreen(onOpen: (String) -> Unit, onSetup: () -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = Space.gutter, vertical = Space.s)) {
        PageHero(
            title = stringResource(R.string.tab_menu),
            trailing = { Image(painterResource(R.drawable.ic_mark), null, Modifier.size(36.dp).clip(RoundedCornerShape(9.dp))) },
        )
        Card(padding = false) {
            Entry(Icons.Outlined.Sensors, stringResource(R.string.tab_sources), stringResource(R.string.menu_sources_note)) { onOpen(Routes.SOURCES) }
            Entry(Icons.Outlined.Settings, stringResource(R.string.tab_settings), stringResource(R.string.menu_settings_note)) { onOpen(Routes.SETTINGS) }
            Entry(Icons.Outlined.RestartAlt, stringResource(R.string.set_run_setup), stringResource(R.string.menu_setup_note), onSetup)
        }
        Section(stringResource(R.string.set_text_size)) { Card { TextSizeChoice() } }
        Text(stringResource(R.string.about_credit), style = Sos.type.meta, color = Sos.colors.t3, modifier = Modifier.padding(vertical = Space.l))
    }
}

@Composable
private fun Entry(icon: ImageVector, title: String, note: String, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().defaultMinSize(minHeight = 64.dp).clickable(role = Role.Button, onClick = onClick).padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.m),
    ) {
        Box(Modifier.size(36.dp).background(Sos.colors.bg4, RoundedCornerShape(Space.radiusSmall)), contentAlignment = Alignment.Center) {
            Icon(icon, null, Modifier.size(20.dp), tint = Sos.colors.t1)
        }
        Column(Modifier.weight(1f)) {
            Text(title, style = Sos.type.bodyStrong, color = Sos.colors.t1)
            Text(note, style = Sos.type.small, color = Sos.colors.t2)
        }
        Text("\u203A", style = Sos.type.heading, color = Sos.colors.t3)
    }
}
