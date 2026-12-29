/*
 * SOCLE SoClose, kit Compose. Regles : dev-context/coordination/socle-apps/SOCLE.md.
 * Compile et teste dans ScrapMe (Kotlin 2.2, Compose BOM 2025.10, minSdk 26). Copie-le tel quel, change le paquet.
 * Dependances : compose foundation, ui, animation, material3 (Text, Icon). Ton app a deja une coque conforme ? Garde-la.
 * Police : le kit herite de LocalTextStyle ; donne IBM Plex Sans a MaterialTheme.typography.bodyLarge.
 * Manifeste, sinon le pli recree l'ecran et perd la saisie :
 *   android:configChanges="orientation|screenSize|smallestScreenSize|screenLayout|density|keyboard|keyboardHidden|uiMode"
 *   android:windowSoftInputMode="adjustResize"      (et enableEdgeToEdge() dans l'activite)
 */
package co.soclose.sosforge.socle

import androidx.compose.foundation.layout.widthIn
import android.provider.Settings
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.coerceIn
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import java.util.Calendar
import kotlin.math.roundToInt

/** Les couleurs du socle. Une app qui garde un theme clair fournit le sien par [LocalCouleurs]. */
@Immutable
data class Couleurs(
    val fil: Color, // LA couleur de l'app : le filet sous le titre et la porte active, rien d'autre
    val bg: Color = Color(0xFF05070A),
    val bg1: Color = Color(0xFF0A0D10),
    val bg2: Color = Color(0xFF0E1318),
    val bg3: Color = Color(0xFF121922),
    val t1: Color = Color(0xFFE9EEF2),
    val t2: Color = Color(0xFF97A6B2),
    val t3: Color = Color(0xFF7C8A96),
    val filet: Color = Color(0x21A0B9CD),
    val fort: Color = Color(0x42AAC3D7),
    val ok: Color = Color(0xFF34E5A0),
    val attention: Color = Color(0xFFE8B13A),
    val alerte: Color = Color(0xFFFF5E5E),
    val info: Color = Color(0xFF45C9E6),
)

val LocalCouleurs = staticCompositionLocalOf { Couleurs(fil = Color(0xFFF9A8D4)) }

/** L'app force le calme (telephone modeste) ; « supprimer les animations » du telephone suffit aussi. */
val LocalCalme = staticCompositionLocalOf { false }

private val C: Couleurs @Composable get() = LocalCouleurs.current

/* ---------- 0. la fenetre ---------- */
enum class Menu { Barre, Rail, RailIcones }

fun menuPour(largeur: Dp, hauteur: Dp): Menu = when {
    largeur < 600.dp -> Menu.Barre
    hauteur < 480.dp -> Menu.RailIcones
    else -> Menu.Rail
}

/** La fenetre vivante (pas l'ecran), en dp. */
@Composable
fun fenetre(): DpSize {
    val px = LocalWindowInfo.current.containerSize
    return with(LocalDensity.current) { DpSize(px.width.toDp(), px.height.toDp()) }
}

/** 50 % pour une question, 75 % pour un detail ; planchers de KR pour une fenetre basse. */
fun plafond(hauteur: Dp, question: Boolean): Dp =
    minOf(hauteur * 0.9f, if (question) maxOf(hauteur * 0.5f, 360.dp) else maxOf(hauteur * 0.75f, 480.dp))

/** Le panneau droit d'une fenetre de 600 dp et plus : la moitie de la fenetre, bornee de 380 a 520 dp (752 -> 380, bord a x = 372). */
fun largeurPanneau(largeur: Dp): Dp = (largeur * 0.5f).coerceIn(380.dp, 520.dp)

/** Nouvel essai automatique apres [echecs] lectures ratees de suite : 5, 10, 20, 40, puis 60 s. */
fun delaiReprise(echecs: Int): Long = if (echecs <= 0) 0L else minOf(60_000L, 5_000L shl (echecs - 1).coerceAtMost(4))

/* ---------- 1. la coque ---------- */
enum class Ou { Partout, Barre, Rail }

data class Porte(val id: String, val mot: String, val icone: ImageVector, val ou: Ou = Ou.Partout, val compte: Int = 0, val urgent: Boolean = false)

/**
 * UN Layout pour les deux menus : la page garde sa place dans l'arbre, donc son etat, au pliage.
 * `active` vit chez l'appelant dans un rememberSaveable (ou vient de sa navigation). La barre
 * s'efface pendant la saisie : le clavier prend sa place, la page se cale au-dessus.
 * `tete` : la marque, en haut du rail seulement.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Coque(portes: List<Porte>, active: String?, surChoix: (String) -> Unit, tete: (@Composable () -> Unit)? = null, page: @Composable () -> Unit) {
    val f = fenetre()
    val menu = menuPour(f.width, f.height)
    val barre = menu == Menu.Barre
    // les deux : tant qu'aucun retrait n'est arrive, isImeVisible repond vrai (vu avec foundation du BOM 2025.10) et la barre manquerait
    val cachee = barre && WindowInsets.isImeVisible && WindowInsets.ime.getBottom(LocalDensity.current) > 0
    val vues = portes.filter { it.ou == Ou.Partout || it.ou == (if (barre) Ou.Barre else Ou.Rail) }
    val bords = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    Layout(
        modifier = Modifier.fillMaxSize().background(C.bg),
        content = {
            Box(
                if (barre && !cachee) Modifier.windowInsetsPadding(bords.only(WindowInsetsSides.Horizontal))
                else if (barre) Modifier.windowInsetsPadding(bords.union(WindowInsets.ime).only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))
                else Modifier.windowInsetsPadding(bords.union(WindowInsets.ime).only(WindowInsetsSides.End + WindowInsetsSides.Bottom)),
            ) { page() }
            if (cachee) Box(Modifier)
            else if (barre) {
                Row(Modifier.background(C.bg1).windowInsetsPadding(bords.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal)).height(IntrinsicSize.Min)) {
                    vues.forEach { CasePorte(it, it.id == active, menu, Modifier.weight(1f).fillMaxHeight(), surChoix) }
                }
            } else {
                Column(
                    Modifier.background(C.bg1).windowInsetsPadding(bords.only(WindowInsetsSides.Vertical + WindowInsetsSides.Start))
                        .width(if (menu == Menu.Rail) 120.dp else 68.dp).fillMaxHeight().verticalScroll(rememberScrollState()).padding(bottom = 12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    tete?.invoke()
                    vues.forEach { CasePorte(it, it.id == active, menu, Modifier.fillMaxWidth(), surChoix) }
                }
            }
        },
    ) { (corps, nav), c ->
        val n = nav.measure(if (barre) c.copy(minHeight = 0) else c.copy(minWidth = 0))
        val p = corps.measure(
            if (barre) Constraints.fixed(c.maxWidth, (c.maxHeight - n.height).coerceAtLeast(0))
            else Constraints.fixed((c.maxWidth - n.width).coerceAtLeast(0), c.maxHeight),
        )
        layout(c.maxWidth, c.maxHeight) {
            p.placeRelative(if (barre) 0 else n.width, 0)
            n.placeRelative(0, if (barre) c.maxHeight - n.height else 0)
        }
    }
}

@Composable
private fun CasePorte(p: Porte, on: Boolean, menu: Menu, m: Modifier, surChoix: (String) -> Unit) {
    val barre = menu == Menu.Barre
    val d = LocalDensity.current
    val fil = C.fil
    val dit = if (p.compte > 0) "${p.mot}, ${p.compte}" else p.mot
    Column(
        // hauteur minimum, jamais fixe : un mot agrandi pousse la barre au lieu d'etre rogne
        m.heightIn(min = if (barre) 57.dp else if (menu == Menu.Rail) 64.dp else 48.dp)
            .selectable(selected = on, role = Role.Tab) { surChoix(p.id) }
            .semantics { contentDescription = dit }
            .drawBehind {
                if (on && barre) drawRect(fil, topLeft = Offset(size.width / 2 - 16.dp.toPx(), 0f), size = Size(32.dp.toPx(), 2.dp.toPx()))
                if (on && !barre) drawRect(fil, topLeft = Offset(0f, size.height / 2 - 16.dp.toPx()), size = Size(3.dp.toPx(), 32.dp.toPx()))
            }.padding(horizontal = 1.dp, vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterVertically),
    ) {
        Box {
            Icon(p.icone, null, Modifier.size(22.dp), tint = if (on) C.t1 else C.t3)
            if (p.compte > 0) CompositionLocalProvider(LocalDensity provides Density(d.density, minOf(d.fontScale, 1.1f))) {
                Text(
                    if (p.compte > 99) "99+" else "${p.compte}",
                    Modifier.align(Alignment.TopEnd).offset(12.dp, (-5).dp).background(if (p.urgent) C.alerte else C.info, CircleShape).padding(horizontal = 5.dp),
                    color = Color(0xFF0A0D10), fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.SemiBold,
                )
            }
        }
        if (menu != Menu.RailIcones) CompositionLocalProvider(LocalDensity provides Density(d.density, minOf(d.fontScale, if (barre) 1.1f else 1.5f))) {
            Text(p.mot, color = if (on) C.t1 else C.t3, fontSize = 12.sp, lineHeight = 17.sp, fontWeight = FontWeight.Medium, maxLines = 1, softWrap = false)
        }
    }
}

/* ---------- 2. filtres : UNE ligne qui glisse ---------- */
/** compte null = pas lu : aucun chiffre. `signe` : un dessin a soi a la place de l'icone (il recoit la couleur du mot). */
data class Choix(val id: String, val mot: String, val compte: Int? = null, val icone: ImageVector? = null, val signe: (@Composable (Color) -> Unit)? = null)

/**
 * Toute la largeur de l'ecran. Pose dans une page ou une popup qui a deja sa marge : `marge` = cette
 * marge, la ligne deborde d'autant et reste alignee sur le texte. Le bord fondu dit « il y en a d'autres ».
 */
@Composable
fun Filtres(choix: List<Choix>, actif: String?, surChoix: (String) -> Unit, modifier: Modifier = Modifier, marge: Dp = 0.dp, fond: Color = C.bg) =
    Ligne(choix, setOfNotNull(actif), actif, Role.RadioButton, surChoix, modifier, marge, fond)

/** Plusieurs choix a la fois (des cases) : la meme ligne ; elle se place sur le premier choix actif a l'ouverture, puis ne bouge plus. */
@Composable
fun FiltresMulti(choix: List<Choix>, actifs: Set<String>, surChoix: (String) -> Unit, modifier: Modifier = Modifier, marge: Dp = 0.dp, fond: Color = C.bg) {
    val premier = remember { choix.firstOrNull { it.id in actifs }?.id }
    Ligne(choix, actifs, premier, Role.Checkbox, surChoix, modifier, marge, fond)
}

@Composable
private fun Ligne(choix: List<Choix>, actifs: Set<String>, centre: String?, role: Role, surChoix: (String) -> Unit, modifier: Modifier, marge: Dp, fond: Color) {
    val etat = rememberLazyListState()
    val f = fenetre()
    val calme = calme()
    val i = choix.indexOfFirst { it.id == centre }
    LaunchedEffect(i, f.width, choix.size) {
        if (i < 0) return@LaunchedEffect
        // centre la pastille active : on la rend visible, puis on corrige de sa vraie largeur
        if (etat.layoutInfo.visibleItemsInfo.none { it.index == i }) etat.scrollToItem(i)
        val info = etat.layoutInfo
        val v = info.visibleItemsInfo.firstOrNull { it.index == i } ?: return@LaunchedEffect
        val recul = -((info.viewportEndOffset + info.viewportStartOffset - v.size) / 2)
        if (calme) etat.scrollToItem(i, recul) else etat.animateScrollToItem(i, recul)
    }
    LazyRow(
        modifier.deborde(marge).fillMaxWidth().drawWithContent {
            drawContent()
            val l = 24.dp.toPx()
            if (etat.canScrollBackward) drawRect(Brush.horizontalGradient(listOf(fond, fond.copy(alpha = 0f)), endX = l), size = Size(l, size.height))
            if (etat.canScrollForward) drawRect(Brush.horizontalGradient(listOf(fond.copy(alpha = 0f), fond), startX = size.width - l, endX = size.width), topLeft = Offset(size.width - l, 0f), size = Size(l, size.height))
        },
        etat,
        contentPadding = PaddingValues(horizontal = if (marge > 0.dp) marge else if (f.width < 600.dp) 16.dp else 24.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        itemsIndexed(choix, key = { _, c -> c.id }) { _, c ->
            val on = c.id in actifs
            // 4 dp dessus et dessous, meme quand le grand texte grandit la pastille : deux lignes ne se touchent jamais
            Box(Modifier.heightIn(min = 44.dp).selectable(selected = on, role = role) { surChoix(c.id) }.padding(vertical = 4.dp), contentAlignment = Alignment.Center) {
                Row(
                    Modifier.heightIn(min = 36.dp).background(if (on) C.bg3 else C.bg2, CircleShape).border(1.dp, if (on) C.t1 else C.filet, CircleShape).padding(horizontal = 14.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    c.signe?.invoke(if (on) C.t1 else C.t2)
                    c.icone?.let { Icon(it, null, Modifier.size(16.dp), tint = if (on) C.t1 else C.t2) }
                    Text(
                        if (c.compte == null) c.mot else "${c.mot} ${c.compte}",
                        color = if (on) C.t1 else C.t2, fontSize = 14.sp, lineHeight = 19.sp, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium, maxLines = 1, softWrap = false,
                    )
                }
            }
        }
    }
}

/** Sort de la marge du parent, des deux cotes, sans changer la place prise. */
private fun Modifier.deborde(marge: Dp): Modifier = if (marge <= 0.dp) this else layout { m, c ->
    val b = marge.roundToPx()
    val p = m.measure(c.copy(minWidth = c.maxWidth + 2 * b, maxWidth = c.maxWidth + 2 * b))
    layout(c.maxWidth, p.height) { p.place(-b, 0) }
}

/** 2 ou 3 choix courts dans un formulaire : cote a cote, largeurs egales ; l'un sous l'autre si un mot serait coupe. */
@Composable
fun Segments(choix: List<Choix>, actif: String?, surChoix: (String) -> Unit, modifier: Modifier = Modifier) {
    val forme = RoundedCornerShape(10.dp)
    Layout(modifier = modifier.fillMaxWidth().clip(forme).background(C.bg2).border(1.dp, C.filet, forme), content = {
        choix.forEach { c ->
            val on = c.id == actif
            Box(
                Modifier.heightIn(min = 44.dp).clip(forme)
                    .then(if (on) Modifier.background(C.bg3).border(1.dp, C.t1, forme) else Modifier)
                    .selectable(selected = on, role = Role.RadioButton) { surChoix(c.id) }.padding(horizontal = 6.dp, vertical = 8.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(c.mot, color = if (on) C.t1 else C.t2, fontSize = 14.sp, lineHeight = 19.sp, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium, textAlign = TextAlign.Center)
            }
        }
    }) { cases, c ->
        val n = cases.size.coerceAtLeast(1)
        val w = c.maxWidth / n
        val rang = cases.all { it.minIntrinsicWidth(Constraints.Infinity) <= w }
        val large = if (rang) w else c.maxWidth
        val h = cases.maxOfOrNull { it.minIntrinsicHeight(large) } ?: 0
        val posees = cases.map { it.measure(Constraints(minWidth = large, maxWidth = large, minHeight = h)) }
        val haut = posees.maxOfOrNull { it.height } ?: 0
        layout(c.maxWidth, if (rang) haut else posees.sumOf { it.height }) {
            var y = 0
            posees.forEachIndexed { k, p ->
                if (rang) p.placeRelative(k * w, 0) else { p.placeRelative(0, y); y += p.height }
            }
        }
    }
}

/* ---------- 3. popup ---------- */
const val POPUP = "popup"

/**
 * Feuille en bas sous 600 dp, panneau a droite au-dessus ; dans les deux cas la hauteur de son contenu, entre les
 * barres du systeme (la barre des taches du Fold ouvert) et le clavier. Seul `corps` defile ; `pied` reste visible, au-dessus du
 * clavier. S'il reste moins de 240 dp, titre et pied defilent avec le corps (sinon le champ n'a plus de place).
 * L'appelant garde `ouverte` et la saisie dans des rememberSaveable. Retour Android = surFermer. Une popup a la fois.
 * Sans `pied` (une liste de gestes), la croix `motFermer` se met a cote du titre.
 */
@Composable
fun Popup(
    titre: String,
    surFermer: () -> Unit,
    question: Boolean = false,
    fermable: Boolean = true,
    motFermer: String = "Close",
    pied: (@Composable RowScope.() -> Unit)? = null,
    corps: @Composable ColumnScope.() -> Unit,
) {
    val f = fenetre() // lu AVANT le Dialog : la fenetre de l'app, pas celle de la popup
    val large = f.width >= 600.dp
    val texte = LocalDensity.current // lu AVANT aussi : un Dialog repart de la densite du systeme et oubliait la taille de texte choisie dans l'app
    val calme = calme()
    val fermer = { if (fermable) surFermer() }
    Dialog(fermer, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) { CompositionLocalProvider(LocalDensity provides texte) {
        // le voile est le notre : sans ca le systeme en ajoute un second
        (LocalView.current.parent as? DialogWindowProvider)?.window?.let { w -> SideEffect { w.setDimAmount(0f) } }
        var dy by remember { mutableFloatStateOf(0f) }
        val px = LocalDensity.current.density
        val entree = remember { Animatable(if (calme) 0f else 1f) }
        LaunchedEffect(Unit) { entree.animateTo(0f, tween(240)) }
        BoxWithConstraints(
            Modifier.fillMaxSize().background(Color(0xB305070A)).pointerInput(fermable) { detectTapGestures { fermer() } }.imePadding()
                .then(if (large) Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Vertical)).padding(vertical = 8.dp) else Modifier),
            contentAlignment = if (large) Alignment.CenterEnd else Alignment.BottomCenter,
        ) {
            val serre = maxHeight < 240.dp
            val forme = if (large) RoundedCornerShape(topStart = 14.dp, bottomStart = 14.dp) else RoundedCornerShape(topStart = 14.dp, topEnd = 14.dp)
            // the height of its words, never an empty panel under them
            val taille = (if (large) Modifier.width(largeurPanneau(f.width)) else Modifier.fillMaxWidth()).heightIn(max = plafond(f.height, question))
            Column(
                Modifier.graphicsLayer {
                    translationY = dy + if (large) 0f else entree.value * 40.dp.toPx()
                    translationX = if (large) entree.value * 40.dp.toPx() else 0f
                    alpha = 1f - entree.value
                }.then(taille).testTag(POPUP).clip(forme).background(C.bg1).border(1.dp, C.fort, forme)
                    .pointerInput(Unit) { detectTapGestures { } } // un tap dans la popup ne la ferme pas
                    .windowInsetsPadding(WindowInsets.safeDrawing.only(if (large) WindowInsetsSides.End else WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal))
                    .then(if (serre) Modifier.verticalScroll(rememberScrollState()) else Modifier)
                    .padding(start = 20.dp, end = 20.dp, top = if (large) 24.dp else 0.dp, bottom = if (serre) 8.dp else 20.dp),
            ) {
                if (!large) Box(
                    Modifier.fillMaxWidth().height(if (serre) 24.dp else 32.dp).draggable(
                        rememberDraggableState { dy = (dy + it).coerceAtLeast(0f) }, Orientation.Vertical,
                        onDragStopped = { v -> if (fermable && (dy > 80 * px || v > 1200 * px)) surFermer() else dy = 0f },
                    ),
                    contentAlignment = Alignment.Center,
                ) { Box(Modifier.size(36.dp, 4.dp).background(C.fort, CircleShape)) }
                Row(Modifier.fillMaxWidth().padding(bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(titre, Modifier.weight(1f).semantics { heading() }, color = C.t1, fontSize = 22.sp, lineHeight = 26.sp, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (pied == null) Box(
                        Modifier.size(44.dp).clip(CircleShape).clickable(enabled = fermable, role = Role.Button, onClick = surFermer).semantics { contentDescription = motFermer },
                        contentAlignment = Alignment.Center,
                    ) { Text("✕", color = C.t2, fontSize = 18.sp, lineHeight = 22.sp) }
                }
                Column(
                    (if (serre) Modifier else Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(12.dp), content = corps,
                )
                // dans le panneau droit, les boutons du pied font 320 dp au plus a eux deux
                if (pied != null) Row((if (large) Modifier.widthIn(max = 320.dp) else Modifier).fillMaxWidth().padding(top = if (serre) 12.dp else 20.dp).height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(12.dp), content = pied)
            }
        }
    } }
}

/** Dans le pied : Bouton("Cancel", Modifier.weight(1f).fillMaxHeight()) { ... }. Annuler d'abord ; danger = contour rouge. */
@Composable
fun Bouton(
    mot: String,
    modifier: Modifier = Modifier,
    principal: Boolean = false,
    danger: Boolean = false,
    actif: Boolean = true,
    occupe: Boolean = false,
    icone: ImageVector? = null,
    surAppui: () -> Unit,
) {
    val forme = RoundedCornerShape(10.dp)
    val encre = if (principal) C.bg1 else if (danger) C.alerte else C.t1
    Row(
        modifier.heightIn(min = 44.dp).alpha(if (actif) 1f else 0.45f).clip(forme).background(if (principal) C.t1 else Color.Transparent)
            .border(1.dp, if (danger) C.alerte else if (principal) C.t1 else C.fort, forme)
            .clickable(enabled = actif && !occupe, role = Role.Button, onClick = surAppui).padding(horizontal = 16.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally), verticalAlignment = Alignment.CenterVertically,
    ) {
        if (occupe) CircularProgressIndicator(Modifier.size(18.dp), color = encre, strokeWidth = 2.dp)
        else if (icone != null) Icon(icone, null, Modifier.size(18.dp), tint = encre)
        Text(mot, color = encre, fontSize = 16.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center, modifier = Modifier.weight(1f, fill = false))
    }
}

/* ---------- 4. carte de suivi facon ForgeNode ---------- */
enum class Etat(val forme: String) { Ok("●"), Travail("◐"), Attention("▲"), Alerte("■"), Inconnu("○") }

@Composable
fun Etat.ton(): Color = when (this) {
    Etat.Ok -> C.ok
    Etat.Travail -> C.info
    Etat.Attention -> C.attention
    Etat.Alerte -> C.alerte
    Etat.Inconnu -> C.t3
}

/** valeur null = pas lue : « -- » et trait vide, jamais 0. */
data class Mesure(val nom: String, val valeur: Float?, val attention: Float = Float.MAX_VALUE, val alerte: Float = Float.MAX_VALUE)

@Composable
fun Jauge(m: Mesure, modifier: Modifier = Modifier) {
    val v = m.valeur
    val ton = if (v == null || v < m.attention) C.t2 else if (v >= m.alerte) C.alerte else C.attention
    Column(modifier.semantics { stateDescription = if (v == null) "--" else "${v.roundToInt()} %" }, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(m.nom, Modifier.weight(1f), color = C.t2, fontSize = 13.sp, lineHeight = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(if (v == null) "--" else "${v.roundToInt()} %", color = C.t1, fontSize = 13.sp, lineHeight = 17.sp)
        }
        Box(Modifier.fillMaxWidth().height(5.dp).clip(RoundedCornerShape(3.dp)).background(C.filet)) {
            Box(Modifier.fillMaxWidth(((v ?: 0f) / 100f).coerceIn(0f, 1f)).fillMaxHeight().background(ton))
        }
    }
}

/** `surAppui` null = la chose n'a pas de detail : pas de chevron, rien a toucher. `geste` : un interrupteur a droite du nom. */
@Composable
fun CarteSuivi(
    nom: String,
    role: String?,
    etat: Etat,
    etatMot: String,
    vu: String?,
    icone: ImageVector,
    modifier: Modifier = Modifier,
    mesures: List<Mesure> = emptyList(),
    surAppui: (() -> Unit)? = null,
    geste: (@Composable () -> Unit)? = null,
    tuiles: (@Composable ColumnScope.() -> Unit)? = null,
) {
    val forme = RoundedCornerShape(14.dp)
    val ton = etat.ton()
    Column(
        modifier.fillMaxWidth().clip(forme).background(C.bg2).border(1.dp, C.filet, forme)
            .drawBehind { drawRect(ton, size = Size(3.dp.toPx(), size.height)) }
            .then(if (surAppui != null) Modifier.clickable(role = Role.Button, onClick = surAppui) else Modifier).padding(start = 17.dp, top = 14.dp, end = 14.dp, bottom = 14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Box(Modifier.size(34.dp).border(1.dp, ton, CircleShape), contentAlignment = Alignment.Center) { Icon(icone, null, Modifier.size(18.dp), tint = ton) }
            Column(Modifier.weight(1f)) {
                Text(nom, color = C.t1, fontSize = 17.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (!role.isNullOrBlank()) Text(role, color = C.t2, fontSize = 13.sp, lineHeight = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (geste != null) geste() else if (surAppui != null) Text("›", color = C.t3, fontSize = 18.sp)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("${etat.forme} $etatMot", Modifier.weight(1f), color = ton, fontSize = 13.sp, lineHeight = 17.sp, fontWeight = FontWeight.SemiBold)
            if (vu != null) Text(vu, Modifier.weight(1f, fill = false), color = C.t2, fontSize = 13.sp, lineHeight = 17.sp, textAlign = TextAlign.End)
        }
        mesures.chunked(2).forEach { deux -> Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) { deux.forEach { Jauge(it, Modifier.weight(1f)) } } }
        tuiles?.invoke(this)
    }
}

/** Attente : la forme de ce qui arrive, qui respire (1,2 s), jamais une roue nue. */
@Composable
fun Squelette(modifier: Modifier = Modifier, lignes: Int = 3) {
    val a = if (calme()) 0.7f else {
        val t = rememberInfiniteTransition(label = "squelette")
        t.animateFloat(0.45f, 1f, infiniteRepeatable(tween(600), RepeatMode.Reverse), label = "souffle").value
    }
    Column(modifier.fillMaxWidth().alpha(a), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        repeat(lignes) {
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.bg2).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(Modifier.fillMaxWidth(0.55f).height(14.dp).background(C.fort, RoundedCornerShape(7.dp)))
                Box(Modifier.fillMaxWidth(0.85f).height(10.dp).background(C.filet, RoundedCornerShape(5.dp)))
            }
        }
    }
}

/* ---------- 5. ciel Sentinel House ---------- */
enum class Scene(val dose: Float) { Aube(.19f), Jour(.17f), Crepuscule(.19f), Nuit(.18f) }

fun scenePour(h: Int): Scene = when (h) {
    in 5..7 -> Scene.Aube
    in 8..17 -> Scene.Jour
    in 18..20 -> Scene.Crepuscule
    else -> Scene.Nuit
}

/** Premier enfant de la page. Fixe, sans minuterie. `image` rend R.drawable.* (webp dans drawable-nodpi). */
@Composable
fun Ciel(image: (Scene) -> Int, modifier: Modifier = Modifier) {
    val scene = remember { scenePour(Calendar.getInstance().get(Calendar.HOUR_OF_DAY)) }
    val bg = C.bg
    Image(
        painterResource(image(scene)), null, contentScale = ContentScale.Crop,
        modifier = modifier.fillMaxSize().alpha(scene.dose).drawWithContent {
            drawContent()
            drawRect(Brush.verticalGradient(0f to bg.copy(alpha = 0f), .30f to bg.copy(alpha = 0f), .62f to bg.copy(alpha = .92f), .80f to bg))
            drawRect(Brush.horizontalGradient(0f to bg.copy(alpha = .9f), .38f to bg.copy(alpha = .55f), .70f to bg.copy(alpha = .08f)))
        },
    )
}

/** « Supprimer les animations » du telephone, ou [LocalCalme]. */
@Composable
fun calme(): Boolean {
    val r = LocalContext.current.contentResolver
    return LocalCalme.current || remember { Settings.Global.getFloat(r, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f }
}
