package coach.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.util.Locale
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** Which Home the app shows, Simple or Full, and what it calls the owner there; null until someone has named them. */
data class HomeChoice(val simple: Boolean, val name: String? = null) {
    companion object {
        /** On a phone paired before there were two, until the server says, and with a server that has only the one. */
        val FULL = HomeChoice(simple = false)

        /** `GET /home`. */
        fun parse(o: JSONObject) = HomeChoice(o.getString("home") == "simple", if (o.isNull("name")) null else o.getString("name"))
    }
}

/** The Home picked on this phone that the server doesn't have yet: true for Simple; null if it has. */
interface HomeState {
    var homeToSend: Boolean?
}

private val sendingHome = Mutex()

/** Which Home to show. One picked on this phone is sent first and goes before the server's, which would undo it. One at a time, so the last picked wins. */
suspend fun homeNow(state: HomeState, save: suspend (Boolean) -> Unit, read: suspend () -> HomeChoice): HomeChoice = sendingHome.withLock {
    state.homeToSend?.let { picked ->
        save(picked)
        if (state.homeToSend == picked) state.homeToSend = null
    }
    val said = read()
    // Picked while the server was answering.
    state.homeToSend?.let { said.copy(simple = it) } ?: said
}

suspend fun homeNow(api: CoachApi, state: HomeState): HomeChoice = homeNow(state, api::saveHome, api::home)

/**
 * Today's steps so far and last night's sleep in minutes, each next to the owner's usual. Null is what isn't known: [usual] and
 * [usualNight] until there are enough days or the server has said, [sleep] for someone whose sleep nothing records.
 */
data class DayActivity(
    val date: LocalDate,
    val steps: Long?,
    val usual: Long? = null,
    val sameWeekday: Boolean = false,
    val sleep: Int? = null,
    val usualNight: Int? = null,
) {
    val stepsSoFar: String = steps?.let(Labels::steps) ?: "…"

    val usualSteps: String? = usual?.let {
        val about = "Usually about %,d".format(if (it < 100) it / 10 * 10 else (it + 50) / 100 * 100)
        if (sameWeekday) "$about on a ${date.dayOfWeek.getDisplayName(TextStyle.FULL, Locale.ENGLISH)}"
        else "$about a day, counting all weekdays"
    }

    val lastNight: String? = sleep?.let { "${length(it)} of sleep" } ?: usualNight?.let { "No sleep recorded last night" }

    val usualSleep: String? = usualNight?.let { "Usually about ${length((it + 5) / 10 * 10)}" }

    companion object {
        /** `GET /activity`. */
        fun parse(o: JSONObject): DayActivity {
            val steps = o.getJSONObject("steps")
            val sleep = o.getJSONObject("sleep")
            fun JSONObject.minutes(field: String) = if (isNull(field)) null else getInt(field)
            return DayActivity(LocalDate.parse(o.getString("date")), steps.getLong("today"), if (steps.isNull("usual")) null else steps.getLong("usual"),
                steps.getBoolean("same_weekday"), sleep.minutes("minutes"), sleep.minutes("usual"))
        }

        /**
         * What Simple Home shows: the [phone]'s own numbers, and from the [server] the usual ones and what the phone can't read. What the
         * server said on another day is left out: the steps start again at midnight, and the usual is for a weekday. Null if nothing is known.
         */
        fun of(phone: PhoneReadings, server: DayActivity?): DayActivity? {
            val said = server?.takeIf { it.date == phone.date } ?: DayActivity(phone.date, steps = null)
            return said.copy(steps = phone.steps ?: said.steps, sleep = if (phone.sleep != null) phone.sleep.value else said.sleep)
                .takeIf { it.steps != null || it.lastNight != null }
        }

        /** "6 h 48 min". */
        fun length(minutes: Int): String =
            listOfNotNull("${minutes / 60} h".takeIf { minutes >= 60 }, "${minutes % 60} min".takeIf { minutes % 60 > 0 || minutes < 60 }).joinToString(" ")
    }
}

/** Switches between the two Homes with one tap. In the app and not a web page, so that it works without a connection. */
@Composable
fun HomeChoiceScreen(simple: Boolean, onPick: (simple: Boolean) -> Unit, onDone: () -> Unit) {
    BackLink("Back", onDone)
    PageTitle("Your Home")
    Text("The first screen of the app on your phone.")
    Rows {
        for ((name, says, isSimple) in listOf(Triple("Simple", "Reminders and big buttons", true), Triple("Full", "Everything on one screen", false))) {
            if (isSimple == simple) BigRow(name, "$says. Showing now") else BigRow(name, "$says. Tap to switch") { onPick(isSimple) }
        }
    }
}

/** What Home can ask for that isn't from the server. */
enum class HomeAsk { WEIGHT, WALK, MEAL, FULL_SCREEN, HOME_SCREEN }

/**
 * What has the one filled button on Home: the first that asks for something, in the order it is shown. [refused]: what couldn't be saved.
 * [after]: what comes below the [reminders]. Null if nothing asks.
 */
fun mainOnHome(alerts: List<CareAlert>, doses: List<Dose>, measuring: List<MeasureReminder>, refused: List<Any>, reminders: List<Reminder>, after: List<HomeAsk>): Any? =
    alerts.firstOrNull { it.asks } ?: doses.firstOrNull { !it.taken } ?: measuring.firstOrNull { it.opens } ?: refused.firstOrNull()
        ?: reminders.firstOrNull { it.page != null } ?: after.firstOrNull()

/** The top of Simple Home. */
@Composable
fun Greeting(name: String?) {
    Small(LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)))
    PageTitle(if (name == null) "Hello" else "Hello, $name")
}

/** Says that this phone's first sync with the server is under way, which takes long: somebody waits for their data to show. No other is mentioned. */
@Composable
fun FirstSyncSign(syncing: Boolean) {
    var shown by remember { mutableStateOf(false) }
    LaunchedEffect(syncing) {
        if (syncing) delay(SYNC_SIGN_AFTER)
        shown = syncing
    }
    if (!shown) return
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(Labels.FIRST_SYNC)
        LinearProgressIndicator(Modifier.fillMaxWidth())
    }
}

/** Without a connection it is over by then, in ms: a sign would only flicker. */
private const val SYNC_SIGN_AFTER = 1_500L

/** Today's activity on Simple Home; [activity] is null until anything is known. [onSteps], [onSleep]: open its chart, null without one. */
@Composable
fun TodaySoFar(activity: DayActivity?, onSteps: (() -> Unit)?, onSleep: (() -> Unit)?) {
    PartTitle("Today so far")
    if (activity == null) return Text("…")
    Rows {
        BigRow(activity.stepsSoFar, activity.usualSteps, CoachIcon.WALK, onSteps)
        activity.lastNight?.let { BigRow(it, activity.usualSleep, CoachIcon.MOON, onSleep) }
    }
}

/** Says plainly that nobody watches over the owner: on Simple Home, and on Full with medicines on. */
@Composable
fun NobodyIsTold(onAdd: () -> Unit) = Card {
    Row(horizontalArrangement = Arrangement.spacedBy(9.dp), verticalAlignment = Alignment.CenterVertically) {
        Sign(CoachIcon.WARN)
        Text("Right now, nobody is told if you don't answer a medicine reminder.", fontWeight = FontWeight.SemiBold)
    }
    OutlinedButton(onClick = onAdd) { ButtonText("Add someone", CoachIcon.ADD) }
}

/** Everything Simple Home leaves out: logging and settings, of the modules that are on. */
@Composable
fun MoreScreen(modules: Modules, open: (Screen) -> Unit, openPage: (String) -> Unit, onDone: () -> Unit) {
    BackLink("Home", onDone)
    PageTitle("More")
    Rows {
        if (Module.MEALS in modules) {
            BigRow("Log a meal", icon = CoachIcon.FORK) { open(Screen.CAPTURE) }
            BigRow("Today's meals", icon = CoachIcon.FORK) { open(Screen.MEALS) }
        }
        if (modules.missedMeals) BigRow("Meals I may have missed", "When glucose rose and no meal was logged", icon = CoachIcon.FORK) { open(Screen.MISSED_MEAL) }
        if (Module.WEIGH_IN in modules) BigRow("Log weight", icon = CoachIcon.SCALE) { open(Screen.WEIGHT) }
        if (Module.MEDICATION in modules) BigRow("My reminders", "How they reach you", icon = CoachIcon.BELL) { openPage(FeaturePages.REMINDERS) }
        if (Module.MEDICATION in modules) BigRow("My medicines", "What, when, and how many are left", icon = CoachIcon.PILL) { openPage(FeaturePages.MEDICINES) }
        if (Module.BLOOD_PRESSURE in modules) BigRow("My blood pressure", "Readings, and reminders to measure", icon = CoachIcon.HEART) { openPage(FeaturePages.BLOOD_PRESSURE) }
        BigRow("My lab reports", "Pictures of your results", icon = CoachIcon.DOC) { openPage(FeaturePages.LAB_REPORTS) }
        BigRow("Sleep times", icon = CoachIcon.MOON) { open(Screen.SLEEP_TIMES) }
        if (Module.WALK in modules) BigRow("Walking times", icon = CoachIcon.WALK) { open(Screen.WALK_TIMES) }
        if (Module.MEALS in modules) {
            BigRow("Meal times", icon = CoachIcon.FORK) { open(Screen.MEAL_TIMES) }
            BigRow("Budget settings", icon = CoachIcon.GEAR) { open(Screen.BUDGET) }
        }
        if (Module.GLUCOSE in modules) BigRow("Late glucose", "When we tell you", icon = CoachIcon.BELL) { open(Screen.GLUCOSE_LATE) }
        BigRow("Birth year, height and weight", icon = CoachIcon.USER) { open(Screen.PROFILE) }
        BigRow("Features", "Conditions, and what's switched on", icon = CoachIcon.HEART) { openPage(FeaturePages.FEATURES) }
        BigRow("Text or voice, and quiet hours", "How messages reach you", icon = CoachIcon.MIC) { openPage(FeaturePages.PREFERENCES) }
        BigRow("Home", "Home is simple", icon = CoachIcon.HOUSE) { open(Screen.HOME_CHOICE) }
        BigRow("Privacy", "Your choices, stop sharing, the privacy notice", icon = CoachIcon.LOCK) { open(Screen.PRIVACY) }
        BigRow("Save a copy of my data", "To print, or as spreadsheet files", icon = CoachIcon.SHARE) { open(Screen.EXPORT) }
        BigRow("Move to a new phone", icon = CoachIcon.PHONE) { open(Screen.MOVE) }
        BigRow("Something isn't working", "Tell us", icon = CoachIcon.MESSAGE) { open(Screen.BUG_REPORT) }
    }
}
