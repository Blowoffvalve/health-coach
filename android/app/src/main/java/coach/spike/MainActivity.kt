package coach.spike

import android.Manifest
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
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import kotlinx.coroutines.launch

private const val LINGO_HELP =
    "No Lingo glucose? Turn on sync: Lingo app → Settings → Health Connect (or Settings → Security & privacy → " +
        "Privacy → Health Connect → App permissions → Lingo) → allow writing Blood glucose."

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SnapshotWorker.schedule(this)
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
        var calendarAllowed by remember { mutableStateOf(Snapshot.hasCalendarPermission(this)) }

        suspend fun refresh() {
            missing = reader.missingPermissions()
            calendarAllowed = Snapshot.hasCalendarPermission(this)
            report = Snapshot.take(this, "app")
        }

        val healthLauncher = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) {
            scope.launch { refresh() }
        }
        val calendarLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            scope.launch { refresh() }
        }
        val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
        LaunchedEffect(Unit) {
            if (!DoneNotice.canPost(this@MainActivity)) notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            refresh()
        }

        Column(
            Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Health Connect freshness", style = MaterialTheme.typography.titleLarge)
            Text("Checks every ~15 min in the background. Nothing to do but leave the app installed.",
                style = MaterialTheme.typography.bodySmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { scope.launch { refresh() } }) { Text("Refresh") }
                if (!missing.isNullOrEmpty()) Button(onClick = { healthLauncher.launch(reader.permissions) }) { Text("Grant health access") }
                if (!calendarAllowed) Button(onClick = { calendarLauncher.launch(Manifest.permission.READ_CALENDAR) }) { Text("Grant calendar") }
            }
            if (!missing.isNullOrEmpty()) Text("Missing ${missing!!.size} Health Connect permissions.")
            Text(report, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
            Text(LINGO_HELP, style = MaterialTheme.typography.bodySmall)
        }
    }
}
