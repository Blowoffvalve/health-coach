package coach.app

import android.content.Context
import androidx.work.WorkerParameters
import java.io.File
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/** The app's one meal queue, and sending it to the paired server. */
object MealUploads {
    private val changes = MutableStateFlow(0)

    /** Goes up when what waits may have changed. */
    val changed: StateFlow<Int> get() = changes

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
            .also {
                CoachNotifications.mealLogged(context, time.toInstant())
                changes.update { it + 1 }
            }

    /** Logs [meal] once more, eaten at [time]: with its calories at once, as nothing has to be estimated. */
    fun again(context: Context, meal: Meal, time: OffsetDateTime): PendingMeal =
        add(context, null, Labels.meal(meal), time, ZoneId.systemDefault(), sameAs = meal.id, kcal = meal.totalKcal).also {
            MealThumbs.copy(context, meal.id, it.id)
            MealPhotos.copy(context, meal.id, it.id)
            MealUploadWorker.schedule(context)
        }

    /** See [MealQueue.giveCalories]. */
    fun giveCalories(context: Context, meal: PendingMeal, kcal: Int, like: String? = null) {
        queue(context).giveCalories(meal, kcal, like)
        changes.update { it + 1 }
        MealUploadWorker.schedule(context)
    }

    /** The owner takes back a meal that is still waiting. */
    fun discard(context: Context, id: String) {
        queue(context).discard(id)
        MealPhotos.delete(context, id)
        changes.update { it + 1 }
    }

    /** Sends whatever is queued; null when the phone isn't paired or the owner hasn't agreed (the meals wait). */
    suspend fun send(context: Context): SendResult<PendingMeal, LoggedMeal>? {
        val settings = Settings(context)
        val pairing = SavedAnswers.pairing
        if (!settings.agreed) return null
        val api = CoachApi(settings.serverUrl ?: return null, settings.appToken ?: return null)
        // On the list as sent before it leaves the queue, so that it never drops out in between.
        fun LoggedMeal.shown() = also { if (pairing == SavedAnswers.pairing) changedMeal(context, meal) }
        return try {
            queue(context).send(
                upload = { meal, jpeg -> api.logOnce(meal, jpeg).shown() },
                correct = { id, kcal -> api.editMeal(id, totalKcal = kcal).shown() },
                takeBack = { id ->
                    api.deleteMeal(id)
                    if (pairing == SavedAnswers.pairing) SavedAnswers.on(context).change(Answer.MEALS) { SavedMeals.without(it, id) }
                },
            )
        } finally {
            changes.update { it + 1 }
        }
    }

    /** One that is the same as a meal deleted since goes by the name and calories the phone knows. */
    private suspend fun CoachApi.logOnce(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal = try {
        logMeal(meal, jpeg)
    } catch (e: ServerError) {
        if (e.status != 404 || meal.sameAs == null || meal.kcal == null || meal.caption == null) throw e
        logMeal(meal.copy(sameAs = null), jpeg)
    }

    /** The server has [meal] as it is now. */
    fun changedMeal(context: Context, meal: Meal) = SavedAnswers.on(context).change(Answer.MEALS) { SavedMeals.with(it, meal) }

    /** The owner corrected [meal] on the server: calories they gave while it waited no longer count. */
    fun corrected(context: Context, meal: Meal) {
        changedMeal(context, meal)
        queue(context).remove(meal.id)
        changes.update { it + 1 }
    }

    /** The owner deleted a meal that the server had; it isn't sent again either. */
    fun deleted(context: Context, id: String) {
        SavedAnswers.on(context).change(Answer.MEALS) { SavedMeals.without(it, id) }
        discard(context, id)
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
