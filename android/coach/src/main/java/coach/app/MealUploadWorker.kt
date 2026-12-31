package coach.app

import android.content.Context
import androidx.work.WorkerParameters
import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId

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
    suspend fun send(context: Context): SendResult<PendingMeal, LoggedMeal>? {
        val settings = Settings(context)
        if (!settings.agreed) return null
        val api = CoachApi(settings.serverUrl ?: return null, settings.appToken ?: return null)
        return queue(context).send(api::logMeal)
    }
}

/** Sends meals captured while the server couldn't be reached: see [UploadWorker]. */
class MealUploadWorker(context: Context, params: WorkerParameters) : UploadWorker(context, params) {
    override suspend fun send() = MealUploads.send(applicationContext)

    companion object {
        /** Call after queueing a meal that couldn't be sent at once. */
        fun schedule(context: Context) = schedule<MealUploadWorker>(context, "meal-upload")
    }
}
