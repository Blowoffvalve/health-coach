package coach.app

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.health.connect.client.HealthConnectClient
import coach.app.GlucoseWatchdog.Notice

/**
 * Runs the [GlucoseWatchdog] and posts its notice: glucose stopped, still stopped (once a day), or back. Each
 * replaces the last, and a tap opens Lingo. Notices carry durations only, never readings.
 */
object LingoAlert {
    const val LINGO = "com.abbott.lingo.wellness"
    private const val CHANNEL = "data-stalls"
    private const val ID = 2

    fun canPost(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    suspend fun check(context: Context) {
        if (!canPost(context)) return
        val notice = GlucoseWatchdog(HealthConnectClient.getOrCreate(context), Settings(context)).check()
        // The kind of notice only: no readings, times or durations in logcat.
        Log.i("Coach", "glucose stall check: notice=${notice?.let { it::class.simpleName } ?: "none"}")
        if (notice != null) post(context, notice)
    }

    private fun text(notice: Notice): Pair<String, String> = when (notice) {
        Notice.Stalled -> "Glucose stopped reaching the coach" to
            "Tap to open Lingo. It sends the missing readings when it opens."
        is Notice.StillStalled -> "No glucose for ${notice.hours} h" to
            if (notice.lingoRan) "Lingo has run since and has no new readings, so opening it won't help. In Lingo, check the " +
                "sensor screen for an error; then turn Bluetooth off and on, or restart the phone."
            else "Tap to open Lingo. If nothing arrives, check the sensor in Lingo and that Bluetooth is on."
        is Notice.Back -> "Glucose is back" to
            if (notice.missingHours == 0L) "It stopped ${notice.hours} h ago. Every reading from the gap arrived."
            else "It stopped ${notice.hours} h ago. About ${notice.missingHours} h of readings never arrived."
    }

    private fun post(context: Context, notice: Notice) {
        val open = context.packageManager.getLaunchIntentForPackage(LINGO) ?: return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Health data stopped arriving", NotificationManager.IMPORTANCE_DEFAULT)
        )
        val (title, body) = text(notice)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .setAutoCancel(true)
            .build()
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        NotificationManagerCompat.from(context).notify(ID, notification)
    }
}
