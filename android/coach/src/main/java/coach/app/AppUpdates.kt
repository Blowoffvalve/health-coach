package coach.app

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.provider.Settings as AndroidSettings
import android.util.Log
import androidx.core.app.NotificationCompat
import java.io.File
import java.io.IOException
import java.time.Clock
import java.time.Instant
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** The app updating itself: [AppUpdater] with the paired server, this phone's storage and Android's installer. */
object AppUpdates {
    val use = AppUse()
    private const val CHANNEL = "app-updates"
    private const val ID = 4  // the connection has 1, LingoAlert 2, the outage notice 3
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
                inUse = { use.inUse(Instant.now()) },
                install = { apk, version -> install(context, apk, version) },
            ).run()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // The class only: an IOException's message can carry the server's address.
            Log.i("Coach", "app update: ${e.javaClass.simpleName}, trying again at the next sync")
        }
    }

    /** Whether "Install unknown apps" is allowed for Coach. */
    fun mayInstall(context: Context) = context.packageManager.canRequestPackageInstalls()

    /** Android's "Install unknown apps" setting for Coach. */
    fun allowIntent(context: Context) =
        Intent(AndroidSettings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))

    /**
     * Hands the build to Android, which ends this process, asks the user or fails: [AppUpdateReceiver] hears which.
     * False if the app came into use while the build was copied.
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
            installer.openSession(id).use { session ->
                session.openWrite("coach.apk", 0, apk.length()).use { out ->
                    apk.inputStream().use { it.copyTo(out) }
                    session.fsync(out)
                }
                if (use.inUse(Instant.now())) {
                    session.abandon()
                    return@withContext false
                }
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
        val version = intent.getLongExtra(VERSION, 0)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        Log.i("Coach", "app update: installer status $status")
        val text = when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java) ?: return
                if (askToConfirm(context, confirm)) "Version $version is ready. Tap the \"Update ready\" notification to install it."
                else "Version $version needs your OK. Allow notifications, on Home: Coach asks again within a day."
            }
            PackageInstaller.STATUS_SUCCESS -> return  // the new version says so itself: see [replaced]
            PackageInstaller.STATUS_FAILURE_ABORTED -> "Version $version wasn't installed: it was cancelled."
            else -> "Version $version couldn't be installed: " +
                (intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "Android gave no reason (status $status)")
        }
        if (status != PackageInstaller.STATUS_PENDING_USER_ACTION) withdraw(context)
        state.result = UpdateResult(text, Instant.now())
    }

    /** This version has just replaced another: syncing goes on without the app being opened. */
    internal fun replaced(context: Context) {
        UpdatePrefs(context).replaced(BuildConfig.VERSION_CODE.toLong(), Instant.now())
        withdraw(context)
        if (Settings(context).paired) SyncWorker.schedule(context)
    }

    /** False if notifications aren't allowed, so nothing was shown. */
    private fun askToConfirm(context: Context, confirm: Intent): Boolean {
        if (!CoachNotifications.canPost(context)) return false
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "App updates", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "When Android wants you to confirm a new version of Coach."
            },
        )
        val open = PendingIntent.getActivity(context, 0, confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_CANCEL_CURRENT)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle("Update ready")
            .setContentText("Tap to install the new version of Coach.")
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

/** [UpdateState] in app-private storage. About the phone, not the pairing, so unpairing leaves it. */
class UpdatePrefs(context: Context) : UpdateState {
    private val prefs = context.getSharedPreferences("app-update", Context.MODE_PRIVATE)

    // commit, not apply: installing ends the process.
    override var attempt: UpdateAttempt?
        get() = time(ATTEMPT_AT)?.let { UpdateAttempt(prefs.getLong(ATTEMPT_VERSION, 0), it) }
        set(value) { prefs.edit().putLong(ATTEMPT_VERSION, value?.versionCode ?: 0).putString(ATTEMPT_AT, value?.at?.toString()).commit() }

    override var result: UpdateResult?
        get() = time(RESULT_AT)?.let { UpdateResult(prefs.getString(RESULT, "")!!, it) }
        set(value) { prefs.edit().putString(RESULT, value?.text).putString(RESULT_AT, value?.at?.toString()).commit() }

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
    }
}
