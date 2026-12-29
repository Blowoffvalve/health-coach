package coach.app

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException

/**
 * Runs the glucose watchdog every ~15 minutes on its own schedule, apart from the server sync: it needs no network,
 * and a sync that keeps failing (server out of reach) must not slow it down.
 */
class GlucoseWatchWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        try {
            LingoAlert.check(applicationContext)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // Health Connect unavailable or refused the read: try again next period, never with backoff.
        }
        return Result.success()
    }

    companion object {
        private const val PERIODIC = "glucose-watch"

        fun schedule(context: Context) {
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                PERIODIC, ExistingPeriodicWorkPolicy.KEEP, PeriodicWorkRequestBuilder<GlucoseWatchWorker>(15, TimeUnit.MINUTES).build(),
            )
        }
    }
}
