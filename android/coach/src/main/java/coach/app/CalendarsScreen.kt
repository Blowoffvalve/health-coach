package coach.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.time.Instant
import kotlinx.coroutines.launch

/**
 * The calendars the coach reads to time walks and meal prompts around meetings: each added by pasting its private
 * iCal link, which goes to the NAS and is never shown again. At onboarding ([onboarding]) "I don't use a calendar"
 * skips it; from the home screen it returns with Back.
 */
@Composable
fun CalendarsScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit, onboarding: Boolean) {
    val scope = rememberCoroutineScope()
    var calendars by remember { mutableStateOf<List<CalendarStatus>>(emptyList()) }
    var name by remember { mutableStateOf("Work") }
    var link by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        attempt(onUnpaired) { api.calendars() }
            .onSuccess { stored ->
                calendars = stored.orEmpty()
                if (calendars.any { it.name.equals("Work", ignoreCase = true) }) name = "Personal"
            }
            .onFailure { if (it !is NotPairedException) error = "Couldn't load your calendars: ${it.reason()}" }
    }

    val trimmedLink = link.trim()
    val problem = when {
        name.isBlank() || name.trim().length > 30 -> "Give it a name of up to 30 characters, like Work."
        trimmedLink.isNotEmpty() && !trimmedLink.startsWith("https://", ignoreCase = true) &&
            !trimmedLink.startsWith("webcal://", ignoreCase = true) -> "Paste the whole link: it starts with https:// or webcal://."
        else -> null
    }

    Text("Your calendars", style = MaterialTheme.typography.titleLarge)
    Text(
        "The coach suggests a walk after a meal only when your calendar has a gap, and moves \"have you eaten?\" out " +
            "of meetings. It reads only when you're busy: no titles, people or places.",
        style = MaterialTheme.typography.bodyMedium,
    )
    Text(
        "Google Calendar (on the web): Settings → your calendar → \"Secret address in iCal format\". " +
            "Outlook (on the web): Settings → Calendar → Shared calendars → Publish a calendar, \"Can view when I'm " +
            "busy\", then copy the ICS link. The link stays on your NAS and isn't shown again.",
        style = MaterialTheme.typography.bodySmall,
    )
    val now = Instant.now()
    calendars.forEach { c ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                Labels.calendar(c, now),
                Modifier.weight(1f),
                style = MaterialTheme.typography.bodyMedium,
                color = if (c.stale) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
            )
            TextButton(enabled = !busy, onClick = {
                busy = true
                scope.launch {
                    attempt(onUnpaired) { api.removeCalendar(c.name) }
                        .onSuccess { calendars = it; error = null }
                        .onFailure { if (it !is NotPairedException) error = "Couldn't remove it: ${it.reason()}" }
                    busy = false
                }
            }) { Text("Remove") }
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(name, { name = it }, Modifier.weight(1f), label = { Text("Name") }, singleLine = true)
        OutlinedTextField(
            link, { link = it }, Modifier.weight(2f), label = { Text("iCal link") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        )
    }
    problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    Button(
        enabled = !busy && problem == null && trimmedLink.isNotEmpty(),
        onClick = {
            busy = true
            error = null
            scope.launch {
                attempt(onUnpaired) { api.addCalendar(name.trim(), trimmedLink) }
                    .onSuccess { added ->
                        calendars = calendars.filterNot { it.name.equals(added.name, ignoreCase = true) } + added
                        link = ""
                        name = if (calendars.any { it.name.equals("Personal", ignoreCase = true) }) "" else "Personal"
                    }
                    .onFailure {
                        if (it is ServerError && it.status == 400) error = it.reason()
                        else if (it !is NotPairedException) error = "Couldn't add it: ${it.reason()}. Is Tailscale on?"
                    }
                busy = false
            }
        },
    ) { Text(if (busy) "Reading the calendar…" else "Add calendar") }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    Row(Modifier.fillMaxWidth()) {
        if (onboarding) {
            Button(enabled = !busy && calendars.isNotEmpty(), onClick = onDone) { Text("Done") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(enabled = !busy, onClick = {
                busy = true
                scope.launch {
                    attempt(onUnpaired) { api.noCalendars() }
                        .onSuccess { onDone() }
                        .onFailure { if (it !is NotPairedException) error = "Couldn't save: ${it.reason()}. Is Tailscale on?" }
                    busy = false
                }
            }) { Text("I don't use a calendar") }
        } else {
            OutlinedButton(onClick = onDone) { Text("Back") }
        }
    }
}
