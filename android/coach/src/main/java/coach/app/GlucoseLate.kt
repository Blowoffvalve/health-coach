package coach.app

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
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
    val leaving = remember { Leaving() }
    val isChanged = picked != chosen
    if (asksToSave(leaving, isChanged, canSave = true, isBusy = false, onSave = { onSave(picked) }, onDone)) return
    BackLink("Back") { leaving.back(isChanged, onDone) }
    PageTitle("When should we tell you that glucose is late?")
    Text("Readings normally arrive about 3 hours after they're taken.")
    Column(Modifier.selectableGroup()) {
        GlucoseLate.entries.forEach { choice ->
            Option(picked == choice, { picked = choice }, Modifier.fillMaxWidth()) {
                Column {
                    Text(choice.label, fontWeight = FontWeight.SemiBold)
                    choice.detail?.let { Small(it) }
                }
            }
        }
    }
    Text("We'll tell you once a day at most, and never at night.")
    Button(onClick = { onSave(picked) }, Modifier.fillMaxWidth()) { Text("Save") }
}
