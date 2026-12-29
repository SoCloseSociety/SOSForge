package co.soclose.sosforge.ui.kit

// Kit: GStatsForge android 0.2.4 (GStats commit cdb56f0), ui/kit/Buttons.kt. Kept: PrimaryButton,
// SecondaryButton, TextAction. Dropped: HoldToConfirmButton (nothing here is destructive enough).
// Changed: a label may wrap onto two lines (no fixed height on text: GStats lesson), 48 dp targets.

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import co.soclose.sosforge.socle.Bouton
import co.soclose.sosforge.ui.theme.Sos


/** The ONE primary action of a screen, filled with the text colour (the shared kit's button). */
@Composable
fun PrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    loading: Boolean = false,
    icon: ImageVector? = null,
) {
    Bouton(text, modifier, principal = true, actif = enabled, occupe = loading, icone = icon, surAppui = onClick)
}

/** Any other action: a quiet outlined button; [danger] outlines it in red. */
@Composable
fun SecondaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: ImageVector? = null,
    danger: Boolean = false,
) {
    Bouton(text, modifier, danger = danger, actif = enabled, icone = icon, surAppui = onClick)
}

/**
 * A link that may be long ("Source: Ready.gov (FEMA) -- Floods"): it WRAPS, up to three lines, instead
 * of being cut mid-word like a one-line action would be. 48 dp tall at least.
 */
@Composable
fun LinkText(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, color: Color? = null) {
    Box(
        modifier
            .defaultMinSize(minHeight = 48.dp)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(vertical = 4.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        Text(text, style = Sos.type.small, color = color ?: Sos.colors.cyan, maxLines = 3, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
    }
}

/** An inline text action, 48 dp tall for the touch target. One or two words: it never breaks inside a word. */
@Composable
fun TextAction(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, color: Color? = null) {
    Box(
        modifier
            .defaultMinSize(minWidth = 44.dp, minHeight = 48.dp)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 4.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        Text(text, style = Sos.type.label, color = color ?: Sos.colors.cyan, maxLines = 1, softWrap = false)
    }
}
