package coach.app

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.SystemClock
import android.os.UserManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

/**
 * Shows what the server says about measuring blood pressure and a silent watch ([MeasurePlan]), and reminds of medicines by itself, with or without the server (#133): keeps the [DosePlan] and what this phone did about each dose,
 * shows each reminder at its step, and wakes the phone for the next one.
 *
 * [refresh] puts everything as it should be now, whatever happened before, so every event just calls it: an alarm, an answer, a new
 * plan, a restart, another clock or time zone. Kept where it can be read before the phone is first unlocked after a restart.
 */
object DoseReminders {
    private const val PREFS = "doses"
    private const val PLAN = "plan"
    private const val RECORDS = "records"
    private const val SYNCED = "synced"
    private const val SKIPS = "skips"
    private const val SOUNDED = "sounded"
    private const val SILENT_CHANNEL = "medicines-silent"
    private const val SOUND_CHANNEL = "medicines"
    private const val TAG = "coach:medicine:"

    private val lock = Any()
    private val changes = MutableStateFlow(0)

    /** Goes up whenever what the app shows about medicines may have changed. */
    val changed: StateFlow<Int> get() = changes

    private fun prefs(context: Context) = context.createDeviceProtectedStorageContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun plan(context: Context): DosePlan? = prefs(context).getString(PLAN, null)?.let { DosePlan.parse(JSONObject(it)) }

    fun records(context: Context): Map<String, DoseRecord> = JSONArray(prefs(context).getString(RECORDS, "[]")).let { list ->
        (0 until list.length()).map { DoseRecord.parse(list.getJSONObject(it)) }.associateBy { it.id }
    }

    /** What the owner answered about measuring that the server doesn't have yet. */
    fun skips(context: Context): Map<String, Boolean> = Skips.parse(prefs(context).getString(SKIPS, "{}")!!)

    /** The reminders to measure there are now. */
    fun measuring(context: Context): List<MeasureReminder> =
        synchronized(lock) { plan(context)?.measuring?.at(Instant.now(), skips(context)).orEmpty() }

    /** A reminder put off, or that taken back: counts at once here, and reaches the server as soon as there is a connection. */
    fun skip(context: Context, id: String, skipped: Boolean) {
        synchronized(lock) { prefs(context).edit().putString(SKIPS, Skips.text(skips(context) + (id to skipped))).commit() }
        refresh(context)
        DoseSyncWorker.start(context)
    }

    // commit, not apply: an answer must be on disk before anything else happens.
    private fun save(context: Context, records: Map<String, DoseRecord>, plan: String? = null) {
        prefs(context).edit().putString(RECORDS, JSONArray(records.values.map { it.json() }).toString())
            .apply { plan?.let { putString(PLAN, it) } }.commit()
    }

    private fun clock(context: Context) = plan(context)?.let { DoseClock(it, records(context), ZoneId.systemDefault()) }

    fun today(context: Context): MedicinesToday = synchronized(lock) { clock(context)?.today(Instant.now()) ?: MedicinesToday.NONE }

    /** The doses at the spoken step now, for the alarm. */
    fun speaking(context: Context): List<Reminding> =
        synchronized(lock) { clock(context)?.reminding(Instant.now()).orEmpty().filter { it.step == Steps.SPOKEN } }

    /** Whether the plan has something to do [within] this time: a reminder, its next step, or its end. */
    fun isNear(context: Context, within: Duration): Boolean = synchronized(lock) {
        val now = Instant.now()
        clock(context)?.next(now)?.let { it.first <= now + within } == true
    }

    fun onHomeScreen(context: Context, today: LocalDate): ReminderWords.OnHomeScreen = synchronized(lock) {
        val now = Instant.now()
        val clock = clock(context)
        ReminderWords.homeScreen(clock?.today(now) ?: MedicinesToday.NONE, clock?.reminding(now).orEmpty().map { it.dose.id }.toSet(),
            plan(context)?.showName ?: true, today, measuring(context), plan(context)?.medicines?.isNotEmpty() ?: true)
    }

    /** Whether an answer hasn't reached the server yet. */
    fun isHolding(context: Context): Boolean = synchronized(lock) { records(context).values.any { it.answer != null } }

    /** The owner took dose [id], or takes that back: counts at once, and reaches the server as soon as there is a connection. */
    fun answer(context: Context, id: String, taken: Boolean) {
        val known = synchronized(lock) {
            clock(context)?.answered(id, taken, Instant.now())?.also { save(context, it) } != null
        }
        // Not on the plan any more: whatever asked is out of date.
        if (!known) notifications(context).cancel(TAG + id, 0)
        refresh(context)
        if (known) DoseSyncWorker.start(context)
    }

    /** The server's answer to what was [sent], which was [asked] for then. */
    fun arrived(context: Context, plan: JSONObject, sent: Map<String, DoseRecord>, skips: Map<String, Boolean>, asked: Instant) {
        synchronized(lock) {
            save(context, DoseReport.arrived(records(context), sent, Instant.now()), plan.toString())
            prefs(context).edit().putLong(SYNCED, asked.toEpochMilli()).putString(SKIPS, Skips.text(Skips.arrived(skips(context), skips))).commit()
        }
        refresh(context)
    }

    /** Coach is off, or this phone isn't the owner's any more: it reminds of nothing. */
    fun clear(context: Context) {
        synchronized(lock) { prefs(context).edit().clear().commit() }
        refresh(context)
    }

    fun refresh(context: Context) {
        val rings = synchronized(lock) {
            val now = Instant.now()
            val clock = clock(context)
            val reminding = clock?.reminding(now).orEmpty()
            clock?.let { save(context, it.fired(now)) }
            show(context, reminding, plan(context)?.showName ?: true)
            MeasureNotifications.show(context, measuring(context), prefs(context).getString(SOUNDED, null), plan(context)?.showName ?: true)
                ?.let { prefs(context).edit().putString(SOUNDED, it).commit() }
            schedule(context, clock?.next(now))
            // As the server only decides once it has heard from this phone.
            if (clock(context)?.hasEnded(now, prefs(context).getLong(SYNCED, 0).takeIf { it > 0 }?.let(Instant::ofEpochMilli)) == true) DoseSyncWorker.start(context)
            reminding.any { it.step == Steps.SPOKEN && it.isNew }
        }
        DoseAlarm.update(context, rings)
        MedicineWidget.update(context)
        changes.value++
    }

    private fun schedule(context: Context, next: Pair<Instant, Boolean>?) {
        val alarms = context.getSystemService(AlarmManager::class.java)
        val wake = PendingIntent.getBroadcast(context, 0, Intent(context, DoseReceiver::class.java).setAction(DoseReceiver.WAKE),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        if (next == null) return alarms.cancel(wake)
        val (at, isReminder) = next
        when {
            !alarms.canScheduleExactAlarms() -> alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at.toEpochMilli(), wake)
            // The kind an alarm clock sets: never put off, whatever the battery saver does.
            isReminder -> alarms.setAlarmClock(AlarmManager.AlarmClockInfo(at.toEpochMilli(), openApp(context)), wake)
            else -> alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at.toEpochMilli(), wake)
        }
    }

    // Notifications --------------------------------------------------------------------

    private fun notifications(context: Context) = context.getSystemService(NotificationManager::class.java)

    fun openApp(context: Context): PendingIntent =
        PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

    /** One per dose that has got past the home screen; the others come down. */
    private fun show(context: Context, reminding: List<Reminding>, showName: Boolean) {
        val manager = notifications(context)
        manager.createNotificationChannel(NotificationChannel(SOUND_CHANNEL, "Medicines, with a sound", NotificationManager.IMPORTANCE_HIGH))
        // Not a "silent" one, which some phones leave off the lock screen: an ordinary one without a sound.
        manager.createNotificationChannel(NotificationChannel(SILENT_CHANNEL, "Medicines, shown quietly", NotificationManager.IMPORTANCE_DEFAULT).apply {
            setSound(null, null)
            enableVibration(false)
        })
        val there = manager.activeNotifications.filter { it.tag?.startsWith(TAG) == true }.associateBy { it.tag }
        val wanted = reminding.filter { it.step >= Steps.LOCK_SCREEN }
        (there.keys - wanted.map { TAG + it.dose.id }.toSet()).forEach { manager.cancel(it, 0) }
        if (!CoachNotifications.canPost(context)) return
        for (r in wanted) {
            val tag = TAG + r.dose.id
            // While it is spoken the alarm's own notification makes the sound (DoseAlarm).
            val sounds = r.isNew && r.step == Steps.SOUND
            if (!r.isNew && tag in there) continue
            manager.notify(tag, 0, notification(context, r, showName, sounds))
        }
    }

    private fun notification(context: Context, r: Reminding, showName: Boolean, sounds: Boolean): Notification {
        val title = if (!showName) ReminderWords.hidden(1) else if (r.step == Steps.LOCK_SCREEN) r.dose.title(LocalDate.now()) else "Time for ${r.dose.name}"
        return NotificationCompat.Builder(context, if (sounds) SOUND_CHANNEL else SILENT_CHANNEL)
            .setSmallIcon(R.drawable.ic_medicine)
            .setContentTitle(title)
            .setContentText(if (showName) r.dose.detail else null)
            .setContentIntent(openApp(context))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            // It says no more than the owner lets it.
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setOnlyAlertOnce(!sounds)
            .addAction(R.drawable.ic_medicine, "Taken", answerIntent(context, r.dose.id, taken = true))
            .build()
    }

    /** What a "Taken" or "Undo" button outside the app sends. */
    fun answerIntent(context: Context, dose: String, taken: Boolean): PendingIntent = PendingIntent.getBroadcast(context, 0,
        // The action has the dose in it, so two buttons never share an intent.
        Intent(context, DoseReceiver::class.java).setAction("${if (taken) DoseReceiver.TAKEN else DoseReceiver.UNDO}:$dose"),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
}

/** Wakes for the next reminder, takes the answers given outside the app, and hears what moves the clock or stops the alarms. */
class DoseReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action ?: return
        val dose = action.substringAfter(":", "")
        when (action.substringBefore(":")) {
            TAKEN -> {
                // The next dose's button comes where this one was: a double tap mustn't answer for both.
                val now = SystemClock.elapsedRealtime()
                if (dose != lastTaken && now - lastTakenAt < DOUBLE_TAP_MS) return
                lastTaken = dose
                lastTakenAt = now
                DoseReminders.answer(context, dose, taken = true)
            }
            UNDO -> DoseReminders.answer(context, dose, taken = false)
            NOT_NOW -> DoseAlarm.silence(context)
            SKIP -> DoseReminders.skip(context, dose, skipped = true)
            UNSKIP -> DoseReminders.skip(context, dose, skipped = false)
            // An alarm, a restart, an update, or another time or time zone.
            else -> DoseReminders.refresh(context)
        }
    }

    companion object {
        const val WAKE = "coach.app.action.DOSE_WAKE"
        const val TAKEN = "coach.app.action.DOSE_TAKEN"
        const val UNDO = "coach.app.action.DOSE_UNDO"
        const val NOT_NOW = "coach.app.action.DOSE_NOT_NOW"
        const val SKIP = "coach.app.action.MEASURE_SKIP"
        const val UNSKIP = "coach.app.action.MEASURE_UNSKIP"
        private const val DOUBLE_TAP_MS = 1_500L
        private var lastTaken = ""
        private var lastTakenAt = -DOUBLE_TAP_MS
    }
}

/** Swaps what this phone holds about its reminders for the server's plan. */
object DoseSync {
    /** One at a time, so two answers can't arrive in the wrong order. */
    private val lock = Mutex()

    /** Throws what [CoachApi] does; nothing is lost then. */
    suspend fun run(context: Context) {
        swap(context)
        DoseVoice.prepare(context)
    }

    private suspend fun swap(context: Context) = lock.withLock {
        val settings = Settings(context)
        if (!settings.active) return@withLock
        val asked = Instant.now()
        val sent = DoseReminders.records(context)
        val skips = DoseReminders.skips(context)
        try {
            val plan = CoachApi(settings.serverUrl!!, settings.appToken).syncDoses(DoseReport.json(sent.values, ZoneId.systemDefault(), skips))
            DoseReminders.arrived(context, plan, sent, skips, asked)
        } catch (e: NotPairedException) {
            DoseReminders.clear(context)
            throw e
        } catch (e: NotAgreedException) {
            DoseReminders.clear(context)
            throw e
        }
    }
}

/** Runs [DoseSync] as soon as there is a connection, again and again until it works: a "taken" that is lost would alert the caregivers for nothing. */
class DoseSyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = try {
        DoseSync.run(applicationContext)
        Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: NotPairedException) {
        Result.failure()
    } catch (e: NotAgreedException) {
        Result.failure()
    } catch (e: Exception) {
        // The class only: a message can carry the server's address.
        Log.i("Coach", "medicines: not synced yet (${e.javaClass.simpleName})")
        Result.retry()
    }

    companion object {
        fun start(context: Context) {
            // Before the first unlock after a restart no work can be queued. The connection, started then, syncs.
            if (!context.getSystemService(UserManager::class.java).isUserUnlocked) return
            val work = OneTimeWorkRequestBuilder<DoseSyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
                .build()
            // Instead of one that waits for its next try, or is running and may have read already what it sends: twice is fine.
            WorkManager.getInstance(context).enqueueUniqueWork("dose-sync", ExistingWorkPolicy.REPLACE, work)
        }
    }
}
