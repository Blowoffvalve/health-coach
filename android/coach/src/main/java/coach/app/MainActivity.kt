package coach.app

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings as AndroidSettings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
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
import java.time.LocalTime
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
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (paired) Home(settings, onUnpaired = { paired = false }) else Pairing(settings, onPaired = { paired = true })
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
    private fun Home(settings: Settings, onUnpaired: () -> Unit) {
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
                // Reading steps with the app open needs only the steps permission; background reads need both.
                if (Sync.stepsPermission in granted) Sync.run(this)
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
        if (missing.isNotEmpty()) {
            Text("Allow steps and glucose access (including in the background) so data syncs while the app is closed.")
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
        Button(onClick = { scope.launch { refresh() } }) { Text("Sync now") }
    }
}
