package coach.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.time.LocalTime
import kotlinx.coroutines.launch

/** The walking times as typed, one text per row. */
object WalkTimesInput {
    /** The most the server takes. */
    const val MAX = 8

    /** The times in [rows], in order and each once, skipping empty rows; null if any other row isn't a time of day. */
    fun times(rows: List<String>): List<LocalTime>? {
        val typed = rows.filter { it.isNotBlank() }
        return typed.mapNotNull(::parseTime).takeIf { it.size == typed.size }?.distinct()?.sorted()
    }

    /** What is wrong with them, for someone who wants them saved. No time at all is its own button. */
    fun problem(times: List<LocalTime>?): String? = when {
        times == null -> "Times are 24-hour, like 07:30 or 18:00."
        times.isEmpty() -> "Type a time, or tap “No reminder”."
        else -> null
    }
}

/** The times of day the coach reminds the user to walk, in the phone's own time zone. "No reminder" is a choice too. */
@Composable
fun WalkTimesScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    val rows = remember { mutableStateListOf("") }
    var loaded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val leaving = remember { Leaving() }
    // The times before anything was changed.
    var before by remember { mutableStateOf(emptyList<String>()) }

    LaunchedEffect(Unit) {
        attempt(onUnpaired) { api.walkTimes() }.onSuccess { stored ->
            if (!stored.isNullOrEmpty()) {
                rows.clear()
                rows.addAll(stored.map { it.format(MealWindow.HHMM) })
                before = rows.toList()
            }
            loaded = true
        }.onFailure { if (it !is NotPairedException) error = "Couldn't load your walking times: ${it.reason()}" }
    }

    fun save(times: List<LocalTime>) {
        busy = true
        error = null
        scope.launch {
            attempt(onUnpaired) { api.saveWalkTimes(times) }
                .onSuccess { onDone() }
                .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}." }
            busy = false
        }
    }

    val times = WalkTimesInput.times(rows)
    val problem = WalkTimesInput.problem(times)
    val isChanged = loaded && rows.filter { it.isNotBlank() } != before
    if (asksToSave(leaving, isChanged, canSave = problem == null, busy, onSave = { save(times.orEmpty()) }, onDone)) return

    PageTitle("When would you like to walk?")
    Text(
        "The coach reminds you once at each time, every day, wherever your phone is. One that comes while you sleep is " +
            "skipped; just after you wake, it waits up to half an hour for your steps to show you're up.",
        style = MaterialTheme.typography.bodyMedium,
    )
    rows.forEachIndexed { i, row ->
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Field(row, { rows[i] = timeTyped(it) }, Modifier.weight(1f), enabled = loaded,
                label = "Time", placeholder = "12:30", singleLine = true)
            if (rows.size > 1) TextButton(onClick = { rows.removeAt(i) }) { Text("Remove") }
        }
    }
    if (rows.size < WalkTimesInput.MAX) TextButton(enabled = loaded, onClick = { rows.add("") }) { Text("Add another time") }
    WhatIsWrong(leaving, problem.takeIf { times == null || leaving.hasTried })
    Button(enabled = loaded && !busy && problem == null, onClick = { save(times.orEmpty()) }) { Text("Save") }
    OutlinedButton(enabled = loaded && !busy, onClick = { save(emptyList()) }) { Text("No reminder") }
    OutlinedButton(onClick = { leaving.back(isChanged, onDone) }) { Text("Back") }
    WhatIsWrong(leaving, error)
}
