package coach.app

import android.content.Context
import androidx.work.WorkerParameters
import java.io.File
import java.time.OffsetDateTime
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/** The app's one weight queue, and sending it to the paired server. */
object WeightUploads {
    private val changes = MutableStateFlow(0)

    /** Goes up after each try at sending, whoever made it: what became of a weight may have changed. */
    val changed: StateFlow<Int> get() = changes

    /** In app-private files (not the cache, which Android may clear): it is the only copy of the weight. */
    fun queue(context: Context) = WeightQueue(File(context.filesDir, "weight-queue"), Settings(context).circle)

    /** Queues a weight measured now, and takes down the weigh-in it answers: the weight is logged on the phone. */
    fun add(context: Context, kg: Double): PendingWeight =
        queue(context).add(kg, OffsetDateTime.now()).also { CoachNotifications.weighedIn(context) }

    /**
     * Sends whatever is queued; null when the phone isn't paired or the owner hasn't agreed (the weights wait). The user is told of each one
     * refused for good, but for [onScreen]: the entry of the screen that is sending, which says so itself ([WeightQueue.wasRefused]).
     */
    suspend fun send(context: Context, onScreen: String? = null): SendResult<PendingWeight, LoggedWeight>? {
        val settings = Settings(context)
        // Together, before waiting for a turn: should the phone be paired for someone else meanwhile, these still go where they belong.
        val queue = queue(context)
        val api = api(settings) ?: return null
        val token = settings.appToken
        val result = try {
            queue.send { weight ->
                // The last one counts while offline, unless the server has a newer one.
                api.logWeight(weight).also { if (settings.appToken == token) settings.lastWeight = WeightQueue.last(settings.lastWeight, listOf(weight)) }
            }
        } finally {
            changes.update { it + 1 }
        }
        val untold = queue.refused().filter { it.id != onScreen }
        // Without notifications Home says it, and they stay until it has.
        if (untold.isNotEmpty() && CoachNotifications.weightRefused(context)) untold.forEach { queue.notified(it.id) }
        return result
    }

    /** The last weight, typed in or synced, as far as this phone knows. */
    fun last(context: Context): Weight? = WeightQueue.last(Settings(context).lastWeight, queue(context).pending())

    /** Asks the server for its newest weight, for [last]. */
    suspend fun refreshLast(context: Context) {
        val settings = Settings(context)
        val api = api(settings) ?: return
        val token = settings.appToken
        val before = settings.lastWeight
        val newest = api.weights().lastOrNull()
        // Paired again meanwhile, perhaps for someone else.
        if (settings.appToken != token) return
        // One sent while the server was answering may be missing from its answer.
        val sent = settings.lastWeight?.takeIf { it != before }
        settings.lastWeight = listOfNotNull(newest, sent).maxByOrNull { it.time.toInstant() }
    }

    private fun api(settings: Settings) = if (settings.active) CoachApi(settings.serverUrl!!, settings.appToken!!) else null
}

/** Sends weights typed in while the server couldn't be reached: see [UploadWorker]. */
class WeightUploadWorker(context: Context, params: WorkerParameters) : UploadWorker(context, params) {
    override suspend fun send() = WeightUploads.send(applicationContext)

    companion object {
        /** Call after queueing a weight that couldn't be sent at once. */
        fun schedule(context: Context) = schedule<WeightUploadWorker>(context, "weight-upload")
    }
}
