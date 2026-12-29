package coach.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationCompat
import java.time.Duration
import java.time.Instant
import org.json.JSONArray
import org.json.JSONObject

/**
 * A reminder to measure blood pressure, to set the watch up with a cuff again (#157), or that a watch or band stopped sending (#166). The server decides all of it, words too, because
 * its notifications count towards the daily cap: this phone only shows what the latest sync said, until [until]. [step]: how far it
 * has got ([Steps]). [sound]: the name of a sound to make with it, once. [button] opens [page], one of the owner's pages, or another [app].
 * [later]: what the button that puts it off says; [ifTapped]: the title and detail after that button or its "Undo", until the server says the
 * same. [plain]: it is shown in full also to someone who hides names.
 */
data class MeasureReminder(
    val id: String, val title: String, val detail: String, val state: State, val button: String?, val page: String?, val canSkip: Boolean,
    val step: Int, val sound: String?, val until: Instant, val app: OpenScreen? = null, val later: String? = null, val ifTapped: Pair<String, String>? = null,
    val plain: Boolean = false,
) {
    enum class State { OPEN, DONE, SKIPPED }

    /** The button that puts it off, or takes that back; null if it has none. */
    val skipButton: String? get() = if (!canSkip) null else if (state == State.SKIPPED) "Undo" else later ?: "Not today"

    /** As the owner just answered it here, until the server says the same. */
    fun answered(skipped: Boolean): MeasureReminder = when {
        !canSkip || skipped == (state == State.SKIPPED) -> this
        skipped -> copy(title = ifTapped?.first ?: "Not today", detail = ifTapped?.second.orEmpty(), state = State.SKIPPED, button = null, page = null, app = null)
        // Its button is gone, and what it said if the server doesn't say; they come with the sync.
        else -> copy(title = ifTapped?.first ?: "Measure your blood pressure", detail = ifTapped?.second.orEmpty(), state = State.OPEN)
    }

    companion object {
        fun parse(o: JSONObject): MeasureReminder {
            val app = o.optText("app")
            // One this version doesn't know.
            val opens = OpenScreen.entries.firstOrNull { it.wire == app && it.app != null }
            return MeasureReminder(
            o.getString("id"), o.getString("title"), o.getString("detail"),
            // One this version doesn't know asks for nothing.
            State.entries.firstOrNull { it.name.equals(o.getString("state"), ignoreCase = true) } ?: State.DONE,
            o.text("button").takeIf { app == null || opens != null }, o.text("page")?.takeIf(FeaturePages::isMine), o.getBoolean("can_skip"), o.getInt("step"), o.text("sound"),
            Instant.parse(o.getString("until")), opens, o.optText("later"),
            o.optJSONObject("if_tapped")?.let { it.getString("title") to it.getString("detail") }, o.optBoolean("plain"),
        )
        }

        /** Null too from a server that doesn't know the field. */
        private fun JSONObject.optText(field: String) = if (has(field)) text(field) else null
    }
}

/** What the server says about measuring. [on]: whether there may ever be a reminder. */
data class MeasurePlan(val on: Boolean, val reminders: List<MeasureReminder>) {
    /** Those that still count at [now], with the answers this phone holds: reminder id to whether it is "Not today". */
    fun at(now: Instant, skips: Map<String, Boolean>): List<MeasureReminder> =
        reminders.filter { now < it.until }.map { r -> skips[r.id]?.let(r::answered) ?: r }

    companion object {
        val NONE = MeasurePlan(false, emptyList())

        /** From a sync's answer; a server from before these has none. */
        fun parse(o: JSONObject?): MeasurePlan = if (o == null) NONE else MeasurePlan(o.getBoolean("on"),
            o.getJSONArray("reminders").let { list -> (0 until list.length()).map { MeasureReminder.parse(list.getJSONObject(it)) } })
    }
}

/** The answers to those reminders that the server doesn't have yet, by reminder id: "Not today", or that taken back. */
object Skips {
    fun parse(text: String): Map<String, Boolean> = JSONObject(text).let { o -> o.keys().asSequence().associateWith(o::getBoolean) }

    fun text(skips: Map<String, Boolean>): String = JSONObject(skips).toString()

    fun json(skips: Map<String, Boolean>) = JSONArray(skips.map { (id, skipped) -> JSONObject().put("reminder", id).put("skipped", skipped) })

    /** [now] after [sent] arrived: one changed meanwhile stays, to be sent. */
    fun arrived(now: Map<String, Boolean>, sent: Map<String, Boolean>) = now.filter { (id, skipped) -> sent[id] != skipped }
}

/** Shows those reminders as notifications. [DoseReminders] keeps what they are made from. */
object MeasureNotifications {
    private const val SILENT_CHANNEL = "measuring-silent"
    private const val SOUND_CHANNEL = "measuring"
    private const val TAG = "coach:measure:"

    /** Puts up those past the home screen and takes down the rest. Answers the sound made, null if none was: [sounded] was already. */
    fun show(context: Context, reminders: List<MeasureReminder>, sounded: String?, showName: Boolean): String? {
        val manager = context.getSystemService(NotificationManager::class.java)
        val there = manager.activeNotifications.filter { it.tag?.startsWith(TAG) == true }
            .associate { it.tag to it.notification.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() }
        val wanted = reminders.filter { it.state == MeasureReminder.State.OPEN && it.step >= Steps.LOCK_SCREEN }
        (there.keys - wanted.map { TAG + it.id }.toSet()).forEach { manager.cancel(it, 0) }
        if (wanted.isEmpty() || !CoachNotifications.canPost(context)) return null
        manager.createNotificationChannel(NotificationChannel(SOUND_CHANNEL, "Measuring and your watch, with a sound", NotificationManager.IMPORTANCE_DEFAULT))
        // As for medicines: not a "silent" one, which some phones leave off the lock screen.
        manager.createNotificationChannel(NotificationChannel(SILENT_CHANNEL, "Measuring and your watch, shown quietly", NotificationManager.IMPORTANCE_DEFAULT).apply {
            setSound(null, null)
            enableVibration(false)
        })
        var made: String? = null
        for (r in wanted) {
            val sounds = r.sound != null && r.sound != sounded && made == null
            if (sounds) made = r.sound else if (there[TAG + r.id] == title(r, showName)) continue
            manager.notify(TAG + r.id, 0, notification(context, r, showName, sounds))
        }
        return made
    }

    /** One that is up already is put up again when this changes, as when names are hidden. */
    private fun title(r: MeasureReminder, showName: Boolean) = if (showName || r.plain) r.title else ReminderWords.hidden(1)

    private fun notification(context: Context, r: MeasureReminder, showName: Boolean, sounds: Boolean): Notification =
        NotificationCompat.Builder(context, if (sounds) SOUND_CHANNEL else SILENT_CHANNEL)
            .setSmallIcon(R.drawable.ic_medicine)
            .setContentTitle(title(r, showName))
            .setContentText(if (showName || r.plain) r.detail else null)
            .apply { if (showName || r.plain) setStyle(NotificationCompat.BigTextStyle().bigText(r.detail)) }
            .setContentIntent(open(context, r))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            // It says no more than the owner lets it.
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setOnlyAlertOnce(!sounds)
            .setTimeoutAfter(Duration.between(Instant.now(), r.until).toMillis().coerceAtLeast(1))
            .apply {
                r.button?.let { addAction(0, it, open(context, r)) }
                r.skipButton?.let { addAction(0, it, skipIntent(context, r.id, skipped = true)) }
            }
            .build()

    /** Opens the other app it is about, if that is there, or the page, or this app. */
    fun open(context: Context, r: MeasureReminder): PendingIntent {
        r.app?.app?.let(context.packageManager::getLaunchIntentForPackage)?.let {
            return PendingIntent.getActivity(context, 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val page = r.page ?: return DoseReminders.openApp(context)
        // The page is in the intent's data too, so two never share one.
        val intent = Intent(context, MainActivity::class.java).setAction(CoachNotifications.ACTION_PAGE).putExtra(CoachNotifications.EXTRA_PAGE, page)
            .setIdentifier(page).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        return PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    /** What the button that puts it off and its "Undo" send outside the app. */
    fun skipIntent(context: Context, id: String, skipped: Boolean): PendingIntent = PendingIntent.getBroadcast(context, 0,
        Intent(context, DoseReceiver::class.java).setAction("${if (skipped) DoseReceiver.SKIP else DoseReceiver.UNSKIP}:$id"),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
}

/** The same on Home. */
@Composable
fun MeasureDue(reminders: List<MeasureReminder>, onOpen: (MeasureReminder) -> Unit, onSkip: (MeasureReminder, Boolean) -> Unit) {
    for (r in reminders) Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text(r.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            if (r.detail.isNotEmpty()) Text(r.detail)
            if (r.button != null && (r.page != null || r.app != null)) Button(onClick = { onOpen(r) }, Modifier.fillMaxWidth().heightIn(min = 72.dp)) {
                Text(r.button, style = MaterialTheme.typography.titleLarge)
            }
            r.skipButton?.let { OutlinedButton(onClick = { onSkip(r, r.state != MeasureReminder.State.SKIPPED) }) { Text(it) } }
        }
    }
}
