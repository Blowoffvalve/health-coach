package coach.app

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings as AndroidSettings
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.await
import java.io.File
import java.io.IOException
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** The app updating itself: [AppUpdater] with the paired server, this phone's storage and Android's installer. */
object AppUpdates {
    val use = PhoneUse()
    /** No update this shortly before a medicine reminder: it could end the app just then. */
    private val BEFORE_REMINDER: Duration = Duration.ofMinutes(15)
    private const val CHANNEL = "app-updates"
    private const val ID = 5  // the connection has 1, LingoAlert 2, the outage notice 3, the medicine alarm 4
    private const val VERSION = "version"

    /** Installs a newer version if the server has one. Never throws (but for cancellation): the sync goes on without it. */
    suspend fun run(context: Context) {
        val settings = Settings(context)
        val api = CoachApi(settings.serverUrl ?: return, settings.appToken ?: return)
        try {
            AppUpdater(
                BuildConfig.VERSION_CODE.toLong(), UpdatePrefs(context), File(context.filesDir, "app-update"), Clock.systemUTC(),
                latest = api::latestApp,
                download = api::downloadApp,
                mayInstall = { mayInstall(context) },
                inUse = { inUse(context) },
                install = { apk, version -> install(context, apk, version) },
            ).run()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // The class only: an IOException's message can carry the server's address.
            Log.i("Coach", "app update: ${e.javaClass.simpleName}, trying again at the next sync")
        }
    }

    /** Whether an update would disturb someone now: the phone is in use, or a medicine alarm is ringing or a reminder is near. */
    private fun inUse(context: Context) =
        use.inUse(context.getSystemService(PowerManager::class.java).isInteractive, SystemClock.elapsedRealtime()) ||
            DoseAlarm.ringing || DoseReminders.isNear(context, BEFORE_REMINDER)

    /** Whether "Install unknown apps" is allowed for Coach. */
    fun mayInstall(context: Context) = context.packageManager.canRequestPackageInstalls()

    /** Android's "Install unknown apps" setting for Coach. */
    fun allowIntent(context: Context) =
        Intent(AndroidSettings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))

    /**
     * Hands the build to Android, which ends this process, asks the user or fails: [AppUpdateReceiver] hears which.
     * False if the phone came into use while the build was copied.
     */
    private suspend fun install(context: Context, apk: File, version: Long): Boolean = withContext(Dispatchers.IO) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            setSize(apk.length())
            setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        try {
            val id = installer.createSession(params)
            // Before giving up an earlier try still waiting to be confirmed, so its end isn't taken for this one's.
            UpdatePrefs(context).session = id
            installer.mySessions.filter { it.sessionId != id }.forEach { runCatching { installer.abandonSession(it.sessionId) } }
            withdraw(context)
            installer.openSession(id).use { session ->
                session.openWrite("coach.apk", 0, apk.length()).use { out ->
                    apk.inputStream().use { it.copyTo(out) }
                    session.fsync(out)
                }
                if (inUse(context)) {
                    session.abandon()
                    return@withContext false
                }
                // First: once committed, Android may end this process at any moment.
                UpdateWaitingWorker.schedule(context)
                val heard = Intent(context, AppUpdateReceiver::class.java).putExtra(VERSION, version)
                // Mutable: Android adds the outcome to it.
                session.commit(PendingIntent.getBroadcast(context, id, heard,
                    PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT).intentSender)
            }
            true
        } catch (e: RuntimeException) {
            // Android refuses some sessions with a SecurityException or IllegalStateException.
            throw IOException(e.message ?: e.javaClass.simpleName, e)
        }
    }

    /** What Android's installer said about a version. */
    internal fun heard(context: Context, intent: Intent) {
        val state = UpdatePrefs(context)
        // A try given up for a newer one still reports: only the latest counts.
        if (intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1) != state.session) return
        UpdateWaitingWorker.cancel(context)
        val version = intent.getLongExtra(VERSION, 0)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        Log.i("Coach", "app update: installer status $status")
        val (outcome, text) = when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java) ?: return
                UpdateOutcome.NEEDS_OK to
                    if (askToConfirm(context, confirm)) "Version $version is ready. Tap the \"Update ready\" notification to install it."
                    else "Version $version needs your OK. Allow notifications under Set up this phone, on Home. Coach asks again within a day."
            }
            PackageInstaller.STATUS_SUCCESS -> return  // the new version says so itself: see [replaced]
            PackageInstaller.STATUS_FAILURE_ABORTED -> UpdateOutcome.CANCELLED to "Version $version wasn't installed: it was cancelled."
            else -> UpdateOutcome.FAILED to "Version $version couldn't be installed: " +
                (intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "Android gave no reason (status $status)")
        }
        if (status != PackageInstaller.STATUS_PENDING_USER_ACTION) withdraw(context)
        state.result = UpdateResult(text, Instant.now(), version, outcome)
    }

    /** This version has just replaced another: syncing goes on without the app being opened. */
    internal fun replaced(context: Context) {
        UpdateWaitingWorker.cancel(context)
        UpdatePrefs(context).replaced(BuildConfig.VERSION_CODE.toLong(), Instant.now())
        withdraw(context)
        if (Settings(context).paired) SyncWorker.schedule(context)
    }

    /** Tells the user if Android still hasn't finished the last try: see [UpdateState.stillWaiting]. */
    internal fun checkWaiting(context: Context) {
        val state = UpdatePrefs(context)
        // A finished or refused session is gone.
        val pending = context.packageManager.packageInstaller.getSessionInfo(state.session)?.isCommitted == true
        if (!state.stillWaiting(BuildConfig.VERSION_CODE.toLong(), pending, Instant.now())) return
        // A tap opens nothing: Coach would cover the dialog, which isn't among the recent apps to go back to.
        notify(context, "Update waiting", "Unlock your phone and answer Google Play Protect's question about Coach. Coach then closes to update.", open = null)
    }

    private fun askToConfirm(context: Context, confirm: Intent): Boolean =
        notify(context, "Update ready", "Tap to install the new version of Coach.",
            PendingIntent.getActivity(context, 0, confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_CANCEL_CURRENT))

    /** False if notifications aren't allowed, so nothing was shown. */
    private fun notify(context: Context, title: String, text: String, open: PendingIntent?): Boolean {
        if (!CoachNotifications.canPost(context)) return false
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "App updates", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "When a new version of Coach is waiting for you."
            },
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        manager.notify(ID, notification)
        return true
    }

    private fun withdraw(context: Context) = context.getSystemService(NotificationManager::class.java).cancel(ID)
}

/** Hears from Android's installer about an update, and that this version has replaced the last one. */
class AppUpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) AppUpdates.replaced(context) else AppUpdates.heard(context, intent)
    }
}

/** Looks once, a few minutes after an update was handed to Android, whether it is still waiting for the user. */
class UpdateWaitingWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        AppUpdates.checkWaiting(applicationContext)
        return Result.success()
    }

    companion object {
        private const val NAME = "update-waiting"
        private const val AFTER_MINUTES = 3L  // an install nobody has to answer takes seconds

        /** Returns once it is stored, so it outlives the process. */
        suspend fun schedule(context: Context) {
            val request = OneTimeWorkRequestBuilder<UpdateWaitingWorker>().setInitialDelay(AFTER_MINUTES, TimeUnit.MINUTES).build()
            WorkManager.getInstance(context).enqueueUniqueWork(NAME, ExistingWorkPolicy.REPLACE, request).await()
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(NAME)
        }
    }
}

/** [UpdateState] in app-private storage. About the phone, not the pairing, so unpairing leaves it. */
class UpdatePrefs(context: Context) : UpdateState {
    private val prefs = context.getSharedPreferences("app-update", Context.MODE_PRIVATE)

    // commit, not apply: installing ends the process.
    override var attempt: UpdateAttempt?
        get() = time(ATTEMPT_AT)?.let { UpdateAttempt(prefs.getLong(ATTEMPT_VERSION, 0), it) }
        set(value) { prefs.edit().putLong(ATTEMPT_VERSION, value?.versionCode ?: 0).putString(ATTEMPT_AT, value?.at?.toString()).commit() }

    override var result: UpdateResult?
        get() = time(RESULT_AT)?.let { at ->
            UpdateResult(prefs.getString(RESULT, "")!!, at, prefs.getLong(RESULT_VERSION, 0).takeIf { it > 0 },
                UpdateOutcome.entries.firstOrNull { it.wire == prefs.getString(OUTCOME, null) })
        }
        set(value) {
            prefs.edit().putString(RESULT, value?.text).putString(RESULT_AT, value?.at?.toString())
                .putLong(RESULT_VERSION, value?.version ?: 0).putString(OUTCOME, value?.outcome?.wire).commit()
        }

    /** The installer session of the last try. */
    var session: Int
        get() = prefs.getInt(SESSION, -1)
        set(value) { prefs.edit().putInt(SESSION, value).commit() }

    private fun time(key: String): Instant? = prefs.getString(key, null)?.let(Instant::parse)

    private companion object {
        const val ATTEMPT_VERSION = "attempt_version"
        const val ATTEMPT_AT = "attempt_at"
        const val RESULT = "result"
        const val SESSION = "session"
        const val RESULT_AT = "result_at"
        const val RESULT_VERSION = "result_version"
        const val OUTCOME = "outcome"
    }
}
