package coach.app

import android.os.Build
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlinx.coroutines.launch

/** What a report can hold: the server's limit. */
private const val BUG_TEXT_MAX = 4000

/** The app and phone details sent with each report, so the issue says which build it was. */
private fun appDetails() = mapOf(
    "version" to "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})",
    "android" to Build.VERSION.RELEASE,
    "device" to "${Build.MANUFACTURER} ${Build.MODEL}".take(80),
)

/**
 * Something isn't working. The admin's report becomes public, so the screen warns them; anyone else's goes to the admin
 * only, and they never see the warning. Nothing can be sent until the server has said which it is. Below, the latest
 * reports; the admin's open the public copy.
 */
@Composable
fun BugReportScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    val links = LocalUriHandler.current
    var text by rememberSaveable { mutableStateOf("") }
    // The report's id: sending again after a lost answer files it once.
    var id by rememberSaveable { mutableStateOf(UUID.randomUUID().toString()) }
    var sent by remember { mutableStateOf(false) }
    var reports by remember { mutableStateOf<BugReports?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        attempt(onUnpaired) { api.bugReports() }
            .onSuccess { reports = it }
            .onFailure { if (reports == null && it !is NotPairedException) loadError = "Couldn't connect. Check your internet connection, then try again." }
    }
    LaunchedEffect(Unit) { load() }

    Text("What isn't working?", style = MaterialTheme.typography.titleLarge)
    if (sent) {
        Text("Sent. Thank you.", style = MaterialTheme.typography.headlineSmall)
        Row {
            Button(onClick = onDone) { Text("Done") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = { sent = false; text = ""; id = UUID.randomUUID().toString() }) { Text("Tell us something else") }
        }
    } else {
        if (reports?.public == true) Text(
            "Anyone can read what you send here, so leave out names and health details.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(
            text, { if (it.length <= BUG_TEXT_MAX) text = it },
            label = { Text("Tell us in your own words") },
            modifier = Modifier.fillMaxWidth().heightIn(min = 160.dp),
        )
        Row {
            Button(enabled = text.isNotBlank() && !busy && reports != null, onClick = {
                busy = true
                error = null
                scope.launch {
                    attempt(onUnpaired) { api.reportBug(id, text.trim(), appDetails()) }
                        .onSuccess { sent = true; load() }
                        .onFailure { if (it !is NotPairedException) error = "Couldn't send it. Your words are still here: try again in a moment." }
                    busy = false
                }
            }) { Text(if (busy) "Sending…" else "Send") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onDone) { Text("Back") }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        loadError?.let {
            Text(it, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { loadError = null; scope.launch { load() } }) { Text("Try again") }
        }
    }

    val before = reports?.latest.orEmpty()
    if (before.isNotEmpty()) {
        Text("Sent before", style = MaterialTheme.typography.titleMedium)
        val day = DateTimeFormatter.ofPattern("EEE d MMM")
        before.forEach { r ->
            val wasOn = r.created.atZoneSameInstant(ZoneId.systemDefault()).format(day)
            val url = r.issueUrl
            if (url != null) {
                TextButton(onClick = { links.openUri(url) }) { Text("${r.title} · $wasOn") }
            } else {
                Text("${r.title} · $wasOn", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
