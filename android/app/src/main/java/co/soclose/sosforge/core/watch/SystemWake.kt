package co.soclose.sosforge.core.watch

import android.app.AlarmManager
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import co.soclose.sosforge.core.live.Wakeup

/**
 * [Wakeup] on a real phone.
 *
 * With a tick every second the next packet woke the CPU for us, whatever it had left unfinished. On the
 * rare beat nothing does, for minutes: an alert read from the socket could sit in the 200 ms batch of a
 * CPU gone back to sleep, and a dead link would be noticed whenever something else woke the phone. So:
 *  - a partial wake lock, always bounded, from the arrival of a message to the end of its handling;
 *  - ONE alarm at the instant the link must be declared dead (or retried). A beat on time moves it: on a
 *    healthy link it never fires, and costs no wake-up at all.
 *
 * The alarm is a listener (this process is alive or there is no socket to watch), which needs no exact
 * alarm permission. In Doze it is on time for an app exempt from battery optimisation; for the others
 * the system cuts the network too, and the 15 min check is the floor, as before.
 */
class SystemWake(ctx: Context, private val onAlarm: () -> Unit) : Wakeup {
    private val alarms = ctx.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    private val handler = Handler(Looper.getMainLooper())
    private val lock = (ctx.getSystemService(Context.POWER_SERVICE) as PowerManager)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "sosforge:watch").apply { setReferenceCounted(false) }

    private val listener = AlarmManager.OnAlarmListener {
        hold(ALARM_HOLD_MS)
        onAlarm()
    }

    override fun hold(ms: Long) {
        runCatching { lock.acquire(ms) }
    }

    override fun release() {
        runCatching { if (lock.isHeld) lock.release() }
    }

    override fun alarmIn(ms: Long?) {
        runCatching { alarms.cancel(listener) }
        if (ms == null) return
        val at = SystemClock.elapsedRealtime() + ms
        runCatching { alarms.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, TAG, listener, handler) }
            .onFailure { runCatching { alarms.setWindow(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, 10_000L, TAG, listener, handler) } }
    }

    private companion object {
        const val TAG = "sosforge:watchdog"
        const val ALARM_HOLD_MS = 15_000L
    }
}
