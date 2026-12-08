package coach.spike

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import java.time.Duration
import java.time.Instant

/** Tells the user, once, when the spike has collected [MEASURE_FOR] of background snapshots. */
object DoneNotice {
    val MEASURE_FOR: Duration = Duration.ofHours(48)
    private const val PREFS = "spike"
    private const val FIRST_RUN = "first_background_run"
    private const val NOTIFIED = "done_notified"
    private const val CHANNEL = "spike-done"

    /** Call after each background snapshot. */
    fun check(context: Context, now: Instant = Instant.now()) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val first = prefs.getLong(FIRST_RUN, 0L)
        if (first == 0L) {
            prefs.edit().putLong(FIRST_RUN, now.toEpochMilli()).apply()
            return
        }
        if (prefs.getBoolean(NOTIFIED, false)) return
        if (Duration.between(Instant.ofEpochMilli(first), now) < MEASURE_FOR) return
        if (post(context)) prefs.edit().putBoolean(NOTIFIED, true).apply()
    }

    fun canPost(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun post(context: Context): Boolean {
        if (!canPost(context)) return false
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Spike finished", NotificationManager.IMPORTANCE_DEFAULT)
        )
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Spike done")
            .setContentText("48 hours measured. Tell Claude: \"read the spike log\".")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(context).notify(1, notification)
        return true
    }
}
