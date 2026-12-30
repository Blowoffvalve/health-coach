package coach.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** The blood pressure the server heard, not stored yet. [at]: when it was said, as the server has it. [say]: what to read out, null for someone who chose text. */
data class SpokenReading(val systolic: Int, val diastolic: Int, val at: String, val say: String?) {
    fun toJson(): JSONObject = JSONObject().put("systolic", systolic).put("diastolic", diastolic).put("at", at)

    companion object {
        /** `POST /blood-pressure/say`; null when it wasn't clear. */
        fun parse(o: JSONObject): SpokenReading? = o.optJSONObject("heard")?.let {
            SpokenReading(it.getInt("systolic"), it.getInt("diastolic"), it.getString("at"), if (o.isNull("say")) null else o.getString("say"))
        }
    }
}

/** What came of listening once. */
sealed interface Listened {
    /** The owner hasn't said yes to voice, or the server can't have it written down: they type. */
    data object NotAllowed : Listened

    /** Android doesn't let the app use the microphone. */
    data object NoMicrophone : Listened
    data object Unclear : Listened
    data class Heard(val reading: SpokenReading) : Listened

    companion object {
        /** Asks the server first, each time, so that after a "no" the microphone is never opened. [record] answers null if it recorded nothing. */
        suspend fun once(allowed: suspend () -> Boolean, microphone: suspend () -> Boolean, record: suspend () -> ByteArray?,
                         send: suspend (ByteArray) -> SpokenReading?): Listened {
            if (!allowed()) return NotAllowed
            if (!microphone()) return NoMicrophone
            val recording = record() ?: return Unclear
            return send(recording)?.let(::Heard) ?: Unclear
        }
    }
}

/** Records speech into memory, never into a file. */
object Microphone {
    const val RATE = 16_000

    /** Someone who forgets to say they are done is done after this long. */
    const val MOST_SECONDS = 15

    fun isAllowed(context: Context) = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** Until [done], as a WAV file's bytes; null if there was no sound at all. Cancelled, what was recorded is gone. */
    @SuppressLint("MissingPermission") // Listened.once asks for it first.
    suspend fun record(done: () -> Boolean): ByteArray? = withContext(Dispatchers.IO) {
        val chunk = ByteArray(RATE / 5)  // a tenth of a second
        val smallest = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
            maxOf(smallest, chunk.size * 10))
        try {
            if (recorder.state != AudioRecord.STATE_INITIALIZED) throw IOException("the microphone can't be used now")
            recorder.startRecording()
            val sound = ByteArrayOutputStream()
            while (!done() && sound.size() < MOST_SECONDS * RATE * 2) {
                ensureActive()
                val read = recorder.read(chunk, 0, chunk.size)
                if (read < 0) throw IOException("the microphone stopped")
                sound.write(chunk, 0, read)
            }
            if (sound.size() == 0) null else wav(sound.toByteArray())
        } finally {
            recorder.release()
        }
    }

    /** [pcm], 16-bit mono at [RATE], with the header that makes it a WAV file. */
    fun wav(pcm: ByteArray): ByteArray = ByteBuffer.allocate(44 + pcm.size).order(ByteOrder.LITTLE_ENDIAN)
        .put("RIFF".toByteArray()).putInt(36 + pcm.size).put("WAVEfmt ".toByteArray()).putInt(16).putShort(1).putShort(1)
        .putInt(RATE).putInt(RATE * 2).putShort(2).putShort(16).put("data".toByteArray()).putInt(pcm.size).put(pcm).array()
}

private enum class Stage { LISTEN, HEARD, UNCLEAR, NO_MICROPHONE, FAILED }

/**
 * The owner says a blood pressure reading (#158): the approved wireframes `bp-say`, `bp-heard` and `bp-unheard`. It is stored only once they
 * have seen what was heard and said yes. [onType]: the page to type it in; [onSaved]: whether it is very high.
 */
@Composable
fun SayReadingScreen(api: CoachApi, onUnpaired: () -> Unit, onType: () -> Unit, onSaved: (Boolean) -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var stage by rememberSaveable { mutableStateOf(Stage.LISTEN) }
    // What POST /blood-pressure/say answered, as it came.
    var heard by rememberSaveable { mutableStateOf<String?>(null) }
    var problem by rememberSaveable { mutableStateOf<String?>(null) }
    var listening by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    val saidIt = remember { AtomicBoolean() }
    var asked by remember { mutableStateOf<CompletableDeferred<Boolean>?>(null) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { asked?.complete(it) }
    BackHandler(onBack = onDone)
    // Out of sight it doesn't listen, and what it has so far is dropped.
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) { if (listening) stage = Stage.UNCLEAR }

    LaunchedEffect(stage) {
        if (stage != Stage.LISTEN) return@LaunchedEffect
        saidIt.set(false)
        heard = null
        attempt(onUnpaired) {
            Listened.once(
                allowed = api::canSayReading,
                microphone = {
                    Microphone.isAllowed(context) || CompletableDeferred<Boolean>().also { asked = it; ask.launch(Manifest.permission.RECORD_AUDIO) }.await()
                },
                record = {
                    listening = true
                    try { Microphone.record(saidIt::get) } finally { listening = false }
                },
                send = { recording -> api.hearReading(recording).also { heard = it.toString() }.let(SpokenReading::parse) },
            )
        }.onSuccess {
            when (it) {
                Listened.NotAllowed -> onType()
                Listened.NoMicrophone -> stage = Stage.NO_MICROPHONE
                Listened.Unclear -> stage = Stage.UNCLEAR
                is Listened.Heard -> stage = Stage.HEARD
            }
        }.onFailure {
            if (it !is NotPairedException) {
                problem = it.reason()
                stage = Stage.FAILED
            }
        }
    }

    TextButton(onClick = onDone) { Text("‹ Readings") }
    val reading = heard?.let { SpokenReading.parse(JSONObject(it)) }
    when (stage) {
        Stage.LISTEN -> {
            Title("Say both numbers")
            Text("For example: “One thirty-five over eighty-two.”", style = MaterialTheme.typography.titleLarge)
            Row(Modifier.heightIn(min = 48.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                if (listening) {
                    Icon(painterResource(R.drawable.ic_mic), contentDescription = null)
                    Text("Listening", fontWeight = FontWeight.SemiBold)
                } else Text("One moment…")
            }
            Big("I've said it", enabled = listening) { saidIt.set(true) }
            OutlinedButton(onClick = onType) { Text("Type it instead") }
        }
        Stage.HEARD -> if (reading != null) {
            LaunchedEffect(heard) { reading.say?.let { SpokenAloud.say(context, it) } }
            Title("Is this right?")
            Text("${reading.systolic}/${reading.diastolic}", style = MaterialTheme.typography.displayLarge, fontWeight = FontWeight.Bold)
            Big("Yes, save it", enabled = !saving) {
                saving = true
                problem = null
                scope.launch {
                    attempt(onUnpaired) { api.saveSpokenReading(reading) }.onSuccess(onSaved)
                        .onFailure { if (it !is NotPairedException) problem = "Couldn't save it: ${it.reason()}. Try again." }
                    saving = false
                }
            }
            problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            OutlinedButton(enabled = !saving, onClick = { problem = null; stage = Stage.LISTEN }) { Text("No, say it again") }
            OutlinedButton(enabled = !saving, onClick = onType) { Text("Type it instead") }
        }
        Stage.UNCLEAR, Stage.FAILED -> {
            Title(if (stage == Stage.UNCLEAR) "I didn't catch both numbers" else "That didn't work")
            if (stage == Stage.FAILED) problem?.let { Text("The reason: $it.") }
            Text("Nothing is saved yet.")
            Button(onClick = { problem = null; stage = Stage.LISTEN }) { Text("Say it again") }
            OutlinedButton(onClick = onType) { Text("Type it instead") }
        }
        Stage.NO_MICROPHONE -> {
            Title("The app can't use the microphone")
            Text("To say a reading, allow the microphone for Coach in the phone's settings.")
            Button(onClick = onType) { Text("Type it instead") }
        }
    }
}

@Composable
private fun Title(text: String) = Text(text, style = MaterialTheme.typography.headlineSmall)

@Composable
private fun Big(text: String, enabled: Boolean, onClick: () -> Unit) {
    Button(onClick, Modifier.fillMaxWidth().heightIn(min = 72.dp), enabled) { Text(text, style = MaterialTheme.typography.titleLarge) }
}
