package coach.app

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ListenableWorker
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.cancellation.CancellationException

/*
 * What waits on the phone until the server has it: meals and what was changed about them ([MealQueue]), and weights ([WeightQueue]), follow the
 * same rules.
 */

/**
 * What one try at sending did: what the server answered for each entry it now has, the entries it refused for good
 * (no longer waiting), and why the rest are still waiting (null if none are).
 */
data class SendResult<T, R>(val logged: List<R>, val dropped: List<T>, val problem: String?)

/** 4xx answers that mean "not now" rather than "never": AI switched off, request timeout, too many requests. */
private val RETRYABLE = setOf(403, 408, 429)

/** Whether the server may take it later. Otherwise it is refused for good. */
internal val ServerError.isForNow: Boolean get() = status >= 500 || status in RETRYABLE

/**
 * Sends the entries of [waiting] through [upload] in order; [done] takes each off the queue, `refused` or stored.
 * - Server unreachable: stop; the rest would fail too, so they wait for the next call.
 * - Server error (5xx, e.g. the model found no food), busy (429), timed out (408), or a photo taken before the owner
 *   switched AI off (403): keep that entry for the next call and go on, so it can't hold up newer ones.
 * - Any other 4xx (a meal deleted since an earlier try reached it, a photo it can't read): refused for good.
 * Throws [NotPairedException], leaving that entry and the rest waiting.
 */
internal suspend fun <T, R> sendWaiting(waiting: List<T>, upload: suspend (T) -> R, done: (T, refused: Boolean) -> Unit): SendResult<T, R> {
    val logged = mutableListOf<R>()
    val dropped = mutableListOf<T>()
    var problem: String? = null
    for (entry in waiting) {
        try {
            logged += upload(entry)
        } catch (e: NotPairedException) {
            throw e
        } catch (e: ServerError) {
            if (e.isForNow) {
                problem = e.message
                continue
            }
            dropped += entry
            done(entry, true)
            continue
        } catch (e: IOException) {
            return SendResult(logged, dropped, e.message ?: e.javaClass.simpleName)
        }
        done(entry, false)
    }
    return SendResult(logged, dropped, problem)
}

/** What only this phone has: lost to the owner's data if they move to a new phone or turn off coach now. */
data class Unsent(val meals: Int = 0, val weights: Int = 0, val changes: Int = 0) {
    /** "1 meal, 1 change to a meal and 2 weights haven't been sent yet." with what becomes of it ([one]) or them ([more]); null with nothing waiting. */
    fun warning(one: String, more: String): String? {
        val all = listOfNotNull(count(meals, "meal", "meals"), count(changes, "change to a meal", "changes to meals"), count(weights, "weight", "weights"))
        val what = listOf(all.dropLast(1).joinToString(", "), all.lastOrNull().orEmpty()).filter { it.isNotEmpty() }.joinToString(" and ")
        return when (meals + weights + changes) {
            0 -> null
            1 -> "$what hasn't been sent yet. $one"
            else -> "$what haven't been sent yet. $more"
        }
    }

    private fun count(n: Int, one: String, more: String) = if (n == 0) null else if (n == 1) "1 $one" else "$n $more"

    companion object {
        fun on(context: Context): Unsent {
            val meals = MealUploads.queue(context)
            // One meal, whether or not it was also changed.
            return Unsent(meals.pending().size, WeightUploads.queue(context).pending().size, meals.corrections().count { !meals.has(it.id) })
        }
    }
}

/**
 * Sends what waited while the server couldn't be reached, as soon as the phone has a network again. Until nothing waits
 * it retries (linear backoff, so the gap stays short), and the 15-minute sync tries too.
 */
abstract class UploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    /** Null: nothing may be sent now. */
    protected abstract suspend fun send(): SendResult<*, *>?

    final override suspend fun doWork(): Result = try {
        if (send()?.problem != null) Result.retry() else Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: NotPairedException) {
        Result.failure()
    } catch (e: Exception) {
        Result.retry()
    }

    companion object {
        /** KEEP: one waiting job of this [name] is enough; it sends everything in its queue. */
        inline fun <reified W : ListenableWorker> schedule(context: Context, name: String) {
            val request = OneTimeWorkRequestBuilder<W>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(name, ExistingWorkPolicy.KEEP, request)
        }
    }
}
