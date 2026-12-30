package coach.app

import android.content.Context
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.io.File
import java.security.MessageDigest
import java.util.Locale
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Has the phone's own voice read the sentences of the medicine alarm into files, as soon as they are known: the voice can't be
 * reached before the first unlock after a restart, and goes unheard when it speaks from the background by itself.
 */
object DoseVoice {
    private const val WAIT_MS = 10_000L

    private val lock = Mutex()

    private fun folder(context: Context) = File(context.createDeviceProtectedStorageContext().filesDir, "voice")

    /** Where [sentence] is, if it could be read. */
    fun file(context: Context, sentence: String) =
        File(folder(context), MessageDigest.getInstance("SHA-256").digest(sentence.toByteArray()).joinToString("") { "%02x".format(it) } + ".wav")

    /** Everything the alarm may have to say for the plan as it is now; the rest is deleted. */
    suspend fun prepare(context: Context) {
        val plan = DoseReminders.plan(context)
        val sentences = plan?.medicines.orEmpty().flatMap { m ->
            m.times.filter { t -> t.steps.any { it.number == Steps.SPOKEN } }.flatMap { t -> t.say.map { ReminderWords.spoken(plan?.name, it, m.name) } }
        }.toSet()
        val wanted = sentences.map { file(context, it) }.toSet()
        lock.withLock { folder(context).listFiles().orEmpty().filter { it !in wanted }.forEach { it.delete() } }
        read(context, sentences)
    }

    /** Reads those [sentences] that have no file yet. */
    suspend fun read(context: Context, sentences: Collection<String>) = lock.withLock {
        val missing = sentences.filter { !file(context, it).exists() }
        if (missing.isEmpty()) return@withLock
        folder(context).mkdirs()
        var engine: TextToSpeech? = null
        try {
            val ready = withTimeoutOrNull(WAIT_MS) {
                suspendCancellableCoroutine { done ->
                    engine = TextToSpeech(context) { status -> if (done.isActive) done.resume(status == TextToSpeech.SUCCESS) }
                }
            }
            val done = if (ready == true) missing.count { read(engine!!, it, file(context, it)) } else 0
            Log.i("Coach", "medicine alarm: read $done of ${missing.size} sentences")
        } finally {
            engine?.shutdown()
        }
    }

    private suspend fun read(engine: TextToSpeech, sentence: String, file: File): Boolean {
        engine.speakPlainly()
        val partial = File(file.path + ".part")
        val ok = withTimeoutOrNull(WAIT_MS) {
            suspendCancellableCoroutine { done ->
                engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    private fun end(ok: Boolean) { if (done.isActive) done.resume(ok) }
                    override fun onStart(id: String?) = Unit
                    override fun onDone(id: String?) = end(true)
                    @Deprecated("Android still asks for it") override fun onError(id: String?) = end(false)
                    override fun onError(id: String?, code: Int) = end(false)
                })
                if (engine.synthesizeToFile(sentence, Bundle(), partial, file.name) != TextToSpeech.SUCCESS && done.isActive) done.resume(false)
            }
        }
        // Only a whole one gets the name the alarm looks for.
        if (ok == true && partial.length() > 0) return partial.renameTo(file)
        partial.delete()
        return false
    }
}

/** A little slower than usual. */
private const val RATE = 0.9f

/** What the app says is in English, and there may be no connection. */
private fun TextToSpeech.speakPlainly() {
    val best = runCatching { voices }.getOrNull().orEmpty()
        .filter { it.locale.language == "en" && !it.isNetworkConnectionRequired && TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features }
        .maxByOrNull { (if (it.locale == Locale.getDefault()) 1000 else 0) + it.quality }
    if (best != null) voice = best else language = Locale.ENGLISH
    setSpeechRate(RATE)
}

/** Says something at once, while the app is open. */
object SpokenAloud {
    private const val MOST_MS = 20_000L

    /** Until it is said; cancelled, the voice stops. A phone without a voice says nothing: it is on the screen too. */
    suspend fun say(context: Context, sentence: String) {
        var engine: TextToSpeech? = null
        try {
            withTimeoutOrNull(MOST_MS) {
                val ready = suspendCancellableCoroutine { done ->
                    engine = TextToSpeech(context) { status -> if (done.isActive) done.resume(status == TextToSpeech.SUCCESS) }
                }
                if (!ready) return@withTimeoutOrNull
                engine!!.speakPlainly()
                suspendCancellableCoroutine { done ->
                    engine!!.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                        private fun end() { if (done.isActive) done.resume(Unit) }
                        override fun onStart(id: String?) = Unit
                        override fun onDone(id: String?) = end()
                        @Deprecated("Android still asks for it") override fun onError(id: String?) = end()
                        override fun onError(id: String?, code: Int) = end()
                    })
                    if (engine!!.speak(sentence, TextToSpeech.QUEUE_FLUSH, null, "said") != TextToSpeech.SUCCESS && done.isActive) done.resume(Unit)
                }
            }
        } finally {
            engine?.shutdown()
        }
    }
}
