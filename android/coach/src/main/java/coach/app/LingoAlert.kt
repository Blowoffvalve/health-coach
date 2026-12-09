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

/** Runs the [GlucoseWatchdog] and, on a stall, posts one notification whose tap opens Lingo. */
object LingoAlert {
    const val LINGO = "com.abbott.lingo.wellness"
    private const val CHANNEL = "data-stalls"
    private const val ID = 2

    fun canPost(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    suspend fun check(context: Context) {
        if (!canPost(context)) return
        val watchdog = GlucoseWatchdog(HealthConnectClient.getOrCreate(context), Settings(context))
        val alert = watchdog.shouldAlert()
        // Yes/no only: no readings or times in logcat.
        Log.i("Coach", "glucose stall check: alert=$alert")
        if (alert) post(context)
    }

    private fun post(context: Context) {
        val open = context.packageManager.getLaunchIntentForPackage(LINGO) ?: return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Health data stopped arriving", NotificationManager.IMPORTANCE_DEFAULT)
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle("Glucose stopped reaching the coach")
            .setContentText("Tap to open Lingo. It sends the missing readings when it opens.")
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .setAutoCancel(true)
            .build()
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        NotificationManagerCompat.from(context).notify(ID, notification)
    }
}
