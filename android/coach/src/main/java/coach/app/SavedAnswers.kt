package coach.app

import android.content.Context
import java.io.File
import java.io.IOException
import java.time.Instant
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONArray
import org.json.JSONObject

/** What the app shows from the server also without a connection (#179). [CoachApi.answer] asks for each. */
enum class Answer {
    TODAY, ACTIVITY, MEALS, RECENT_MEALS, RISES, REMINDERS, ALERTS,

    /** What the charts compare with, and the weights they show. */
    CHARTS, WEIGHTS,

    /** The owner's choices and who can see their data, for Privacy. Kept with [Settings.keep]. */
    CONSENT;

    internal val file = "${name.lowercase()}.json"
}

/**
 * The server's last good answers, as it sent them, kept in [dir] (app-private storage) so that a screen shows them at once and then
 * refreshes. A failed refresh leaves what there is. What the owner answers on the phone is changed here too ([change]), so that it doesn't
 * come back. They are deleted when the phone is unpaired or paired again, and when coach is turned off ([clear]).
 */
class SavedAnswers(private val dir: File) {
    /** The answer as [parse] reads it; null without one, and for one this version of the app can't read. */
    fun <T> read(answer: Answer, parse: (JSONObject) -> T): T? = runCatching { load(answer)?.let(parse) }.getOrNull()

    /** When the server gave it. */
    fun time(answer: Answer): Instant? = File(dir, answer.file).lastModified().takeIf { it > 0 }?.let(Instant::ofEpochMilli)

    private fun load(answer: Answer): JSONObject? = synchronized(lock) { File(dir, answer.file).takeIf { it.exists() }?.readText() }?.let(::JSONObject)

    /**
     * Asks for all of [which] with [fetch], at the same time, and keeps each as it comes. One the owner changed meanwhile is asked for again:
     * the answer may be from before. One that fails keeps what there was and doesn't stop the others; [atOnce] says what is thrown.
     * [since]: [pairing] from before [fetch] knew which server to ask: what comes for an earlier pairing is let go.
     */
    suspend fun refresh(which: Collection<Answer>, since: Int, fetch: suspend (Answer) -> JSONObject) =
        atOnce(which.map { answer -> { refresh(answer, since, fetch) } })

    private suspend fun refresh(answer: Answer, since: Int, fetch: suspend (Answer) -> JSONObject) {
        repeat(TRIES) {
            val before = synchronized(lock) { changes[answer] ?: 0 }
            val body = fetch(answer)
            synchronized(lock) {
                if (since != pairing) return
                if (before == (changes[answer] ?: 0)) return write(answer, body)
            }
        }
    }

    fun keep(answer: Answer, body: JSONObject) = synchronized(lock) {
        changes.merge(answer, 1, Int::plus)
        write(answer, body)
    }

    /** Changes the saved answer as the owner just did, by what [how] makes of it. */
    fun change(answer: Answer, how: (JSONObject) -> JSONObject) = synchronized(lock) {
        changes.merge(answer, 1, Int::plus)
        val changed = runCatching { load(answer)?.let(how) }.getOrNull() ?: return@synchronized
        write(answer, changed)
    }

    private fun write(answer: Answer, body: JSONObject) {
        try {
            dir.mkdirs()
            // Whole or not at all.
            val tmp = File(dir, "${answer.file}.tmp")
            tmp.writeText(body.toString())
            if (!tmp.renameTo(File(dir, answer.file))) throw IOException("couldn't rename")
        } catch (e: IOException) {
            // No room, say. Rather none than one the owner has changed since.
            File(dir, answer.file).delete()
        }
        written.update { it + 1 }
    }

    fun clear() = synchronized(lock) {
        pairing++
        dir.listFiles().orEmpty().forEach { it.delete() }
        written.update { it + 1 }
    }

    companion object {
        private const val TRIES = 3

        // For the process, not per [dir]: screens and background jobs share the files.
        private val lock = Any()
        private val changes = mutableMapOf<Answer, Int>()
        private val written = MutableStateFlow(0)

        /** Goes up whenever a saved answer changed. */
        val changed: StateFlow<Int> get() = written

        /** Goes up when they are deleted. */
        @Volatile
        var pairing = 0
            private set

        fun on(context: Context) = SavedAnswers(File(context.filesDir, "answers"))

        /** [refresh] from the paired server; nothing while the phone isn't paired or the owner hasn't agreed. */
        suspend fun refresh(context: Context, which: Collection<Answer>) {
            val since = pairing
            val settings = Settings(context)
            if (!settings.agreed) return
            val api = CoachApi(settings.serverUrl ?: return, settings.appToken ?: return)
            on(context).refresh(which, since, api::answer)
        }

        /** What Home shows with these [modules]. */
        fun ofHome(modules: Modules): List<Answer> = listOfNotNull(
            Answer.ALERTS, Answer.REMINDERS, Answer.TODAY,
            Answer.MEALS.takeIf { Module.MEALS in modules },
            // One Home's also on the other: the owner may switch without a connection.
            Answer.ACTIVITY,
            Answer.RISES.takeIf { modules.missedMeals },
            Answer.RECENT_MEALS.takeIf { Module.MEALS in modules },
            Answer.CHARTS, Answer.WEIGHTS,
        )
    }
}

/**
 * Makes all of [calls] to the server at the same time, as each waits mostly for the network. One that fails doesn't stop the others. Once all
 * are done it throws, once, what goes for more than one call: the phone isn't paired, or the owner hasn't agreed, or there is no connection.
 * Any other failure is left for the next time.
 */
internal suspend fun atOnce(calls: List<suspend () -> Unit>) {
    val failed = coroutineScope {
        calls.map { call ->
            async {
                try {
                    call()
                    null
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    e
                }
            }
        }.awaitAll()
    }
    throw failed.firstOrNull { it is NotPairedException } ?: failed.firstOrNull { it is NotAgreedException } ?: failed.firstOrNull { it is OutOfReachException } ?: return
}

/** The objects in the list [name] of an answer. */
internal fun <T> JSONObject.list(name: String, parse: (JSONObject) -> T): List<T> = getJSONArray(name).let { all -> (0 until all.length()).map { parse(all.getJSONObject(it)) } }

/** The answer with, in its list [name], what [how] makes of each; null takes one out. */
internal fun JSONObject.each(name: String, how: (JSONObject) -> JSONObject?): JSONObject = put(name, JSONArray(list(name, how).filterNotNull()))
