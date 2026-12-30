package co.soclose.sosforge.socle

// Regle du socle, section 14 (owner 30/12/2026) : une page s'ouvre en HAUT ; au clavier, le champ touche
// vient au milieu de la place qui reste. Meme fichier dans ScrapMe et SOSForge, seul le paquet change.

import androidx.compose.animation.core.animate
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.gestures.BringIntoViewSpec
import androidx.compose.foundation.gestures.LocalBringIntoViewSpec
import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import kotlin.coroutines.cancellation.CancellationException
import kotlin.math.abs
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

/* ---------- ouverture ---------- */

/**
 * Combien de fois chaque page a ete OUVERTE. La navigation rend a une page l'etat qu'elle avait, sa position
 * comprise : juste pour Retour, faux pour une porte. Une ouverture de plus = une position neuve, a zero, des la
 * premiere image ; Retour et le pli ne comptent pas, donc ne bougent rien. Les filtres et la saisie restent.
 */
class Ouvertures {
    private val n = mutableStateMapOf<String, Int>()
    fun de(page: String): Int = n[page] ?: 0
    fun ouvrir(page: String) {
        n[page] = de(page) + 1
    }
}

val LocalOuverture = compositionLocalOf { 0 }

/** La position d'une page. [quoi] : ce qu'elle montre (une fiche) ; une autre fiche repart d'en haut. */
@Composable
fun positionPage(quoi: Any? = null): ScrollState = key(LocalOuverture.current, quoi) { rememberScrollState() }

@Composable
fun positionListe(quoi: Any? = null): LazyListState = key(LocalOuverture.current, quoi) { rememberLazyListState() }

/* ---------- clavier ---------- */

/** Un champ a moins de cette part du milieu ne bouge pas. */
private const val PRES_DU_MILIEU = 0.2f

/** Le clavier et la place qu'il laisse arrivent image par image : un seul mouvement, une fois poses. */
private const val POSE_MS = 80L

/**
 * Ou un element demande doit venir : au milieu. Le champ lui-meme demande sa place des le toucher, AVANT le clavier :
 * deja visible, il ne bouge pas (sinon la page sauterait deux fois) ; seul [centrer] le deplace, clavier pose.
 */
@OptIn(ExperimentalFoundationApi::class)
class Milieu : BringIntoViewSpec {
    /** La hauteur du conteneur qui defile : le clavier la reduit APRES s'etre annonce, le milieu se calcule sur la derniere. */
    internal var place by mutableIntStateOf(0)
    private var demandes = 0
    private var parti = false

    override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float): Float {
        // plus haut que la place : c'est le curseur qui compte, la regle d'origine le suit
        if (size > containerSize) return super.calculateScrollDistance(offset, size, containerSize)
        val ecart = offset + size / 2 - containerSize / 2
        val visible = offset >= 0f && offset + size <= containerSize
        if (visible && demandes == 0) return 0f
        if (visible && !parti && abs(ecart) <= containerSize * PRES_DU_MILIEU) return 0f
        if (demandes > 0) parti = true
        return if (abs(ecart) < 1f) 0f else ecart
    }

    suspend fun centrer(demande: suspend () -> Unit) {
        demandes++
        parti = false
        try {
            demande()
        } catch (e: CancellationException) {
            // la page est au bout de sa course : le champ est aussi pres du milieu que possible
            currentCoroutineContext().ensureActive()
        } finally {
            demandes--
        }
    }
}

/** Autour de toute l'application (dans son theme). */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ChampsAuMilieu(content: @Composable () -> Unit) {
    val milieu = remember { Milieu() }
    CompositionLocalProvider(LocalBringIntoViewSpec provides milieu, content = content)
}

/** Sur le champ ENTIER : son nom, sa case, son message d'erreur. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Modifier.champ(): Modifier {
    val place = remember { BringIntoViewRequester() }
    val milieu = LocalBringIntoViewSpec.current as? Milieu
    val clavier = WindowInsets.ime
    val densite = LocalDensity.current
    var touche by remember { mutableStateOf(false) }
    var haut by remember { mutableIntStateOf(0) }
    LaunchedEffect(touche, densite) {
        if (touche) snapshotFlow { Triple(clavier.getBottom(densite), haut, milieu?.place) }.collectLatest { (bas) ->
            if (bas == 0) return@collectLatest
            delay(POSE_MS)
            milieu?.centrer { place.bringIntoView() }
        }
    }
    return this.bringIntoViewRequester(place).onFocusChanged { touche = it.hasFocus }.onSizeChanged { haut = it.height }
}

/** Le conteneur qui defile : clavier ferme, il revient ou il etait, sauf si le doigt l'a bouge entre-temps. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Modifier.defile(etat: ScrollState): Modifier {
    val clavier = WindowInsets.ime
    val densite = LocalDensity.current
    LaunchedEffect(etat, densite) {
        var avant: Int? = null
        launch { etat.interactionSource.interactions.collect { if (it is DragInteraction.Start) avant = null } }
        snapshotFlow { clavier.getBottom(densite) > 0 }.collectLatest { ouvert ->
            if (ouvert) avant = etat.value
            else avant?.let {
                avant = null
                delay(POSE_MS)
                // en position, pas en ecart (animateScrollTo) : la page regrandit pendant le mouvement et change sa course
                etat.scroll { animate(etat.value.toFloat(), it.toFloat()) { y, _ -> scrollBy(y - etat.value) } }
            }
        }
    }
    val milieu = LocalBringIntoViewSpec.current as? Milieu
    return this.onSizeChanged { milieu?.place = it.height }.verticalScroll(etat)
}
