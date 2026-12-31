package coach.app

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import java.time.Instant
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Runs one health sync. The background job and the app share one lock so they never race on the changes token. */
object Sync {
    /** What to ask for: every synced type, blood pressure only with its module on, plus reading while the app is in the background or locked. */
    fun permissions(modules: Modules): Set<String> =
        SampleType.entries.filter { it != SampleType.BLOOD_PRESSURE || Module.BLOOD_PRESSURE in modules }.map { it.permission }.toSet() +
            HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND

    /**
     * The types Sync status lists; [there]: those the server has, by wire name. Glucose and SpO2 only for someone whose device sends them,
     * and what a watch or band measures only if they have one ([hasWatch]) or something else sends it. The phone counts steps itself.
     */
    fun listed(modules: Modules, there: Set<String>, hasWatch: Boolean): List<SampleType> = SampleType.entries.filter {
        when (it) {
            SampleType.BLOOD_GLUCOSE -> Module.GLUCOSE in modules && it.wire in there
            SampleType.BLOOD_PRESSURE -> Module.BLOOD_PRESSURE in modules
            SampleType.SPO2 -> it.wire in there
            SampleType.STEPS, SampleType.WEIGHT -> true
            else -> hasWatch || it.wire in there
        }
    }

    private val lock = Mutex()

    /** Syncs the types the user has allowed. Does nothing until the phone is paired and the owner has agreed. */
    suspend fun run(context: Context) = lock.withLock {
        val settings = Settings(context)
        if (!settings.agreed) return@withLock
        val url = settings.serverUrl ?: return@withLock
        val token = settings.appToken ?: return@withLock
        val api = CoachApi(url, token)
        val client = HealthConnectClient.getOrCreate(context)
        val granted = client.permissionController.getGrantedPermissions()
        val types = SampleType.entries.filter { it.permission in granted }.toSet()
        try {
            HealthSync(client, settings, types) {
                val sleepIsMissing = api.upload(it)
                if (sleepIsMissing == false) CoachNotifications.sleepIsBack(context)
                CoachNotifications.synced(context, it.samples)
                val arrived = settings.arrived.with(it.samples, settings.pairedAt)
                if (arrived != settings.arrived) {
                    settings.arrived = arrived
                    // A step of the setup may be done, or have joined the list: the admin on the call sees it now, not at the next sync.
                    PhoneReport.trySend(context)
                }
            }.run()
            // With nothing allowed it only took note of that, so that what is allowed again later is read again.
            if (types.isNotEmpty()) settings.lastSync = Instant.now()
        } catch (e: NotPairedException) {
            settings.unpair()
            throw e
        } catch (e: NotAgreedException) {
            settings.agreed = false
            // Turned off, perhaps: then the phone still listens for the message that the data is about to be deleted.
            runCatching { settings.keep(api.consent() ?: return@runCatching) }.exceptionOrNull()?.let { if (it is CancellationException) throw it }
            throw e
        }
    }
}
