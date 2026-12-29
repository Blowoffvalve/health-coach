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
import java.io.IOException
import java.time.Duration
import java.time.Instant
import org.json.JSONException

/**
 * Runs the [GlucoseWatchdog] and posts its alert: glucose stopped, or still stopped (once a day). Each replaces the
 * last (one notification id), and a tap opens Lingo. Notices carry durations only, never readings.
 *
 * An alert counts against the coach's 10-a-day cap: when paired, the server is asked for a place first, and an alert
 * with none waits for a later check (the next day, once the cap resets). When the server can't be reached or the
 * phone isn't paired, the alert is posted anyway: a stall must be told even then.
 *
 * When glucose flows again the alert is taken down without asking for a place: if it is still in the shade it is
 * replaced, silently, by "Glucose is back", which goes by itself after [BACK_SHOWN]; if the user already dismissed it,
 * nothing is posted.
 */
object LingoAlert {
    const val LINGO = "com.abbott.lingo.wellness"
    private const val CHANNEL = "data-stalls"
    private const val ID = 2
    private val BACK_SHOWN: Duration = Duration.ofHours(1)

    fun canPost(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    /** Without a word: glucose, or all of coach, was switched off, or there has been no glucose for a month. */
    fun takeDown(context: Context) = context.getSystemService(NotificationManager::class.java).cancel(ID)

    suspend fun check(context: Context) {
        if (!canPost(context)) return
        val settings = Settings(context)
        if (Module.GLUCOSE !in settings.modules || settings.deletedOn != null) return takeDown(context)
        val notice = GlucoseWatchdog(HealthConnectClient.getOrCreate(context), settings).check(
            alert = { notice, stallFrom ->
                val text = place(settings, notice, stallFrom) ?: return@check false
                post(context, text)
                true
            },
            withdraw = { back -> withdraw(context, back) },
            forget = { takeDown(context) },
        )
        // The kind of notice only: no readings, times or durations in logcat.
        Log.i("Coach", "glucose stall check: notice=${notice?.let { it::class.simpleName } ?: "none"}")
    }

    /**
     * The text to post for [notice] if the server gives it a place under the cap, as the server's tone check wrote it;
     * its own text when the server can't be asked; null when there is no place.
     */
    private suspend fun place(settings: Settings, notice: Notice, stallFrom: Instant): Pair<String, String>? {
        val (title, body) = text(notice)
        if (!settings.agreed) return title to body
        val url = settings.serverUrl ?: return title to body
        val token = settings.appToken ?: return title to body
        val which = when (notice) {
            Notice.Stalled -> "stalled"
            is Notice.StillStalled -> "still:${notice.hours}"
            is Notice.Back -> error("glucose back takes no place under the cap")
        }
        return try {
            CoachApi(url, token).mayPost("data_stall:$stallFrom:$which", title, body).also {
                if (it == null) Log.i("Coach", "glucose stall notice: no place under the cap")
            }
        } catch (e: IOException) {
            // Out of reach, pairing gone, or the server refused or failed (ServerError): tell the user anyway.
            title to body
        } catch (e: JSONException) {
            title to body
        }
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

    /**
     * Takes the stall alert down: replaced silently by [back] for [BACK_SHOWN] if it is still showing, or just
     * cancelled when it can't be replaced (Lingo no longer launchable).
     */
    private fun withdraw(context: Context, back: Notice.Back) {
        val manager = context.getSystemService(NotificationManager::class.java)
        if (manager.activeNotifications.none { it.id == ID && it.tag == null }) return
        if (!post(context, text(back), silent = true)) manager.cancel(ID)
    }

    /** Shows [text] in the stall alert's place; false if it couldn't (no Lingo to open, or no permission). */
    private fun post(context: Context, text: Pair<String, String>, silent: Boolean = false): Boolean {
        val open = context.packageManager.getLaunchIntentForPackage(LINGO) ?: return false
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Health data stopped arriving", NotificationManager.IMPORTANCE_DEFAULT)
        )
        val (title, body) = text
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .setAutoCancel(true)
            .setSilent(silent)
            .apply { if (silent) setTimeoutAfter(BACK_SHOWN.toMillis()) }
            .build()
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return false
        NotificationManagerCompat.from(context).notify(ID, notification)
        return true
    }
}
