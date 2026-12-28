package co.soclose.sosforge.core.watch

import android.app.Notification
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.res.Configuration
import android.os.Build
import android.text.format.DateFormat
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import co.soclose.sosforge.MainActivity
import co.soclose.sosforge.R
import co.soclose.sosforge.app
import co.soclose.sosforge.core.Prefs
import co.soclose.sosforge.core.Words
import co.soclose.sosforge.core.alert.Notifier
import co.soclose.sosforge.core.live.Link
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import java.util.Date

/**
 * The Watch: a foreground service whose only job is to keep this process, and so the ONE socket of
 * [co.soclose.sosforge.SosApp], alive while the app is off screen. Its notification (silent channel)
 * says the truth: live, reconnecting, offline, or -- off screen, on the rare beat -- alerts on, with the
 * TIME the link was last proven. Never "live" over a link nobody has checked for minutes.
 */
class WatchService : LifecycleService() {
    private var shown: String? = null

    override fun onCreate() {
        super.onCreate()
        goForeground(text(Link.CONNECTING))
        app.watchRunning.value = true
        app.prefs.putLong(Prefs.K_WATCH_STARTED, System.currentTimeMillis())
        app.updateLiveDemand()
        // Everything the line is made of, and nothing on a timer: it used to be recomputed every 3 s,
        // day and night. A link that dies changes the socket's state (its watchdog closes it), so the
        // line still falls on its own.
        lifecycleScope.launch {
            combine(listOf(app.live.state, app.network, app.prefs.places, app.version, app.foreground, app.prefs.here, locale)) {
                text(app.link(System.currentTimeMillis()))
            }.distinctUntilChanged().collect { if (it != shown) goForeground(it) }
        }
    }

    private val locale = MutableStateFlow(0)

    /** The app's language changed: the line must follow without waiting for the next beat. */
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        locale.value += 1
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        if (intent?.action == ACTION_STOP) {
            app.prefs.setWatchLive(false)
            stopSelf()
            return START_NOT_STICKY
        }
        return START_STICKY
    }

    /** Android 15 calls this when a time-limited type runs out. `specialUse` has no limit; stop cleanly anyway. */
    override fun onTimeout(startId: Int, fgsType: Int) {
        app.prefs.putString(Prefs.K_WATCH_ERROR, "timeout")
        stopSelf()
    }

    override fun onDestroy() {
        app.watchRunning.value = false
        app.updateLiveDemand()
        super.onDestroy()
    }

    private fun text(link: Link): String {
        val c = Words.localized(this)
        val n = app.prefs.places.value.size
        val places = c.resources.getQuantityString(R.plurals.watch_places, n, n)
        val state = c.getString(
            when (link) {
                Link.LIVE -> R.string.watch_state_live
                Link.WATCHING -> R.string.watch_state_idle
                Link.CONNECTING -> R.string.watch_state_connecting
                Link.RECONNECTING -> R.string.watch_state_retrying
                Link.BUSY -> R.string.watch_state_busy
                Link.OFFLINE -> R.string.watch_state_offline
                // the watch runs but no socket is wanted (no place): the 15 min poll is the floor
                Link.NOT_WANTED -> R.string.watch_state_polling
            },
            DateFormat.getTimeFormat(c).format(Date(app.live.state.value.lastMessageAt)),
        )
        return "$places · $state"
    }

    private fun goForeground(text: String) {
        shown = text
        val c = Words.localized(this)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, WatchService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE)
        val n: Notification = NotificationCompat.Builder(this, Notifier.CH_WATCH)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(c.getString(R.string.watch_notif_title))
            .setContentText(text)
            .setOngoing(true)
            .setSilent(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setContentIntent(open)
            .addAction(0, c.getString(R.string.watch_stop), stop)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build()
        val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        ServiceCompat.startForeground(this, Notifier.WATCH_ID, n, type)
    }

    companion object {
        const val ACTION_STOP = "co.soclose.sosforge.watch.STOP"
    }
}
