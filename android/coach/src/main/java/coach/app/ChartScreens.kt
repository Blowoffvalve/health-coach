package coach.app

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.Locale
import org.json.JSONObject

/** The charts on Full Home, each only if there is something to show. [glucose]: the newest reading, whenever it was taken. */
@Composable
fun HomeCharts(readings: HomeReadings, glucose: Glucose?, weights: List<Weight>, usual: Usual?, zone: ZoneId = ZoneId.systemDefault(), onOpen: (ChartKind) -> Unit) {
    val now = readings.at
    val today = now.atZone(zone).toLocalDate()
    if (readings.glucose != null && glucose != null) {
        // The number is the end of the line, though another sensor may have sent one since.
        val newest = readings.glucose.filter { it.time >= now.minus(ChartReader.HOME_GLUCOSE) }.maxByOrNull { it.time } ?: glucose
        val chart = Charts.glucose(readings.glucose, now.minus(ChartReader.HOME_GLUCOSE), now, now = true, zone)
        ChartTile("Glucose", Labels.glucose(newest.mgDl), "mg/dL ${Charts.since(newest.time, now, zone)}", { onOpen(ChartKind.GLUCOSE) }, big = true) {
            LineChartView(chart, Charts.glucoseWords(chart, today, zone), 140.dp, isSmall = true)
            Small("Shaded: 70 to 140")
        }
    }
    readings.steps?.let { day ->
        val like = usual?.steps?.get(day.date)
        ChartTile("Steps", day.total?.let { "%,d".format(Locale.ENGLISH, it) } ?: "No reading", Charts.usualSaid(like, day.date), { onOpen(ChartKind.STEPS) }) {
            LineChartView(Charts.steps(day, like, zone), Charts.stepsWords(day, like, today, zone), 120.dp, isSmall = true)
        }
    }
    readings.heart?.let { heart ->
        val chart = Charts.heart(heart, now.minus(ChartReader.DAY), now, readings.resting, zone)
        val newest = chart.inside.lastOrNull()
        // The number alone would read as now.
        val old = newest?.takeIf { Duration.between(it.at, now) > Charts.GAP }?.let { Charts.since(it.at, now, zone).replaceFirstChar(Char::uppercase) }
        ChartTile("Heart rate", newest?.let { Charts.beats(it.value) } ?: "No reading", old, { onOpen(ChartKind.HEART) }) {
            LineChartView(chart, Charts.heartWords(chart, today, zone), 120.dp, isSmall = true)
        }
    }
    readings.nights?.let { nights ->
        ChartTile("Sleep", nights.last().second?.let { DayActivity.length(it.minutes) } ?: "No reading", null, { onOpen(ChartKind.SLEEP) }) {
            BarChartView(Charts.sleep(nights), Charts.sleepWords(nights, today), 120.dp, isSmall = true)
        }
    }
    Charts.weight(weights, now, zone)?.let { chart ->
        val newest = chart.readings.last()
        val date = newest.at.atZone(zone).toLocalDate()
        ChartTile("Weight", WeightInput.pounds(newest.value), Charts.day(date, today).replaceFirstChar(Char::uppercase), { onOpen(ChartKind.WEIGHT) }) {
            LineChartView(chart.copy(ticks = emptyList(), dots = false), Charts.weightWords(chart, now, zone), 90.dp, isSmall = true)
        }
    }
}

/** One chart, large. */
@Composable
fun ChartScreen(kind: ChartKind, api: CoachApi, withMeals: Boolean, onUnpaired: () -> Unit, onLate: () -> Unit, onDone: () -> Unit) {
    val zone = remember { ZoneId.systemDefault() }
    val context = LocalContext.current
    val client = remember { HealthConnectClient.getOrCreate(context) }
    val reader: suspend () -> ChartReader = { ChartReader(client, client.permissionController.getGrantedPermissions()) }
    TextButton(onClick = onDone) { Text("‹ Home") }
    Text(when (kind) {
        ChartKind.GLUCOSE -> "Glucose"
        ChartKind.STEPS -> "Steps"
        ChartKind.HEART -> "Heart rate"
        ChartKind.SLEEP -> "Sleep"
        ChartKind.WEIGHT -> "Weight"
    }, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
    when (kind) {
        ChartKind.GLUCOSE -> {
            GlucoseChart(reader, api, withMeals, zone, onUnpaired)
            BigRow("Late glucose", "When we tell you", onLate)
        }
        ChartKind.STEPS -> StepsChart(reader, zone, onUnpaired)
        ChartKind.HEART -> HeartChart(reader, zone, onUnpaired)
        ChartKind.SLEEP -> SleepChart(reader)
        ChartKind.WEIGHT -> WeightChart(zone, onUnpaired)
    }
}

@Composable
private fun GlucoseChart(reader: suspend () -> ChartReader, api: CoachApi, withMeals: Boolean, zone: ZoneId, onUnpaired: () -> Unit) {
    var hours by rememberSaveable { mutableIntStateOf(12) }
    var back by rememberSaveable { mutableIntStateOf(0) }
    Choice(listOf(6 to "6 h", 12 to "12 h", 24 to "24 h"), hours) { hours = it; back = 0 }
    class Shown(val readings: List<Glucose>, val chart: LineChart)
    val shown by loaded(hours, back) {
        reader().let { r ->
            val to = r.now.minus(Duration.ofHours((hours * back).toLong()))
            val from = to.minus(Duration.ofHours(hours.toLong()))
            r.glucose(from, to)?.let { Shown(it, Charts.glucose(it, from, to, now = back == 0, zone)) }
        }
    }
    val window = shown?.value?.chart
    // From the server, so they come after the line, and are left out without a connection.
    val meals by loaded(window?.from, window?.to) {
        if (!withMeals || window == null) null else attempt(onUnpaired) {
            val times = api.mealTimes().let { it.current ?: it.own }.orEmpty()
            generateSequence(window.from.atZone(zone).toLocalDate()) { it.plusDays(1) }.takeWhile { it <= window.to.atZone(zone).toLocalDate() }.toList()
                .flatMap { api.meals(it, zone) }.sortedBy { it.time.toInstant() }
                .map { Mark(it.time.toInstant(), Charts.mealName(it.time.toLocalTime(), times)) }.filter { it.at > window.from && it.at < window.to }
        }.getOrNull()
    }
    val to = window?.to ?: Instant.now().minus(Duration.ofHours((hours * back).toLong()))
    Earlier(Charts.title(to.atZone(zone).toLocalDate(), Instant.now().atZone(zone).toLocalDate()), back, (back + 2) * hours <= Charts.WEEK * 24) { back = it }
    Show(shown) { found ->
        val chart = found.chart.copy(marks = meals?.value.orEmpty())
        val today = today(zone)
        MovableChart(chart, Charts.glucoseWords(chart, today, zone), { "${Labels.glucose(it.value)} mg/dL" to Charts.markerAt(it.at, chart, today, zone) }) {
            "No reading ${Charts.markerAt(it, chart, today, zone)}"
        }
        Small("mg/dL. Shaded: 70 to 140." + (if (chart.gaps.isEmpty()) "" else " Grey: no readings.") +
            if (found.readings.any { Labels.source(it.source) == "Lingo" }) " Lingo sends readings about 3 hours late." else "")
    }
}

@Composable
private fun StepsChart(reader: suspend () -> ChartReader, zone: ZoneId, onUnpaired: () -> Unit) {
    val context = LocalContext.current
    var isWeek by rememberSaveable { mutableStateOf(false) }
    var back by rememberSaveable { mutableIntStateOf(0) }
    Choice(listOf(false to "Day", true to "Week"), isWeek) { isWeek = it; back = 0 }
    val usual by loaded { kept(context, Answer.CHARTS, onUnpaired, Usual::parse) }
    if (isWeek) {
        val week by loaded { reader().stepsWeek() }
        Show(week) { days ->
            BarChartView(Charts.stepsWeek(days, usual?.value), Charts.stepsWeekWords(days, usual?.value, today(zone)), 200.dp)
            if (days.any { (date) -> usual?.value?.steps?.containsKey(date) == true }) Small("Line across: the usual for that day.")
            else if (usual?.value != null) Small(NO_USUAL)
            if (days.any { it.second == null }) Small("Grey: no readings.")
        }
        return
    }
    class Shown(val day: StepsDay, val today: LocalDate)
    val shown by loaded(back) { reader().let { r -> r.steps(r.today.minusDays(back.toLong()))?.let { Shown(it, r.today) } } }
    Earlier(dayTitle(back, zone), back, back < Charts.WEEK - 1) { back = it }
    Show(shown) { found ->
        val day = found.day
        val like = usual?.value?.steps?.get(day.date)
        val chart = Charts.steps(day, like, zone)
        MovableChart(chart, Charts.stepsWords(day, like, found.today, zone), { reading ->
            val then = Charts.between(chart.usual, reading.at)
            Labels.steps(Math.round(reading.value)) to "by ${Charts.clock(reading.at, zone)}" + (then?.let { "\nUsually ${Charts.roughly(it.value)}" } ?: "")
        }) { "No reading at ${Charts.clock(it, zone)}" }
        Charts.usualSaid(like, day.date)?.let { Small("$it.") } ?: usual?.value?.let { Small(NO_USUAL) }
        if (day.gaps.isNotEmpty()) Small("Grey: no readings.")
    }
}

@Composable
private fun HeartChart(reader: suspend () -> ChartReader, zone: ZoneId, onUnpaired: () -> Unit) {
    val context = LocalContext.current
    var isWeek by rememberSaveable { mutableStateOf(false) }
    var back by rememberSaveable { mutableIntStateOf(0) }
    Choice(listOf(false to "Day", true to "Week"), isWeek) { isWeek = it; back = 0 }
    if (isWeek) {
        val usual by loaded { kept(context, Answer.CHARTS, onUnpaired, Usual::parse) }
        val week by loaded { reader().restingWeek() }
        Text("Resting heart rate", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
        Show(week) { days ->
            val range = usual?.value?.resting
            LineChartView(Charts.resting(days, range, zone), Charts.restingWords(days, range, today(zone)), 200.dp)
            if (range != null) Small("Shaded: your usual range.") else if (usual?.value != null) Small(NO_USUAL)
            if (days.any { it.second == null }) Small("Grey: no readings.")
        }
        return
    }
    val shown by loaded(back) {
        reader().let { r ->
            val to = r.now.minus(ChartReader.DAY.multipliedBy(back.toLong()))
            val from = to.minus(ChartReader.DAY)
            r.heart(from, to)?.let { Charts.heart(it, from, to, r.resting(to.atZone(zone).toLocalDate()), zone) }
        }
    }
    Earlier(dayTitle(back, zone), back, back < Charts.WEEK - 1) { back = it }
    Show(shown) { chart ->
        val today = today(zone)
        MovableChart(chart, Charts.heartWords(chart, today, zone), { "${Charts.beats(it.value)} beats a minute" to Charts.markerAt(it.at, chart, today, zone) }) {
            "No reading ${Charts.markerAt(it, chart, today, zone)}"
        }
        chart.level?.let { Small("Dashed: your resting heart rate, ${Charts.beats(it)}.") }
        if (chart.gaps.isNotEmpty()) Small("Grey: no readings.")
    }
}

@Composable
private fun SleepChart(reader: suspend () -> ChartReader) {
    class Shown(val nights: List<Pair<LocalDate, Night?>>, val today: LocalDate)
    val shown by loaded { reader().let { r -> r.nights()?.let { Shown(it, r.today) } } }
    Show(shown) { found ->
        BarChartView(Charts.sleep(found.nights), Charts.sleepWords(found.nights, found.today), 220.dp)
        Small("Top of a bar: fell asleep. Bottom: woke up. Dashed lines: midnight and 6 am.")
        if (found.nights.any { it.second == null }) Small("Grey: no readings.")
    }
}

@Composable
private fun WeightChart(zone: ZoneId, onUnpaired: () -> Unit) {
    val context = LocalContext.current
    val now = remember { Instant.now() }
    val today = now.atZone(zone).toLocalDate()
    val shown by loaded { kept(context, Answer.WEIGHTS, onUnpaired) { it.list("weights", Weight::of) }?.let { Charts.weight(it, now, zone) } }
    Show(shown) { chart ->
        MovableChart(chart, Charts.weightWords(chart, now, zone), { WeightInput.pounds(it.value) to Charts.day(it.at.atZone(zone).toLocalDate(), today) }) {
            "No weight ${Charts.day(it.atZone(zone).toLocalDate(), today)}"
        }
        if (chart.gaps.isNotEmpty()) Small("Grey: no weights.")
    }
}

private const val NO_USUAL = "We need a few more days to show what’s usual."

private fun today(zone: ZoneId): LocalDate = Instant.now().atZone(zone).toLocalDate()

private fun dayTitle(back: Int, zone: ZoneId): String = today(zone).let { Charts.title(it.minusDays(back.toLong()), it) }

/** What the server says now, or what it last said without a connection (#179). */
private suspend fun <T> kept(context: Context, answer: Answer, onUnpaired: () -> Unit, parse: (JSONObject) -> T): T? {
    attempt(onUnpaired) { SavedAnswers.refresh(context, listOf(answer)) }
    return SavedAnswers.on(context).read(answer, parse)
}

/** What [load] finds, again each time the app is opened or one of [keys] changes. Null until it has; [Found] null: it couldn't be read. */
@Composable
private fun <T> loaded(vararg keys: Any?, load: suspend () -> T?): State<Found<T>?> {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val state = remember(*keys) { mutableStateOf<Found<T>?>(null) }
    LaunchedEffect(*keys) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { state.value = Found(load()) } }
    return state
}

/** [content] of what was loaded; the room for it until then. */
@Composable
private fun <T> Show(loaded: Found<T>?, content: @Composable (T) -> Unit) {
    if (loaded == null) return Box(Modifier.fillMaxWidth().heightIn(min = 210.dp), Alignment.Center) { Text("…") }
    if (loaded.value == null) return Text("Coach can’t get these numbers right now.")
    content(loaded.value)
}

/** How much to show: one of [options]. */
@Composable
private fun <T> Choice(options: List<Pair<T, String>>, chosen: T, onChoose: (T) -> Unit) {
    val colors = ChartColors.now()
    Row(Modifier.fillMaxWidth().background(colors.fill, RoundedCornerShape(10.dp)).padding(4.dp).selectableGroup().semantics { contentDescription = "How much to show" }) {
        for ((value, label) in options) {
            val isChosen = value == chosen
            Box(
                Modifier.weight(1f).clip(RoundedCornerShape(8.dp)).then(if (isChosen) Modifier.background(colors.main) else Modifier)
                    .selectable(isChosen, role = Role.RadioButton) { onChoose(value) }.heightIn(min = 48.dp),
                Alignment.Center,
            ) { Text(label, color = if (isChosen) colors.onMain else LocalContentColor.current, fontWeight = if (isChosen) FontWeight.SemiBold else null) }
        }
    }
}

/** To the time before and after the one shown, which [title] names. [back]: how many times "Earlier" was tapped. */
@Composable
private fun Earlier(title: String, back: Int, canGoBack: Boolean, onMove: (Int) -> Unit) {
    val colors = ButtonDefaults.textButtonColors(contentColor = ChartColors.now().main)
    FlowRow(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, itemVerticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = { onMove(back + 1) }, enabled = canGoBack, colors = colors) { Text("‹ Earlier") }
        Text(title, fontWeight = FontWeight.Bold)
        TextButton(onClick = { onMove(back - 1) }, enabled = back > 0, colors = colors) { Text("Later ›") }
    }
}
