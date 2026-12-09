package coach.app

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException

/**
 * Uploads Health Connect changes every ~15 minutes (Android's minimum). WorkManager keeps the schedule
 * across reboots on its own.
 */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = try {
        // Independent of the server: runs even when the NAS is unreachable or the phone isn't paired.
        runCatching { LingoAlert.check(applicationContext) }.onFailure { if (it is CancellationException) throw it }
        Sync.run(applicationContext)
        Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: NotPairedException) {
        Result.failure()
    } catch (e: Exception) {
        // Server unreachable (Tailscale off), or Health Connect refused the read: try again with backoff.
        Result.retry()
    }

    companion object {
        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork("step-sync", ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}
