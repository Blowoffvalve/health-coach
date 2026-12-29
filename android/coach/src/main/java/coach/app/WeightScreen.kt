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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.launch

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

    /** "212.4 lb": a scale's tenth of a pound. */
    fun pounds(kg: Double): String = String.format(Locale.US, "%.1f lb", kg / KG_PER_LB)
}

/**
 * Today's weight, typed in: the morning weigh-in prompt opens this. Saving updates the profile's weight, so the budget's
 * fallback estimate follows it. The entry's id makes a retry after a dropped connection safe.
 */
@Composable
fun WeightScreen(api: CoachApi, withBudget: Boolean, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var typed by rememberSaveable { mutableStateOf("") }
    // The entry's id: a retry of the same number stores it once. A new number is a new entry, so a correction typed
    // after a save whose answer was lost isn't answered with the old weight.
    var id by rememberSaveable { mutableStateOf(UUID.randomUUID().toString()) }
    var last by remember { mutableStateOf<Weight?>(null) }
    var saved by remember { mutableStateOf<LoggedWeight?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        // Only a hint: the screen works without it.
        attempt(onUnpaired) { api.weights() }.onSuccess { last = it.lastOrNull() }
    }

    Text("Your weight", style = MaterialTheme.typography.titleLarge)
    saved?.let { logged ->
        Text("Saved: ${WeightInput.pounds(logged.weight.weightKg)}.", style = MaterialTheme.typography.headlineSmall)
        if (withBudget) logged.budget.remaining?.let { Text("%,d kcal left for today.".format(it)) }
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
    OutlinedTextField(typed, { text ->
        val next = text.filter { it.isDigit() || it == '.' || it == ',' }.take(6)
        if (next != typed) id = UUID.randomUUID().toString()
        typed = next
    },
        label = { Text("Weight, lb") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
    if (typed.isNotBlank() && kg == null) Text("Type your weight in pounds, like 212.4.", color = MaterialTheme.colorScheme.error)
    Row {
        Button(enabled = kg != null && !busy, onClick = {
            busy = true
            scope.launch {
                attempt(onUnpaired) { api.logWeight(id, kg!!) }
                    .onSuccess { saved = it; CoachNotifications.weighedIn(context) }
                    .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
                busy = false
            }
        }) { Text("Save") }
        Spacer(Modifier.width(12.dp))
        OutlinedButton(onClick = onDone) { Text("Back") }
    }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}
