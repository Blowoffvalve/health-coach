package coach.app

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException

/** The app's one meal queue, and sending it to the paired server. */
object MealUploads {
    /** In app-private files (not the cache, which Android may clear): a queued photo is the only copy of the meal. */
    fun queue(context: Context) = MealQueue(File(context.filesDir, "meal-queue"))

    /** Queues a meal (see [MealQueue.add]) and takes down the meal prompt it answers: the meal is logged on the phone. */
    fun add(
        context: Context,
        photo: ModelPhoto?,
        caption: String?,
        time: OffsetDateTime,
        zone: ZoneId,
        sameAs: String? = null,
        kcal: Int? = null,
    ): PendingMeal =
        queue(context).add(photo?.jpeg, caption, time, zone, sameAs, marked = photo?.marked == true, kcal = kcal)
            .also { CoachNotifications.mealLogged(context, time.toInstant()) }

    /** Sends whatever is queued; null when the phone isn't paired or the owner hasn't agreed (the meals wait). */
    suspend fun send(context: Context): SendResult? {
        val settings = Settings(context)
        if (!settings.agreed) return null
        val api = CoachApi(settings.serverUrl ?: return null, settings.appToken ?: return null)
        return queue(context).send(api::logMeal)
    }
}

/**
 * Sends meals captured while the server couldn't be reached, as soon as the phone has a network again. Until the queue
 * is empty it retries (linear backoff, so the gap stays short), and the 15-minute sync tries too.
 */
class MealUploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = try {
        val result = MealUploads.send(applicationContext)
        if (result?.problem != null) Result.retry() else Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: NotPairedException) {
        Result.failure()
    } catch (e: Exception) {
        Result.retry()
    }

    companion object {
        private const val NAME = "meal-upload"

        /** Call after queueing a meal that couldn't be sent at once. */
        fun schedule(context: Context) {
            val request = OneTimeWorkRequestBuilder<MealUploadWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES)
                .build()
            // KEEP: one waiting job is enough; it sends every queued meal.
            WorkManager.getInstance(context).enqueueUniqueWork(NAME, ExistingWorkPolicy.KEEP, request)
        }
    }
}
