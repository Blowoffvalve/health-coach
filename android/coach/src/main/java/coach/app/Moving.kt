package coach.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Button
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import com.google.zxing.qrcode.encoder.Encoder
import java.net.URI
import java.net.URLDecoder
import java.security.SecureRandom
import java.time.Instant
import java.util.Base64
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Where an owner's old phone is paired, and the [code] it shows to move to a new one (`coach/moving.py`). */
data class MoveLink(val server: String, val code: String) {
    /** What the square on the old phone holds: the server's page, which has the app and a link that opens it here. */
    val page: String get() = "${server.trimEnd('/')}/move/$code"

    /** Whether this is the [own] server the app was built for. Any web page can open the app with a link to another. */
    fun isFrom(own: String) = own.isNotEmpty() && server.trimEnd('/') == own.trimEnd('/')

    companion object {
        /** The page's `coach://move` link; null for any other. */
        fun parse(url: String?): MoveLink? {
            val link = runCatching { URI(url!!) }.getOrNull()?.takeIf { it.scheme == "coach" && it.host == "move" } ?: return null
            val fields = link.rawQuery.orEmpty().split("&").associate { it.substringBefore("=") to URLDecoder.decode(it.substringAfter("=", ""), Charsets.UTF_8) }
            val server = fields["server"]?.takeIf { s -> runCatching { URI(s) }.getOrNull()?.let { it.scheme in setOf("http", "https") && it.host != null } == true }
            return MoveLink(server ?: return null, fields["code"]?.ifEmpty { null } ?: return null)
        }
    }
}

/** A move to this new phone: [token], which it makes itself, is its app token once the old phone picks its number. */
data class PendingMove(val link: MoveLink, val token: String) {
    constructor(link: MoveLink) : this(link, Base64.getUrlEncoder().withoutPadding().encodeToString(ByteArray(32).also(SecureRandom()::nextBytes)))
}

/** What the old phone's pick came to. */
enum class PickResult {
    /** The new phone is paired, and this one no longer is. */
    MOVED, WRONG,

    /** Nothing to pick from any more. */
    ENDED;

    companion object {
        fun of(wire: String) = when (wire) {
            "moved" -> MOVED
            "wrong" -> WRONG
            else -> ENDED
        }
    }
}

/** The old phone's side of a move: the [numbers] to pick from, null until the code is scanned. [expires] null: none under way. */
data class MoveState(val numbers: List<Int>?, val expires: Instant?) {
    companion object {
        /** `GET /phone/move`. */
        fun parse(o: JSONObject) = MoveState(
            o.optJSONArray("numbers")?.let { n -> (0 until n.length()).map(n::getInt) },
            if (o.isNull("expires")) null else Instant.parse(o.getString("expires")),
        )
    }
}

/** [text] as a QR code, true where it is black. */
fun qrSquare(text: String): List<List<Boolean>> {
    val matrix = Encoder.encode(text, ErrorCorrectionLevel.M).matrix
    return List(matrix.height) { y -> List(matrix.width) { x -> matrix.get(x, y).toInt() == 1 } }
}

@Composable
private fun ColumnScope.QrCode(text: String) {
    val square = remember(text) { qrSquare(text) }
    // White around it, also in the dark: cameras need the edge.
    Canvas(Modifier.align(Alignment.CenterHorizontally).widthIn(max = 280.dp).fillMaxWidth().aspectRatio(1f)
        .background(Color.White).padding(20.dp).semantics { contentDescription = "Square code to scan" }) {
        val dot = size.width / square.size
        square.forEachIndexed { y, row ->
            // Slightly larger than their place, so no light shows between them.
            row.forEachIndexed { x, black -> if (black) drawRect(Color.Black, Offset(x * dot, y * dot), Size(dot + .5f, dot + .5f)) }
        }
    }
}

@Composable
internal fun BigButton(text: String, onClick: () -> Unit, enabled: Boolean = true) =
    Button(onClick, wide, enabled) { Text(text) }

@Composable
internal fun BigOutlinedButton(text: String, onClick: () -> Unit, enabled: Boolean = true) =
    OutlinedButton(onClick, wide, enabled) { Text(text) }

@Composable
private fun Problem(text: String) = Text(text, color = MaterialTheme.colorScheme.error)

private const val TOO_LONG = "That took too long. Scan this new square."

private enum class MoveStep { CODE, NUMBERS, WRONG }

/**
 * The old phone: shows the code, then asks which number the new phone shows. [unsentMeals]: how many would stay behind.
 * [onMoved]: the server no longer takes this phone.
 */
@Composable
fun ColumnScope.MoveScreen(api: CoachApi, server: String, unsentMeals: Int, onUnpaired: () -> Unit, onMoved: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    // Kept when the phone is turned: a new code would end the new phone's number.
    var step by rememberSaveable { mutableStateOf(MoveStep.CODE) }
    var code by rememberSaveable { mutableStateOf<String?>(null) }
    var numbers by rememberSaveable { mutableStateOf<List<Int>>(emptyList()) }
    var problem by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    // A pick may have reached the server though its answer never came: then being refused means it was the right one.
    var picked by rememberSaveable { mutableStateOf(false) }

    fun ask(block: suspend () -> Unit) {
        busy = true
        problem = null
        scope.launch {
            attempt({ if (picked) onMoved() else onUnpaired() }) { block() }.onFailure { if (it !is NotPairedException) problem = "Couldn't reach the server: ${it.reason()}." }
            busy = false
        }
    }
    fun start(why: String? = null) {
        step = MoveStep.CODE
        code = null
        picked = false
        ask {
            code = api.startMove()
            problem = why
        }
    }
    LaunchedEffect(Unit) {
        // Back here after leaving: a number the new phone shows still counts.
        if (code == null && step == MoveStep.CODE) ask {
            val waiting = api.moveState().numbers
            if (waiting == null) code = api.startMove() else { numbers = waiting; step = MoveStep.NUMBERS }
        }
    }

    when (step) {
        MoveStep.CODE -> {
            TextButton(onClick = onDone) { Text("‹ Back") }
            Text("Move to a new phone", style = MaterialTheme.typography.headlineSmall)
            Text("Point your new phone's camera at this square.")
            code?.let { QrCode(MoveLink(server, it).page) } ?: if (problem == null) Text("…") else Unit
            Text("Keep both phones next to you.")
            if (unsentMeals > 0) Text(if (unsentMeals == 1) "1 meal hasn't been sent yet. It stays on this phone if you move now."
                else "$unsentMeals meals haven't been sent yet. They stay on this phone if you move now.", fontWeight = FontWeight.SemiBold)
            problem?.let { Problem(it) }
            if (code == null && problem != null) BigButton("Try again", { start() }, !busy)
            else BigButton("My new phone shows a number", enabled = code != null && !busy, onClick = {
                ask {
                    val now = api.moveState()
                    when {
                        now.numbers != null -> { numbers = now.numbers; step = MoveStep.NUMBERS }
                        now.expires == null -> start(TOO_LONG)
                        else -> problem = "Your new phone hasn't got a number yet. Scan the square, then open the app on the new phone."
                    }
                }
            })
            Text("Phone lost or broken? Call the person who set up the app.", style = MaterialTheme.typography.bodyMedium)
        }
        MoveStep.NUMBERS -> {
            Text("Which number is on your new phone?", style = MaterialTheme.typography.headlineSmall)
            for (number in numbers) {
                OutlinedButton(enabled = !busy, modifier = Modifier.fillMaxWidth().heightIn(min = 88.dp), onClick = {
                    ask {
                        picked = true
                        when (api.pickNumber(number)) {
                            PickResult.MOVED -> onMoved()
                            PickResult.WRONG -> { picked = false; step = MoveStep.WRONG }
                            PickResult.ENDED -> start(TOO_LONG)
                        }
                    }
                }) { Text("$number", fontSize = 40.sp, fontWeight = FontWeight.Bold) }
            }
            problem?.let { Problem(it) }
            BigOutlinedButton("I don't see a number", { start() }, !busy)
        }
        MoveStep.WRONG -> {
            Text("That wasn't the number", style = MaterialTheme.typography.headlineSmall)
            Text("Nothing has moved. This phone still works as before.")
            BigButton("Start again", { start() })
            BigOutlinedButton("Leave it for now", onDone)
        }
    }
}

/** The old phone, once the new one has taken over. */
@Composable
fun MovedScreen() {
    Text("Your new phone is ready", style = MaterialTheme.typography.headlineSmall)
    Text("This old phone has stopped. It can't see your data or remind you any more.")
    Text("Your new phone will now ask to turn on a few settings.")
}

/**
 * The new phone: shows its number until the old one picks it. [link] opened the app; without one it goes on with the
 * [pending] move. [keep] remembers a move, or forgets it.
 */
@Composable
fun ColumnScope.NewPhoneScreen(link: MoveLink?, pending: PendingMove?, keep: (PendingMove?) -> Unit, onPaired: (PendingMove) -> Unit, onCancel: () -> Unit) {
    var move by remember(link) { mutableStateOf(pending?.takeIf { link == null || it.link == link }) }
    var trusted by remember(link) { mutableStateOf(link == null || move != null || link.isFrom(BuildConfig.DEFAULT_SERVER)) }
    var number by remember(link) { mutableStateOf<Int?>(null) }
    var problem by remember(link) { mutableStateOf<String?>(null) }
    // The server's answer won't change: the old phone has to start again.
    var ended by remember(link) { mutableStateOf<String?>(null) }

    if (!trusted && link != null) {
        Text("Is this your own old phone's square?", style = MaterialTheme.typography.headlineSmall)
        Text("It connects this phone to ${URI(link.server).host}, which will then get your health data. Go on only if you just scanned the square on your old phone.")
        BigButton("Yes, go on", { trusted = true })
        BigOutlinedButton("Cancel", onCancel)
        return
    }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(link) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (ended == null) {
                attempt({}) {
                    // Kept before the server hears of it, so an answer that gets lost can be asked for again.
                    val now = move ?: PendingMove(link!!).also { keep(it); move = it }
                    number = CoachApi(now.link.server).moveNumber(now)
                    if (number == null) onPaired(now)
                }.onSuccess {
                    problem = null
                    if (number == null) return@repeatOnLifecycle
                }.onFailure {
                    // Too many tries (429) and a server that is restarting (5xx) pass; the rest are final.
                    if (it is ServerError && it.status in setOf(404, 409, 410)) {
                        keep(null)
                        number = null
                        ended = it.message
                    } else problem = it.reason()
                }
                delay(POLL_MS)
            }
        }
    }
    if (ended != null) {
        Text("That didn't work", style = MaterialTheme.typography.headlineSmall)
        Text("On your old phone, open Move to a new phone again. Then point this phone's camera at the new square.")
        Text("The server said: $ended.", style = MaterialTheme.typography.bodyMedium)
        BigOutlinedButton("I have a code from someone", onCancel)
        return
    }
    Text("Your number is", style = MaterialTheme.typography.headlineSmall)
    Text(number?.toString() ?: "…", Modifier.align(Alignment.CenterHorizontally), fontSize = 96.sp, fontWeight = FontWeight.Bold)
    Text("Now look at your old phone. It asks which number you see here.")
    problem?.let { Problem("Couldn't reach the server: $it. Trying again.") }
    Text("The number lasts 30 minutes.", style = MaterialTheme.typography.bodyMedium)
    // The way out if the old phone breaks meanwhile.
    TextButton(onClick = onCancel) { Text("I have a code from someone") }
}

private const val POLL_MS = 2_000L
