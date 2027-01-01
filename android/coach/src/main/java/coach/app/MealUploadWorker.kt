package coach.app

import android.content.Context
import androidx.work.WorkerParameters
import java.io.File
import java.io.IOException
import java.time.Instant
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
    fun queue(context: Context) = MealQueue(File(context.filesDir, "meal-queue"), Settings(context).circle)

    /** The meals the server had when it was last asked, as the owner has changed them since; null if it never was. */
    fun saved(context: Context): SavedMeals? = SavedAnswers.on(context).read(Answer.MEALS, SavedMeals::parse)?.corrected(queue(context).corrections())

    /** Queues a meal (see [MealQueue.add]) and takes down the meal prompt it answers: the meal is logged on the phone. */
    fun add(
        context: Context,
        photo: ModelPhoto?,
        caption: String?,
        time: OffsetDateTime,
        zone: ZoneId,
        sameAs: String? = null,
        kcal: Int? = null,
        items: List<MealItem>? = null,
        notEaten: List<MealItem>? = null,
    ): PendingMeal =
        queue(context).add(photo?.jpeg, caption, time, zone, sameAs, marked = photo?.marked == true, kcal = kcal, items = items, notEaten = notEaten)
            .also {
                CoachNotifications.mealLogged(context, time.toInstant())
                changes.update { it + 1 }
            }

    /**
     * Logs [meal] once more, eaten at [time]: with its calories at once, as nothing has to be estimated. One that the server doesn't have as it is
     * now can't be copied there.
     */
    fun again(context: Context, meal: Meal, time: OffsetDateTime): PendingMeal =
        add(context, null, Labels.meal(meal), time, ZoneId.systemDefault(), sameAs = meal.id.takeIf { queue(context).correction(it)?.edit == null },
            kcal = meal.totalKcal, items = meal.items, notEaten = meal.notEaten).also {
            MealThumbs.copy(context, meal.id, it.id)
            MealPhotos.copy(context, meal.id, it.id)
            MealUploadWorker.schedule(context)
        }

    /** See [MealQueue.giveCalories]. */
    fun giveCalories(context: Context, meal: PendingMeal, kcal: Int, like: String? = null) = change(context, meal.id) { it.giveCalories(meal, kcal, like) }

    /** The owner changed [meal]: kept on the phone, shown at once, and sent when it can be. */
    fun edit(context: Context, meal: Meal, edit: MealEdit) {
        if (!edit.isEmpty) change(context, meal.id) { it.edit(meal, edit) }
    }

    /** The owner says what is wrong with [meal]'s estimate. Answers the id of the request for a new one, which [send] sends. */
    fun estimateAgain(context: Context, meal: Meal, note: String): String = change(context, meal.id) { it.estimateAgain(meal, note) }

    /** The owner deleted [meal]. */
    fun delete(context: Context, meal: Meal) {
        change(context, meal.id) { it.delete(meal) }
        MealPhotos.delete(context, meal.id)
    }

    private fun <T> change(context: Context, id: String, how: (MealQueue) -> T): T = how(queue(context)).also {
        CoachNotifications.changeTold(context, id)
        changes.update { it + 1 }
        MealUploadWorker.schedule(context)
    }

    /** The meal of a refused change, for the owner to change it again; null if the phone has nothing of it any more. */
    fun toChangeAgain(context: Context, id: String): Meal? {
        val refused = queue(context).refusedChange(id)?.meal
        return (saved(context)?.meals?.firstOrNull { it.id == id } ?: refused).also { told(context, id) }
    }

    /** The owner knows that their change to meal [id] was refused. */
    fun told(context: Context, id: String) {
        queue(context).told(id)
        CoachNotifications.changeTold(context, id)
        changes.update { it + 1 }
    }

    /** Sends whatever is queued; null when the phone isn't paired or the owner hasn't agreed (the meals wait). */
    suspend fun send(context: Context): SendResult<PendingMeal, LoggedMeal>? {
        val settings = Settings(context)
        val pairing = SavedAnswers.pairing
        if (!settings.agreed) return null
        val api = CoachApi(settings.serverUrl ?: return null, settings.appToken ?: return null)
        val queue = queue(context)
        // On the list as sent before it leaves the queue, so that it never drops out in between.
        fun LoggedMeal.shown() = also { if (pairing == SavedAnswers.pairing) changedMeal(context, meal) }
        suspend fun <T> orGone(id: String, call: suspend () -> T): T = try {
            call()
        } catch (e: ServerError) {
            if (e.status == 404) gone(context, id, pairing)
            throw e
        }
        val before = queue.refused()
        return try {
            queue.send({ meal, jpeg -> api.logOnce(meal, jpeg).shown() }, object : CorrectionSender {
                override suspend fun edit(correction: Correction, edit: MealEdit) = orGone(correction.id) {
                    api.editMeal(correction.id, edit, correction.edited!!, correction.timeSet, correction.zone?.let(ZoneId::of) ?: ZoneId.systemDefault()).shown()
                }

                override suspend fun estimate(correction: Correction, asked: NewEstimate) = orGone(correction.id) {
                    api.reEstimate(correction.id, asked, MealPhotos.forModel(context, correction.id)).shown()
                }

                override suspend fun delete(correction: Correction, at: Instant) = orGone(correction.id) {
                    api.deleteMeal(correction.id, at)
                    gone(context, correction.id, pairing)
                }
            }).also { if (pairing == SavedAnswers.pairing) tell(context, api, queue, before, pairing) }
        } finally {
            changes.update { it + 1 }
        }
    }

    /** Tells the owner of each change that was refused, once. Where the phone shows no notifications, Home says it, and they stay until it has. */
    private suspend fun tell(context: Context, api: CoachApi, queue: MealQueue, before: List<RefusedChange>, pairing: Int) {
        for (change in queue.refused()) {
            // Someone may have changed it on another phone: the owner goes on from how it is now.
            if (!change.isGone && change !in before) try {
                val zone = ZoneId.systemDefault()
                api.meals(change.meal.time.atZoneSameInstant(zone).toLocalDate(), zone).firstOrNull { it.id == change.id }?.let {
                    if (pairing == SavedAnswers.pairing) changedMeal(context, it)
                    queue.isNow(it)
                }
            } catch (e: IOException) {
                // As it was when they changed it, then.
            }
            if (CoachNotifications.changeRefused(context, queue.refusedChange(change.id) ?: continue)) queue.notified(change.id)
        }
    }

    /** One that is the same as a meal deleted since goes by what the phone knows of it. */
    private suspend fun CoachApi.logOnce(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal = try {
        logMeal(meal, jpeg)
    } catch (e: ServerError) {
        if (e.status != 404 || meal.sameAs == null || meal.kcal == null || meal.caption == null) throw e
        logMeal(meal.copy(sameAs = null), jpeg)
    }

    /** The server has [meal] as it is now. */
    private fun changedMeal(context: Context, meal: Meal) = SavedAnswers.on(context).change(Answer.MEALS) { SavedMeals.with(it, meal) }

    /** The server no longer has meal [id]. */
    private fun gone(context: Context, id: String, pairing: Int) {
        if (pairing == SavedAnswers.pairing) SavedAnswers.on(context).change(Answer.MEALS) { SavedMeals.without(it, id) }
    }
}

/** Sends meals captured, and corrections made, while the server couldn't be reached: see [UploadWorker]. */
class MealUploadWorker(context: Context, params: WorkerParameters) : UploadWorker(context, params) {
    override suspend fun send() = MealUploads.send(applicationContext)

    companion object {
        /** Call after queueing a meal or a correction. */
        fun schedule(context: Context) = schedule<MealUploadWorker>(context, "meal-upload")
    }
}
