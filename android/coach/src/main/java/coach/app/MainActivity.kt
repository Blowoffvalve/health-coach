package coach.app

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings as AndroidSettings
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SyncWorker.schedule(this)
        setContent { MaterialTheme { Surface { App() } } }
    }

    @Composable
    private fun App() {
        val status = remember { HealthConnectClient.getSdkStatus(this) }
        if (status != HealthConnectClient.SDK_AVAILABLE) {
            Text("Health Connect isn't available (status $status).", Modifier.safeDrawingPadding().padding(16.dp))
            return
        }
        val settings = remember { Settings(this) }
        var paired by remember { mutableStateOf(settings.paired) }
        var showStatus by remember { mutableStateOf(false) }
        BackHandler(enabled = showStatus) { showStatus = false }
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            val unpaired = { paired = false; showStatus = false }
            when {
                !paired -> Pairing(settings, onPaired = { paired = true })
                showStatus -> SyncStatusScreen(settings, onUnpaired = unpaired, onBack = { showStatus = false })
                else -> Home(settings, onUnpaired = unpaired, onShowStatus = { showStatus = true })
            }
        }
    }

    /** Exempt from battery optimisation: Android then runs the sync job on schedule instead of deferring it. */
    private fun isBatteryExempt(): Boolean =
        getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

    private fun requestBatteryExemption() {
        // Sideloaded personal app, so the direct request is fine (Play restricts it to some app types).
        startActivity(Intent(AndroidSettings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
    }

    @Composable
    private fun Pairing(settings: Settings, onPaired: () -> Unit) {
        val scope = rememberCoroutineScope()
        var server by remember { mutableStateOf(settings.serverUrl ?: BuildConfig.DEFAULT_SERVER) }
        var code by remember { mutableStateOf("") }
        var error by remember { mutableStateOf<String?>(null) }
        var busy by remember { mutableStateOf(false) }

        Text("Connect to your NAS", style = MaterialTheme.typography.titleLarge)
        Text(
            "Turn on Tailscale on this phone. On the NAS run `docker compose exec coach python -m coach pair-code` " +
                "and type the code here. It works once, for 10 minutes.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(server, { server = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Server") }, singleLine = true)
        OutlinedTextField(
            code, { code = it.filter(Char::isDigit) }, Modifier.fillMaxWidth(), label = { Text("Pairing code") },
            singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
        )
        Button(enabled = !busy && code.isNotEmpty(), onClick = {
            busy = true
            scope.launch {
                try {
                    settings.pair(server, CoachApi(server).pair(code))
                    onPaired()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    error = "Couldn't pair: ${e.message ?: e.javaClass.simpleName}"
                } finally {
                    busy = false
                }
            }
        }) { Text("Pair") }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }

    @Composable
    private fun Home(settings: Settings, onUnpaired: () -> Unit, onShowStatus: () -> Unit) {
        val client = remember { HealthConnectClient.getOrCreate(this) }
        val scope = rememberCoroutineScope()
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        var missing by remember { mutableStateOf<Set<String>>(emptySet()) }
        var today by remember { mutableStateOf<Today?>(null) }
        var updated by remember { mutableStateOf<LocalTime?>(null) }
        var problem by remember { mutableStateOf<String?>(null) }
        var batteryExempt by remember { mutableStateOf(isBatteryExempt()) }
        var canNotify by remember { mutableStateOf(LingoAlert.canPost(this)) }

        /** Sync on open, then read today's total back from the server. */
        suspend fun refresh() {
            batteryExempt = isBatteryExempt()
            canNotify = LingoAlert.canPost(this)
            val granted = client.permissionController.getGrantedPermissions()
            missing = Sync.permissions - granted
            problem = try {
                // Runs as background work, so leaving the app or locking the screen doesn't cut a long first sync short.
                SyncWorker.syncNow(this)
                today = CoachApi(settings.serverUrl!!, settings.appToken!!).today()
                updated = LocalTime.now()
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                settings.unpair()
                onUnpaired()
                return
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            }
        }

        val permissionLauncher = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) {
            scope.launch { refresh() }
        }
        val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            canNotify = it
        }
        LaunchedEffect(Unit) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { refresh() } }

        Text("Today", style = MaterialTheme.typography.titleLarge)
        Text(today?.let { "%,d steps".format(it.steps) } ?: "…", style = MaterialTheme.typography.displayMedium)
        updated?.let {
            Text("From the NAS at ${it.format(DateTimeFormatter.ofPattern("HH:mm"))}. Fitbit steps reach the phone 5–20 min late.",
                style = MaterialTheme.typography.bodySmall)
        }
        today?.let { day ->
            Text("Glucose", style = MaterialTheme.typography.titleLarge)
            val glucose = day.glucose
            if (glucose == null) {
                Text("No glucose yet. Turn on Lingo → App settings → Sync with Health Connect.")
            } else {
                Text("${Labels.glucose(glucose.mgDl)} mg/dL", style = MaterialTheme.typography.displaySmall)
                Text(
                    "${Labels.glucoseAge(glucose.time, Instant.now())} (${localTime(glucose.time)}). " +
                        "Lingo sends readings about 3 h late, and stops at 200.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
        if (missing.isNotEmpty()) {
            Text("Allow access to all health data (including in the background) so it syncs while the app is closed.")
            Button(onClick = { permissionLauncher.launch(Sync.permissions) }) { Text("Allow health access") }
        }
        if (!batteryExempt) {
            Text(
                "Let Coach run in the background. Without this, Android holds back the 15-minute sync for hours " +
                    "at a time (Fitbit is already allowed). Tap below, then Allow.",
            )
            Button(onClick = { requestBatteryExemption() }) { Text("Allow background sync") }
        }
        if (!canNotify) {
            Text("Allow notifications so the coach can tell you when Lingo stops sending glucose.")
            Button(onClick = { notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS) }) { Text("Allow notifications") }
        }
        problem?.let { Text("Couldn't refresh: $it. Is Tailscale on?", color = MaterialTheme.colorScheme.error) }
        Row {
            Button(onClick = { scope.launch { refresh() } }) { Text("Sync now") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onShowStatus) { Text("Sync status") }
        }
    }

    /** Last sync, and the newest sample the NAS holds per type and source, so a stalled feed stands out. */
    @Composable
    private fun SyncStatusScreen(settings: Settings, onUnpaired: () -> Unit, onBack: () -> Unit) {
        val scope = rememberCoroutineScope()
        var status by remember { mutableStateOf<SyncStatus?>(null) }
        var problem by remember { mutableStateOf<String?>(null) }

        suspend fun load() {
            problem = try {
                status = CoachApi(settings.serverUrl!!, settings.appToken!!).status()
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: NotPairedException) {
                settings.unpair()
                onUnpaired()
                return
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            }
        }
        LaunchedEffect(Unit) { load() }

        val now = Instant.now()
        Text("Sync status", style = MaterialTheme.typography.titleLarge)
        Text("Last sync from this phone: " + (settings.lastSync?.let { "${localTime(it)} (${Labels.ago(it, now)})" } ?: "not yet"))
        if (status == null && problem == null) Text("…")
        status?.let { s ->
            Text("NAS last heard from the phone: " + (s.lastUpload?.let { "${localTime(it)} (${Labels.ago(it, now)})" } ?: "never"))
            for (type in SampleType.entries) {
                Text(type.label, style = MaterialTheme.typography.titleMedium)
                val rows = s.sources.filter { it.type == type.wire }
                if (rows.isEmpty()) Text("Nothing yet", style = MaterialTheme.typography.bodyMedium)
                rows.forEach {
                    Text(
                        "${Labels.source(it.source)}: newest ${localTime(it.newest)} (${Labels.ago(it.newest, now)}), ${it.count} records",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
            Text(
                "Expected delays: Fitbit steps, heart rate and calories within minutes; sleep, HRV and resting heart " +
                    "rate ~15 min after you wake; Lingo glucose ~3 h.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        problem?.let { Text("Couldn't load: $it. Is Tailscale on?", color = MaterialTheme.colorScheme.error) }
        Row {
            Button(onClick = { scope.launch { load() } }) { Text("Refresh") }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = onBack) { Text("Back") }
        }
    }

    private fun localTime(t: Instant): String =
        t.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))
}
