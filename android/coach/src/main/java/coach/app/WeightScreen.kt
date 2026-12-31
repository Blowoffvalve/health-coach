package coach.app

import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Weights as the user types and reads them: pounds on screen, kilograms on the wire. */
object WeightInput {
    const val KG_PER_LB = 0.45359237

    /** The weights that count, as on the server. */
    val KG = 35.0..300.0

    /** Weights the screens take, in pounds: inside [KG]. */
    val POUNDS = 80.0..660.0

    /** Kilograms for the pounds typed (a comma decimal too), or null if it isn't a weight a scale could show. */
    fun kg(typed: String): Double? {
        val pounds = typed.trim().replace(',', '.').toDoubleOrNull() ?: return null
        return if (pounds in POUNDS) pounds * KG_PER_LB else null
    }

    /** The server refused a weight for good. The phone checks the number first, so what's left is a clock that is ahead. */
    const val REFUSED = "The weight you typed in wasn't saved"
    const val AFTER_REFUSED = "Check the date and time on this phone, then type it in again."

    /** "212.4 lb": a scale's tenth of a pound. */
    fun pounds(kg: Double): String = String.format(Locale.US, "%.1f lb", kg / KG_PER_LB)
}

/**
 * Today's weight, typed in: the morning weigh-in prompt opens this. Saving keeps it on the phone first ([WeightUploads]) and then sends it, so
 * it is saved whatever the connection does. On the server the newest weight is the profile's, and the budget's fallback estimate follows it.
 */
@Composable
fun WeightScreen(withBudget: Boolean, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    var typed by rememberSaveable { mutableStateOf("") }
    var last by remember { mutableStateOf(WeightUploads.last(context)) }
    // The entry kept on the phone. Saveable: after a rotation the same weight can't be saved a second time.
    var savedId by rememberSaveable { mutableStateOf<String?>(null) }
    var savedKg by rememberSaveable { mutableStateOf(0.0) }
    // [WeightUploads.changed] then: it is called waiting once a try since has left it there.
    var savedAt by remember { mutableStateOf(-1) }
    var waiting by rememberSaveable { mutableStateOf(false) }
    var budget by rememberSaveable { mutableStateOf<Budget?>(null) }
    // Saveable: once a refusal is on screen, nothing else remembers it.
    var error by rememberSaveable { mutableStateOf<String?>(null) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle

    LaunchedEffect(Unit) {
        // Without a connection it shows what the phone knows.
        attempt(onUnpaired) { WeightUploads.refreshLast(context) }
        last = WeightUploads.last(context)
    }
    LaunchedEffect(savedId) {
        val id = savedId ?: return@LaunchedEffect
        try {
            attempt(onUnpaired) { WeightUploads.send(context, onScreen = id) }.onSuccess { result ->
                result?.logged?.firstOrNull { it.weight.id == id }?.let { budget = it.budget }
            }
        } finally {
            // Also when the screen is left before the server answered.
            if (WeightUploads.queue(context).has(id)) WeightUploadWorker.schedule(context)
        }
    }
    LaunchedEffect(savedId) {
        val id = savedId ?: return@LaunchedEffect
        // The queue says what became of it, as the background job may have been the one to send it. Only while the user is looking: a
        // refusal is forgotten once this has shown it.
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            WeightUploads.changed.collect { tries ->
                val queue = WeightUploads.queue(context)
                waiting = tries != savedAt && queue.has(id)
                if (queue.wasRefused(id)) {
                    error = "${WeightInput.REFUSED}. ${WeightInput.AFTER_REFUSED}"
                    savedId = null
                    queue.told(id)
                }
            }
        }
    }

    Text("Your weight", style = MaterialTheme.typography.titleLarge)
    if (savedId != null) {
        Text("Saved: ${WeightInput.pounds(savedKg)}.", style = MaterialTheme.typography.headlineSmall)
        if (waiting) Text("It's saved on this phone and will be sent later.")
        if (withBudget) budget?.remaining?.let { Text("%,d kcal left for today.".format(it)) }
        Button(onClick = onDone) { Text("Done") }
        return
    }
    Text(
        "Weigh yourself after the bathroom and before breakfast, then type the number." +
            if (withBudget) " It keeps today's budget true to you." else "",
        style = MaterialTheme.typography.bodyMedium,
    )
    last?.let {
        val day = it.time.atZoneSameInstant(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("EEE d MMM"))
        Text("Last: ${WeightInput.pounds(it.weightKg)} on $day, ${Labels.weightFrom(it.source)}", style = MaterialTheme.typography.bodySmall)
    }
    val kg = WeightInput.kg(typed)
    OutlinedTextField(typed, { text -> typed = text.filter { it.isDigit() || it == '.' || it == ',' }.take(6) },
        label = { Text("Weight, lb") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
    if (typed.isNotBlank() && kg == null) Text("Type your weight in pounds, like 212.4.", color = MaterialTheme.colorScheme.error)
    Row {
        Button(enabled = kg != null, onClick = {
            // A second tap before the screen has changed.
            if (savedId == null) try {
                error = null
                savedId = WeightUploads.add(context, kg!!).id
                savedKg = kg
                savedAt = WeightUploads.changed.value
            } catch (e: Exception) {
                error = "Couldn't save it on this phone: ${e.reason()}."
            }
        }) { Text("Save") }
        Spacer(Modifier.width(12.dp))
        OutlinedButton(onClick = onDone) { Text("Back") }
    }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}
