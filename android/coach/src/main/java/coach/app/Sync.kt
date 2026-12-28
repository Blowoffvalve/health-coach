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
    /** All eight synced types, plus reading while the app is in the background or locked. */
    val permissions = SampleType.entries.map { it.permission }.toSet() +
        HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND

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
        if (types.isEmpty()) return@withLock
        try {
            HealthSync(client, settings, types) { api.upload(it) }.run()
            settings.lastSync = Instant.now()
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
