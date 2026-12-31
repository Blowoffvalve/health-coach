package coach.app

import android.Manifest
import android.app.ForegroundServiceStartNotAllowedException
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Holds the server's notification stream (`GET /events`) open and shows each message as a notification that opens
 * the screen it names. No Firebase or other third party: the app's own connection to the server.
 *
 * A foreground service, so Android keeps it running; with the battery-optimisation exemption it keeps network
 * access in Doze too. It reconnects with [Backoff], sooner when the network comes back, and sends the last message
 * id it showed, so whatever the server sent while the phone was away arrives on reconnect. A connection that goes
 * [READ_TIMEOUT_MS] without even a keepalive (the server sends one every 30 s) is taken as dead and replaced.
 * Started from the app, after a reboot or update ([ConnectionStarter]), and by the 15-minute sync if it was killed.
 *
 * Android requires an ongoing notification while it runs. It carries no status, just the app's name, on a channel the
 * user can hide. Only a real outage is worth saying: [OutageWatch] decides when, and a separate notice says so.
 *
 * While running it also tells the server when the phone is first unlocked in the morning, and after the set wake time ([FirstUnlock]): with
 * the Fitbit charging overnight, that is how the coach knows the user is up. No other unlock leaves the phone.
 */
class ConnectionService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var job: Job? = null

    private val outage = OutageWatch()
    private val networkBack = Channel<Unit>(Channel.CONFLATED)
    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            networkBack.trySend(Unit)
        }
    }

    private val unlocks by lazy { FirstUnlock(Settings(this)) }
    private val unlocked = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val now = ZonedDateTime.now()
            if (intent.action != Intent.ACTION_USER_PRESENT || !unlocks.mayReport(now)) return
            val settings = Settings(context)
            if (!settings.active) return
            scope.launch {
                try {
                    val api = CoachApi(settings.serverUrl!!, settings.appToken)
                    if (settings.wakeSetting == null) settings.wakeSetting = api.sleepTimes()?.wake
                    report(unlocks.toReport(now), api)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // Best effort: the next unlock sends it. The class only, as for the stream.
                    Log.i("Coach", "unlock report failed (${e.javaClass.simpleName})")
                }
            }
        }
    }

    /** Tells the updater when the phone is put down and picked up. */
    private val screen = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == Intent.ACTION_SCREEN_OFF) AppUpdates.use.screenOff(SystemClock.elapsedRealtime()) else AppUpdates.use.screenOn()
        }
    }

    private suspend fun report(found: List<ZonedDateTime>, api: CoachApi) {
        for (unlock in found) {
            if (!api.reportUnlock(unlock)) return unlocks.refused()
            unlocks.reported(unlock)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(networkCallback)
        // These reach only receivers registered at run time, so the service holds them.
        ContextCompat.registerReceiver(this, unlocked, IntentFilter(Intent.ACTION_USER_PRESENT), ContextCompat.RECEIVER_NOT_EXPORTED)
        ContextCompat.registerReceiver(this, screen, IntentFilter(Intent.ACTION_SCREEN_OFF).apply { addAction(Intent.ACTION_SCREEN_ON) },
            ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(ONGOING_ID, ongoing(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        if (job?.isActive != true) job = scope.launch { run() }
        return START_STICKY
    }

    override fun onDestroy() {
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(networkCallback)
        unregisterReceiver(unlocked)
        unregisterReceiver(screen)
        // Nobody listens now: how long the screen has been off is no longer known.
        AppUpdates.use.screenOn()
        scope.cancel()
        // Stopped (unpaired, or killed and restarted later): a restarted service raises it again if still true.
        getSystemService(NotificationManager::class.java).cancel(OUTAGE_ID)
        super.onDestroy()
    }

    private suspend fun run() {
        val backoff = Backoff()
        while (currentCoroutineContext().isActive) {
            val settings = Settings(this)
            if (!settings.listens) break
            val problem = try {
                listen(settings) { backoff.reset() }
                "the server closed the connection"
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                break
            } catch (e: NotAgreedException) {
                settings.agreed = false
                break
            } catch (e: Exception) {
                // The class only: an IOException's message can carry the server's address.
                e.javaClass.simpleName
            }
            val wait = backoff.next()
            // No message text or server address in logcat.
            Log.i("Coach", "notification stream: disconnected ($problem), retrying within ${wait.seconds} s")
            if (outage.failed(Instant.now(), online())) showOutage()
            networkBack.tryReceive()  // only a network that comes back from now on cuts the wait short
            withTimeoutOrNull(wait.toMillis()) { networkBack.receive() }
        }
        stopSelf()
    }

    /** One connection: replays what was missed, then shows messages as they come until the connection drops. */
    private suspend fun listen(settings: Settings, onConnected: () -> Unit) {
        val conn = URI(settings.serverUrl!!.trimEnd('/') + "/events").toURL().openConnection() as HttpURLConnection
        // readLine below blocks outside coroutine cancellation; closing the socket ends it.
        val closer = currentCoroutineContext().job.invokeOnCompletion { conn.disconnect() }
        try {
            conn.connectTimeout = 15_000
            conn.readTimeout = READ_TIMEOUT_MS
            conn.setRequestProperty("Authorization", "Bearer ${settings.appToken}")
            conn.setRequestProperty("Accept", "text/event-stream")
            settings.lastMessageId?.let { conn.setRequestProperty("Last-Event-ID", it.toString()) }
            when (val status = conn.responseCode) {
                401 -> throw NotPairedException()
                NotAgreedException.STATUS -> throw NotAgreedException()
                200 -> {}
                else -> throw IOException("server said $status")
            }
            onConnected()
            if (outage.connected()) getSystemService(NotificationManager::class.java).cancel(OUTAGE_ID)
            Log.i("Coach", "notification stream: connected")
            DoseSyncWorker.start(this)
            val reader = EventReader()
            val api = CoachApi(settings.serverUrl!!, settings.appToken)
            // Before anyone is told there has been no sign of them. Best effort: the next unlock sends them too.
            scope.launch { runCatching { report(unlocks.unsent(ZonedDateTime.now()), api) } }
            conn.inputStream.bufferedReader().use { input ->
                while (true) {
                    val line = input.readLine() ?: return
                    if (line == DOSES_CHANGED) DoseSyncWorker.start(this)
                    val event = reader.line(line) ?: continue
                    val message = runCatching { CoachMessage.parse(event) }.getOrNull()
                    // Without notification permission nothing is shown: leave it unconfirmed, so it still arrives
                    // (until it expires) once notifications are allowed and the stream reconnects.
                    if (message != null && !CoachNotifications.show(this, message)) continue
                    // Shown (or unreadable): either way, don't ask for it again.
                    settings.lastMessageId = event.id
                    // Best effort: a reconnect's Last-Event-ID confirms it anyway.
                    runCatching { api.confirmDelivered(event.id) }
                }
            }
        } finally {
            closer.dispose()
            conn.disconnect()
        }
    }

    /** No title: Android shows the app's name, which is all there is to say while things work. */
    private fun ongoing(): Notification {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(ONGOING_CHANNEL, "Running in the background", NotificationManager.IMPORTANCE_MIN).apply {
                description = "Android requires this while Coach waits for messages. Turn it off to hide it: " +
                    "connection problems still show."
            },
        )
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, ONGOING_CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()
    }

    private fun online(): Boolean {
        val connectivity = getSystemService(ConnectivityManager::class.java)
        val caps = connectivity.activeNetwork?.let(connectivity::getNetworkCapabilities) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    /** The server has been unreachable a while with a network up: messages are held until it's back. */
    private fun showOutage() {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(OUTAGE_CHANNEL, "Connection problems", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "When Coach can't reach its server for a while. Goes away by itself once it can."
            },
        )
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(this, OUTAGE_CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle("Coach can't reach its server")
            .setContentText("Messages will arrive once it's back.")
            .setContentIntent(open)
            .setOnlyAlertOnce(true)
            .build()
        if (CoachNotifications.canPost(this)) manager.notify(OUTAGE_ID, notification)
    }

    companion object {
        private const val ONGOING_ID = 1
        private const val ONGOING_CHANNEL = "connection"
        private const val OUTAGE_ID = 3  // LingoAlert has 2
        private const val OUTAGE_CHANNEL = "connection-problems"
        private const val READ_TIMEOUT_MS = 90_000

        /** The medicines, how they are reminded of, or what there is to measure changed on the server, or someone answered for the owner. */
        private const val DOSES_CHANGED = ": doses"

        /** Starts the service if there may be something to hear ([Settings.listens]) and it isn't running. From the background it may be refused; the next try wins. */
        fun start(context: Context) {
            if (!Settings(context).listens) return
            try {
                context.startForegroundService(Intent(context, ConnectionService::class.java))
            } catch (e: ForegroundServiceStartNotAllowedException) {
                Log.i("Coach", "notification stream: Android refused to start it from the background")
            } catch (e: IllegalStateException) {
                Log.i("Coach", "notification stream: couldn't start (${e.javaClass.simpleName})")
            }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, ConnectionService::class.java))
        }
    }
}

/** Starts [ConnectionService] after a reboot or an app update. */
class ConnectionStarter : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            ConnectionService.start(context)
        }
    }
}

/**
 * Shows the server's messages, and takes them down once they stop being true. A tap opens the screen the message
 * names. Each comes down by itself at its expiry; a newer one about the same thing replaces it ([ShadeRules.slot]); a
 * meal prompt comes down when the meal it asks about is logged, the weigh-in when a weight is, and that sleep stopped
 * arriving when the server says, on an upload, that it is back. None of this asks
 * the server for anything: taking a notification down costs no place under the cap.
 */
object CoachNotifications {
    const val ACTION_OPEN = "coach.app.action.OPEN_SCREEN"
    const val EXTRA_SCREEN = "screen"

    /** Opens one of the owner's pages ([FeaturePages]), [EXTRA_PAGE]. */
    const val ACTION_PAGE = "coach.app.action.OPEN_PAGE"
    const val EXTRA_PAGE = "page"
    private const val CHANNEL = "coach"

    // Each message's tap intent has its own request code, so two shown at once don't share extras. LingoAlert's, the
    // connection's and the outage notice have no tag, so the tagged ones below never collide with them.
    private const val FIRST_ID = 1000
    private const val TAG = "coach:"

    fun canPost(context: Context) =
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    /** Posts the message; false if notifications aren't allowed, so nothing was shown. */
    fun show(context: Context, message: CoachMessage): Boolean {
        // For an app that doesn't remind by itself (DoseReminders): this one has the dose from its plan, or gets it now.
        if (message.kind == "medicine") return true.also { DoseSyncWorker.start(context) }
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "Coach prompts", NotificationManager.IMPORTANCE_DEFAULT),
        )
        val request = FIRST_ID + (message.id % (Int.MAX_VALUE - FIRST_ID)).toInt()
        val showFor = ShadeRules.showFor(message, Instant.now())
        // Already past its expiry (the phone's clock ahead of the server's): handled, with nothing to show.
        if (showFor == Duration.ZERO) return canPost(context)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_meal)
            .setContentTitle(message.title)
            .setContentText(message.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message.body))
            .setContentIntent(PendingIntent.getActivity(context, request, open(context, message.screen),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .setAutoCancel(true)
            .setSilent(ShadeRules.isSilent(message))
            .apply { showFor?.let { setTimeoutAfter(it.toMillis()) } }
            .build()
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return false
        val slot = ShadeRules.slot(message)
        NotificationManagerCompat.from(context).notify(TAG + slot.tag, slot.id, notification)
        return true
    }

    /** A meal eaten at [eaten] was logged: takes down the meal prompts it answers ([ShadeRules.answersMealPrompt]). */
    fun mealLogged(context: Context, eaten: Instant) =
        withdraw(context, "meal_prompt") { shown -> ShadeRules.answersMealPrompt(shown, eaten) }

    /** Coach was turned off: nothing that is showing is asked any more. */
    fun turnedOff(context: Context) {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.activeNotifications.filter { it.tag?.startsWith(TAG) == true }.forEach { manager.cancel(it.tag, it.id) }
        LingoAlert.takeDown(context)
        DoseReminders.clear(context)
    }

    /** The server refused a typed weight for good: says so, without a sound. False if notifications aren't allowed. */
    fun weightRefused(context: Context): Boolean =
        show(context, CoachMessage(0, "weight_refused", WeightInput.REFUSED, WeightInput.AFTER_REFUSED, OpenScreen.WEIGHT))

    /** A weight was logged on this phone: takes down the weigh-in. */
    fun weighedIn(context: Context) = withdraw(context, "weigh_in") { true }

    /** Sleep arrives again: takes down the message that it had stopped. */
    fun sleepIsBack(context: Context) = withdraw(context, "missing_sleep") { true }

    /** The server has [samples]: a weight among them takes down the weigh-in it answers ([ShadeRules.answersWeighIn]). */
    fun synced(context: Context, samples: List<HealthSample>) =
        withdraw(context, "weigh_in") { shown -> samples.any { ShadeRules.answersWeighIn(shown, it, ZoneId.systemDefault(), Instant.now()) } }

    /** Takes down the shown messages of [kind] for which [answered] (given when each was shown) holds. */
    private fun withdraw(context: Context, kind: String, answered: (Instant) -> Boolean) {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.activeNotifications
            .filter { it.tag == TAG + kind && answered(Instant.ofEpochMilli(it.postTime)) }
            .forEach { manager.cancel(it.tag, it.id) }
    }

    /**
     * The camera goes through the meal shortcut's path, which opens it at once; other screens through [ACTION_OPEN]. Another app opens
     * itself, or Home does without it.
     */
    private fun open(context: Context, screen: OpenScreen): Intent =
        screen.app?.let(context.packageManager::getLaunchIntentForPackage) ?: Intent(context, MainActivity::class.java)
            .setAction(if (screen == OpenScreen.CAMERA) MealShortcuts.ACTION_LOG_MEAL else ACTION_OPEN)
            .putExtra(EXTRA_SCREEN, screen.wire)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
}
