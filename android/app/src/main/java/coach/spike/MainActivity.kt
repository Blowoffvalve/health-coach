package coach.spike

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import java.io.File
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.launch

private const val LINGO_HELP =
    "No Lingo glucose? Turn on sync: Lingo app → Settings → Health Connect (or Settings → Security & privacy → " +
        "Privacy → Health Connect → App permissions → Lingo) → allow writing Blood glucose."

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme { Surface { SpikeScreen() } } }
    }

    @Composable
    private fun SpikeScreen() {
        val status = remember { HealthConnectClient.getSdkStatus(this) }
        if (status != HealthConnectClient.SDK_AVAILABLE) {
            Text("Health Connect isn't available (status $status).", Modifier.safeDrawingPadding().padding(16.dp))
            return
        }
        val reader = remember { HealthReader(HealthConnectClient.getOrCreate(this)) }
        val scope = rememberCoroutineScope()
        var missing by remember { mutableStateOf<Set<String>?>(null) }
        var report by remember { mutableStateOf("") }
        var calendars by remember { mutableStateOf(calendarText()) }

        suspend fun refresh() {
            missing = reader.missingPermissions()
            val result = reader.read()
            val now = Instant.now()
            report = render(freshnessReport(result.samples, now), now) +
                result.failures.entries.joinToString("") { (type, why) -> "\nread failed: ${type.label}: ${why.take(120)}" }
            calendars = calendarText()
            record(report + "\ncalendars:\n" + calendars)
        }

        val healthLauncher = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) {
            scope.launch { refresh() }
        }
        val calendarLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            calendars = calendarText()
        }
        LaunchedEffect(Unit) { refresh() }

        Column(
            Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Health Connect freshness", style = MaterialTheme.typography.titleLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { scope.launch { refresh() } }) { Text("Refresh") }
                if (!missing.isNullOrEmpty()) Button(onClick = { healthLauncher.launch(reader.permissions) }) { Text("Grant health access") }
            }
            if (!missing.isNullOrEmpty()) Text("Missing ${missing!!.size} Health Connect permissions.")
            Text(report, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
            Text(LINGO_HELP, style = MaterialTheme.typography.bodySmall)
            Text("Calendars visible to this app", style = MaterialTheme.typography.titleMedium)
            if (!hasCalendarPermission()) Button(onClick = { calendarLauncher.launch(Manifest.permission.READ_CALENDAR) }) { Text("Grant calendar access") }
            Text(calendars, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
        }
    }

    private fun hasCalendarPermission() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.READ_CALENDAR) == PackageManager.PERMISSION_GRANTED

    private fun calendarText(): String {
        if (!hasCalendarPermission()) return "(no calendar permission)"
        val cals = readCalendars(this)
        return if (cals.isEmpty()) "(none)" else cals.joinToString("\n") {
            "${it.account} [${it.accountType}] ${it.name}${if (it.visible) "" else " (hidden)"}"
        }
    }

    /**
     * Appends each report to a file private to this app so lags can be compared across days
     * (read with `adb shell run-as coach.spike cat files/freshness.log`). Not written to logcat: it holds health data.
     */
    private fun record(report: String) {
        File(filesDir, "freshness.log").appendText(report + "\n\n")
    }
}

private val TIME = DateTimeFormatter.ofPattern("EEE HH:mm").withZone(ZoneId.systemDefault())

private fun render(rows: List<Row>, now: Instant): String = buildString {
    appendLine("checked ${TIME.format(now)} (${ZoneId.systemDefault()})")
    appendLine("age = now - newest sample; last = newest sample's delay to Health Connect; median = over 48 h")
    val fmt = "%-22s %-8s %-9s %-6s %-6s %s"
    appendLine(fmt.format("type", "source", "newest", "age", "last", "median"))
    val unknown = rows.map { it.source }.filter { '.' in it }.distinct()
    rows.forEach { r ->
        val source = if ('.' in r.source) "src${unknown.indexOf(r.source) + 1}" else r.source
        appendLine(fmt.format(r.type.label, source, r.newest?.let(TIME::format) ?: "-",
            r.age.short(), r.newestDelay.short(), r.arrivalDelay.short()))
    }
    unknown.forEachIndexed { i, pkg -> appendLine("src${i + 1} = $pkg") }
}.trimEnd()

private fun Duration?.short(): String = when {
    this == null -> "-"
    toMinutes() < 60 -> "${toMinutes()}m"
    toHours() < 48 -> "${toHours()}h${"%02d".format(toMinutesPart())}"
    else -> "${toDays()}d"
}
