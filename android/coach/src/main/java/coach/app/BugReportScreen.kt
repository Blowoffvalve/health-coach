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
    "version" to BuildConfig.VERSION_NAME,
    "android" to Build.VERSION.RELEASE,
    "device" to "${Build.MANUFACTURER} ${Build.MODEL}".take(80),
)

/**
 * Report a bug. The admin's becomes an issue on the project's GitHub, which is public, so the screen says so first;
 * anyone else's goes to the admin only. Until the server has said which it is, the screen warns that it is public. Below,
 * the latest reports and, for the admin, whether each is filed yet (the server keeps trying if GitHub refused).
 */
@Composable
fun BugReportScreen(api: CoachApi, onUnpaired: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    val links = LocalUriHandler.current
    var text by rememberSaveable { mutableStateOf("") }
    // The report's id: sending again after a lost answer files it once.
    var id by rememberSaveable { mutableStateOf(UUID.randomUUID().toString()) }
    var sent by remember { mutableStateOf<BugReport?>(null) }
    var reports by remember { mutableStateOf(BugReports(emptyList(), public = true)) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        attempt(onUnpaired) { api.bugReports() }.onSuccess { reports = it }
    }
    LaunchedEffect(Unit) { load() }

    Text("Report a bug", style = MaterialTheme.typography.titleLarge)
    val done = sent
    if (done != null) {
        if (!reports.public) {
            Text("Sent. Thank you.", style = MaterialTheme.typography.headlineSmall)
        } else if (done.issueNumber != null) {
            Text("Filed as issue #${done.issueNumber}. Thanks.", style = MaterialTheme.typography.headlineSmall)
        } else {
            Text("Saved on the server. It goes to GitHub as soon as it can.", style = MaterialTheme.typography.headlineSmall)
            done.error?.let { Text("GitHub didn't take it yet: $it", style = MaterialTheme.typography.bodySmall) }
        }
        Row {
            Button(onClick = onDone) { Text("Done") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = { sent = null; text = ""; id = UUID.randomUUID().toString() }) { Text("Report another") }
        }
    } else {
        if (reports.public) Text(
            "This becomes a public issue on GitHub that anyone can read. Say what the app did and what you expected, " +
                "but leave out your numbers: no readings, weights, meals or names.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(
            text, { if (it.length <= BUG_TEXT_MAX) text = it },
            label = { Text(if (reports.public) "What went wrong?" else "Tell us in your own words") },
            supportingText = if (reports.public) ({ Text("The first line becomes the title.") }) else null,
            modifier = Modifier.fillMaxWidth().heightIn(min = 160.dp),
        )
        Row {
            Button(enabled = text.isNotBlank() && !busy, onClick = {
                busy = true
                error = null
                scope.launch {
                    attempt(onUnpaired) { api.reportBug(id, text.trim(), appDetails()) }
                        .onSuccess { sent = it; load() }
                        .onFailure { if (it !is NotPairedException) error = "Couldn't send: ${it.reason()}." }
                    busy = false
                }
            }) { Text(if (busy) "Sending…" else "Send") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onDone) { Text("Back") }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }

    if (reports.latest.isNotEmpty()) {
        Text("Sent before", style = MaterialTheme.typography.titleMedium)
        val day = DateTimeFormatter.ofPattern("EEE d MMM")
        reports.latest.forEach { r ->
            val wasOn = r.created.atZoneSameInstant(ZoneId.systemDefault()).format(day)
            val url = r.issueUrl
            if (r.issueNumber != null && url != null) {
                TextButton(onClick = { links.openUri(url) }) { Text("#${r.issueNumber} ${r.title} · $wasOn") }
            } else {
                Text("${r.title} · $wasOn" + if (reports.public) " · waiting to be filed" else "", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
