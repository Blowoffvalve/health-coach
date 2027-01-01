package coach.app

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.launch

private val HHMM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")

private fun clock(t: OffsetDateTime) = t.atZoneSameInstant(ZoneId.systemDefault()).format(HHMM)

/**
 * "Did you eat around 12:00?": the rises in glucose with no meal logged near them. Glucose arrives ~3 h late, so the
 * plate is long gone: the quickest answer is one of the recent meals, tapped to log it again at the rise's start (no
 * estimate needed). Or a photo (of a leftover, a packet) or a few words, through [onLogAt] with the time preset; or
 * "I didn't eat", after which the coach asks about that rise no more. Without [ai] there is no photo to take: its calories
 * are typed.
 */
@Composable
fun MissedMealScreen(
    api: CoachApi,
    ai: Boolean,
    onUnpaired: () -> Unit,
    onLogAt: (at: OffsetDateTime, camera: Boolean) -> Unit,
    onDone: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val answersChanged by SavedAnswers.changed.collectAsState()
    val mealsChanged by MealUploads.changed.collectAsState()
    val answers = remember { SavedAnswers.on(context) }
    // Null until the server has said once.
    val rises = remember(answersChanged, mealsChanged) {
        answers.read(Answer.RISES) { it.list("rises", Rise::parse) }?.let { all ->
            val logged = answers.read(Answer.MEALS, SavedMeals::parse)?.meals.orEmpty().map { it.time } + MealUploads.queue(context).pending().map { it.time }
            Rise.open(all, logged.map { it.toInstant() }, Instant.now())
        }
    }
    val meals = eatenBefore(onUnpaired)
    var thumbs by remember { mutableStateOf<Map<String, ImageBitmap>>(emptyMap()) }
    var chosen by rememberSaveable { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    // What the last answer did, shown above the rises left.
    var done by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        attempt(onUnpaired) { SavedAnswers.refresh(context, listOf(Answer.RISES)) }
            .onFailure { if (it !is NotPairedException && answers.read(Answer.RISES) { it } == null) error = "Couldn't load: ${it.reason()}." }
    }
    LaunchedEffect(meals) {
        thumbs = meals.mapNotNull { meal -> MealThumbs.load(context, meal.id)?.let { meal.id to it.asImageBitmap() } }.toMap()
    }

    /** Logs [meal] again at the rise's start. The rise is answered with that. */
    fun sameAgain(rise: Rise, meal: Meal) {
        try {
            MealUploads.again(context, meal, rise.start)
            done = "Logged ${Labels.meal(meal)} at ${clock(rise.start)}, %,d kcal.".format(meal.totalKcal)
            chosen = 0
            error = null
        } catch (e: Exception) {
            error = "Couldn't save that on this phone: ${e.reason()}."
        }
    }

    fun decline(rise: Rise) {
        busy = true
        scope.launch {
            attempt(onUnpaired) { api.declineRise(rise.start) }
                .onSuccess {
                    done = "Noted: nothing eaten around ${clock(rise.start)}."
                    chosen = 0
                    error = null
                    answers.change(Answer.RISES) { all -> all.each("rises") { it.takeIf { Rise.parse(it).start != rise.start } } }
                }
                .onFailure { if (it !is NotPairedException) error = "Couldn't send that: ${it.reason()}." }
            busy = false
        }
    }

    done?.let { Text(it, style = MaterialTheme.typography.bodyLarge) }
    val list = rises
    if (list == null) {
        Text(if (error == null) "…" else "")
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        OutlinedButton(onClick = onDone) { Text("Back") }
        return
    }
    if (list.isEmpty()) {
        Text("Nothing to answer", style = MaterialTheme.typography.titleLarge)
        Text("Every rise in your glucose lately has a meal logged near it, or your answer.")
        Button(onClick = onDone) { Text("Done") }
        return
    }
    val rise = list[chosen.coerceIn(0, list.size - 1)]
    Text("Did you eat around ${clock(rise.start)}?", style = MaterialTheme.typography.titleLarge)
    Text(
        "Your glucose went from %d to %s mg/dL then, with no meal logged near it.".format(
            rise.baselineMgDl.toInt(), Labels.glucose(rise.peakMgDl)),
        style = MaterialTheme.typography.bodyMedium,
    )
    if (list.size > 1) {
        Text("Other rises waiting:", style = MaterialTheme.typography.bodySmall)
        list.forEachIndexed { i, r ->
            Row(Modifier.selectable(selected = i == chosen, onClick = { chosen = i }), verticalAlignment = Alignment.CenterVertically) {
                RadioButton(selected = i == chosen, onClick = { chosen = i })
                Text("Around ${clock(r.start)}")
            }
        }
    }
    if (meals.isNotEmpty()) {
        Text("The same as one of these?", style = MaterialTheme.typography.titleMedium)
        meals.chunked(3).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                row.forEach { meal ->
                    MealTile(meal, thumbs[meal.id], enabled = !busy, Modifier.weight(1f)) { sameAgain(rise, meal) }
                }
                repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
    Text("Something else?", style = MaterialTheme.typography.titleMedium)
    Row {
        if (ai) {
            Button(enabled = !busy, onClick = { onLogAt(rise.start, true) }) { Text("Take a photo") }
            Spacer(Modifier.width(12.dp))
        }
        OutlinedButton(enabled = !busy, onClick = { onLogAt(rise.start, false) }) { Text(if (ai) "Describe it" else "Type it in") }
    }
    TextButton(enabled = !busy, onClick = { decline(rise) }) { Text("No, I didn't eat then") }
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    OutlinedButton(onClick = onDone) { Text("Later") }
}

/** A recent meal as a tile: its plate (or its name, logged in words), and its calories. */
@Composable
private fun MealTile(meal: Meal, thumb: ImageBitmap?, enabled: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val name = Labels.meal(meal)
    Column(modifier.clickable(enabled = enabled, onClick = onClick)) {
        if (thumb != null) {
            Image(thumb, name, Modifier.fillMaxWidth().aspectRatio(1f), contentScale = ContentScale.Crop)
        } else {
            Box(Modifier.fillMaxWidth().aspectRatio(1f).background(MaterialTheme.colorScheme.surfaceVariant).padding(6.dp)) {
                Text(name, style = MaterialTheme.typography.bodySmall, maxLines = 5, overflow = TextOverflow.Ellipsis)
            }
        }
        Text(name, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text("%,d kcal".format(meal.totalKcal), style = MaterialTheme.typography.bodySmall)
    }
}
