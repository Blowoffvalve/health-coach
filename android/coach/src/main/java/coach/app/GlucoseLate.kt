package coach.app

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.Duration

/** How much later than it should have come glucose must be before the owner is told ([GlucoseWatchdog]). [by]: null for never. */
enum class GlucoseLate(val by: Duration?, val label: String, val detail: String? = null) {
    HOURS_3(Duration.ofHours(3), "3 hours later than usual"),
    HOURS_6(Duration.ofHours(6), "6 hours later than usual"),
    HOURS_12(Duration.ofHours(12), "12 hours later than usual"),
    NEVER(null, "Don't tell me", "The chart still shows the gap");

    companion object {
        fun of(name: String?) = entries.firstOrNull { it.name == name } ?: HOURS_3
    }
}

/** The approved wireframe `of-glu`. */
@Composable
fun GlucoseLateScreen(chosen: GlucoseLate, onSave: (GlucoseLate) -> Unit, onDone: () -> Unit) {
    var picked by rememberSaveable { mutableStateOf(chosen) }
    TextButton(onClick = onDone) { Text("‹ Back") }
    Text("When should we tell you that glucose is late?", style = MaterialTheme.typography.headlineSmall)
    Text("Readings normally arrive about 3 hours after they're taken.")
    Column(Modifier.selectableGroup()) {
        GlucoseLate.entries.forEach { choice ->
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).selectable(selected = picked == choice, role = Role.RadioButton, onClick = { picked = choice }),
                verticalAlignment = Alignment.CenterVertically) {
                RadioButton(selected = picked == choice, onClick = null)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(choice.label, fontWeight = FontWeight.SemiBold)
                    choice.detail?.let { Text(it) }
                }
            }
        }
    }
    Text("We'll tell you once a day at most, and never at night.")
    Button(onClick = { onSave(picked) }, Modifier.fillMaxWidth()) { Text("Save") }
}
