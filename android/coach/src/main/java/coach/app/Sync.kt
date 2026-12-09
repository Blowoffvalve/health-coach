package coach.app

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.StepsRecord
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Runs one step sync. The background job and the app share one lock so they never race on the changes token. */
object Sync {
    /** Steps, glucose (for the Lingo stall alert), plus reading while the app is in the background or locked. */
    val stepsPermission = HealthPermission.getReadPermission(StepsRecord::class)
    val permissions = setOf(
        stepsPermission,
        HealthPermission.getReadPermission(BloodGlucoseRecord::class),
        HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND,
    )

    private val lock = Mutex()

    /** Does nothing until the phone is paired. */
    suspend fun run(context: Context) = lock.withLock {
        val settings = Settings(context)
        val url = settings.serverUrl ?: return@withLock
        val token = settings.appToken ?: return@withLock
        val api = CoachApi(url, token)
        try {
            StepSync(HealthConnectClient.getOrCreate(context), settings) { api.upload(it) }.run()
        } catch (e: NotPairedException) {
            settings.unpair()
            throw e
        }
    }
}
