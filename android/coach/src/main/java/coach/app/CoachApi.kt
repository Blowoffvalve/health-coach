package coach.app

import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.io.Serializable
import java.net.HttpURLConnection
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.Year
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** The server's address as someone [typed] it, `https://` in front if they left that out. Plain HTTP only to this phone itself (debug builds). */
fun serverAddress(typed: String): String {
    val address = typed.trim().let { if ("://" in it) it else "https://$it" }.trimEnd('/')
    val uri = runCatching { URI(address) }.getOrNull()
    if (uri?.host == null || uri.scheme.lowercase() !in setOf("http", "https")) throw IOException("that isn't a server's address")
    if (uri.scheme.lowercase() == "http" && uri.host != "localhost") throw IOException("the server's address has to start with https://")
    return address
}

/** The server a `coach://pair` link names, from the page that has the app (`/start/<secret>`); null for any other link. */
fun linkedServer(url: String?): String? {
    val link = runCatching { URI(url!!) }.getOrNull()?.takeIf { it.scheme == "coach" && it.host == "pair" } ?: return null
    val server = link.rawQuery.orEmpty().split("&").firstOrNull { it.startsWith("server=") }?.substringAfter("=") ?: return null
    return runCatching { serverAddress(URLDecoder.decode(server, Charsets.UTF_8)) }.getOrNull()
}

/** The server refused the app token: the app needs pairing again. */
class NotPairedException : IOException("The server no longer accepts this phone. Pair again.")

/** The owner hasn't agreed to their data being stored yet: the app has to ask first ([Consent]). */
class NotAgreedException : IOException("You haven't agreed to this yet. Open the app to answer.") {
    companion object {
        /** The server's status for it. */
        const val STATUS = 428
    }
}

/** The server answered with an error [status]; the message is its reason. [isCoachs]: coach itself said so, not whatever stands in front of it. */
class ServerError(val status: Int, message: String, val isCoachs: Boolean = true) : IOException(message)

/** No answer from the server: the phone is offline, or the server is. [cause] has the technical reason, which isn't for screens. */
class OutOfReachException(cause: IOException? = null) : IOException("there's no connection", cause)

/** The newest glucose reading, whenever it was taken. [source]: the app that wrote it. */
data class Glucose(val mgDl: Double, val time: Instant, val source: String)

/**
 * Today's calories: eaten so far, the target, and what is left. [basis] says where the day's [burn] came from:
 * "fitbit" (measured so far, by any device, plus the rest of the day) or "profile" (the estimate, when that is missing or stale).
 * All but [eaten] are null before onboarding.
 */
data class Budget(val eaten: Int, val target: Int?, val remaining: Int?, val basis: String? = null, val burn: Int? = null) : Serializable {
    companion object {
        fun parse(o: JSONObject) = Budget(
            eaten = o.getInt("eaten"),
            target = if (o.isNull("target")) null else o.getInt("target"),
            remaining = if (o.isNull("remaining")) null else o.getInt("remaining"),
            basis = if (o.isNull("basis")) null else o.getString("basis"),
            burn = if (o.isNull("burn")) null else o.getInt("burn"),
        )
    }
}

/** How the target is set: burn minus [deficit], never under [floor]; [activityFactor] scales the profile estimate. */
data class BudgetSettings(val deficit: Int, val floor: Int, val activityFactor: Double)

/** [stepsDelay]: how late steps are, such as "5–20 min", if their device's delay is known. [hasWatch]: they have a watch or band. */
data class Today(val date: String, val steps: Long, val glucose: Glucose?, val stepsDelay: String?, val hasWatch: Boolean) {
    companion object {
        /** `GET /today`. Its budget isn't used: the phone adds up the day itself ([DayOfMeals]). */
        fun parse(o: JSONObject) = Today(
            o.getString("date"), o.getLong("steps"),
            o.optJSONObject("glucose")?.let { Glucose(it.getDouble("mg_dl"), Instant.parse(it.getString("time")), it.getString("source")) },
            if (o.isNull("steps_delay")) null else o.getString("steps_delay"), o.optBoolean("has_watch"),
        )
    }
}

/** Body measurements the server turns into a daily target. Metric on the wire; the screen shows lb and ft/in. */
data class Profile(val sex: String, val birthYear: Int, val heightCm: Double, val weightKg: Double)

/**
 * One of the user's usual meal times, local to the phone: the server asks "have you eaten?" at [ask] (halfway through
 * the user's own; null when the app doesn't know). [learned]: the server worked it out from when the user ate,
 * rather than the user setting it; [fromGlucose]: rises in their glucose had a part in that.
 */
data class MealWindow(
    val name: String,
    val start: LocalTime,
    val end: LocalTime,
    val learned: Boolean = false,
    val ask: LocalTime? = null,
    val fromGlucose: Boolean = false,
) {
    companion object {
        /** Times on the wire and on screen: 24-hour HH:mm. */
        val HHMM: java.time.format.DateTimeFormatter = java.time.format.DateTimeFormatter.ofPattern("HH:mm")
    }
}

/**
 * Meal times as the server holds them: the user's [own] windows (null before onboarding), the [current] ones prompts
 * use (learned once there are enough days of meals, the user's own until then) and on how many days of the last 4 weeks
 * meals were logged ([historyDays]), and logged or seen in glucose ([eatenDays]).
 */
data class MealTimes(
    val own: List<MealWindow>?,
    val current: List<MealWindow>?,
    val historyDays: Int,
    val eatenDays: Int = historyDays,
)

/**
 * The user's set night, local to the phone. [bedtime] may be later in the day than [wake] (across midnight).
 * [windDownCheck]: the device or routine check the wind-down reminder names, half an hour before bedtime, if any.
 */
data class SleepTimes(val bedtime: LocalTime, val wake: LocalTime, val windDownCheck: String? = null)

/** [times]: null before the user has set them. [hasWatch]: they have a watch or band, which sends their sleep. */
data class SleepSettings(val times: SleepTimes?, val hasWatch: Boolean)

data class MealItem(val name: String, val kcal: Int) : Serializable

/**
 * A logged meal: [time] is local to where it was eaten, with its offset. [notes]: what the user said its estimate got
 * wrong, oldest first. [notEaten]: the items they took off because they didn't eat them.
 */
data class Meal(
    val id: String,
    val time: OffsetDateTime,
    val caption: String?,
    val items: List<MealItem>,
    val totalKcal: Int,
    val notes: List<String> = emptyList(),
    val notEaten: List<MealItem> = emptyList(),
) : Serializable {
    /** "Didn't eat this" on item [index]. The total stays the server's to recount. */
    fun takeOff(index: Int) = copy(items = items.filterIndexed { i, _ -> i != index }, notEaten = notEaten + items[index])

    /** Undoes [takeOff] for the item at [index] of [notEaten]. */
    fun putBack(index: Int) = copy(items = items + notEaten[index], notEaten = notEaten.filterIndexed { i, _ -> i != index })

    /** As the server sends it ([parse]). */
    fun toJson(): JSONObject = JSONObject().put("id", id).put("time", time.toString()).put("caption", caption ?: JSONObject.NULL)
        .put("items", items.toJson()).put("total_kcal", totalKcal).put("notes", JSONArray(notes)).put("not_eaten", notEaten.toJson())

    companion object {
        fun parse(o: JSONObject): Meal {
            return Meal(
                id = o.getString("id"),
                time = OffsetDateTime.parse(o.getString("time")),
                caption = if (o.isNull("caption")) null else o.getString("caption"),
                items = mealItems(o.getJSONArray("items")),
                totalKcal = o.getInt("total_kcal"),
                // Absent from a server older than this app.
                notes = o.optJSONArray("notes")?.let { n -> (0 until n.length()).map(n::getString) }.orEmpty(),
                notEaten = o.optJSONArray("not_eaten")?.let(::mealItems).orEmpty(),
            )
        }
    }
}

internal fun List<MealItem>.toJson() = JSONArray(map { JSONObject().put("name", it.name).put("kcal", it.kcal) })

internal fun mealItems(a: JSONArray): List<MealItem> = (0 until a.length()).map { i -> a.getJSONObject(i).let { MealItem(it.getString("name"), it.getInt("kcal")) } }

/**
 * A rise in glucose with no meal logged near it, waiting for an answer: it [start]ed (local to the asked zone) at
 * [baselineMgDl] and reached [peakMgDl] (200 means 200 or more: Lingo stops there).
 */
data class Rise(val start: OffsetDateTime, val baselineMgDl: Double, val peakMgDl: Double) {
    companion object {
        /** One of `GET /rises`. */
        fun parse(o: JSONObject) = Rise(OffsetDateTime.parse(o.getString("start")), o.getDouble("baseline_mg_dl"), o.getDouble("peak_mg_dl"))

        // The server's rules (`engine.RISE_LOOKBACK`, `MEAL_BEFORE_RISE` and `MEAL_AFTER_RISE`).
        private val ASKED_FOR = Duration.ofHours(12)
        private val MEAL_BEFORE = Duration.ofMinutes(90)
        private val MEAL_AFTER = Duration.ofMinutes(30)

        /** Those of [rises] still to ask about [now]: not one from long ago, nor one that a meal answers which the server may not have yet. */
        fun open(rises: List<Rise>, meals: List<Instant>, now: Instant): List<Rise> = rises.filter { rise ->
            val start = rise.start.toInstant()
            start >= now.minus(ASKED_FOR) && meals.none { it >= start.minus(MEAL_BEFORE) && it <= start.plus(MEAL_AFTER) }
        }
    }
}

/**
 * Something to do, due now: it stays on Home until marked done. [due] is local to the asked zone. [about]: the caregiver it
 * asks or tells the owner about, if any.
 */
data class Reminder(val id: String, val title: String, val body: String, val due: OffsetDateTime, val about: About? = null) {
    /** A caregiver, by the owner's name for them. */
    data class About(val id: Long, val name: String)

    /** Who was let in without the owner being asked: Home offers to stop sharing with them. */
    val added: About? get() = about?.takeIf { id.startsWith("new-caregiver-") }

    /** The page ([FeaturePages]) that answers it; null for a chore done elsewhere. */
    val page: String? get() = when (id) {
        "choose-features" -> FeaturePages.SET_UP
        "glucose-sensor", NEW_MEDICATION, NEW_BLOOD_PRESSURE -> FeaturePages.FEATURES
        else -> FeaturePages.BLOOD_PRESSURE.takeIf { isHighPressure } ?: medicine?.let(FeaturePages::medicine) ?: about?.takeIf { id.startsWith("allow-caregiver-") }?.let { FeaturePages.allow(it.id) }
    }

    /** The medicine that is running out, if that is what it says. */
    private val medicine: Long? get() = Regex("refill-(\\d+)-.*").matchEntire(id)?.groupValues?.get(1)?.toLongOrNull()

    /** What to do about a very high blood pressure. */
    private val isHighPressure: Boolean get() = id.startsWith("high-pressure-")

    /** What the button to [page] says. */
    val pageButton: String get() = if (isHighPressure) "Open my readings" else if (medicine != null) "Count or buy more" else if (about != null) "Answer" else "Choose"

    /** Whether Done takes it away: one with a [page] mostly has to be answered there. */
    val canDismiss: Boolean get() = page == null || medicine != null || isHighPressure || id == NEW_MEDICATION || id == NEW_BLOOD_PRESSURE

    companion object {
        private const val NEW_MEDICATION = "new-medication"
        private const val NEW_BLOOD_PRESSURE = "new-blood-pressure"

        /** One of `GET /reminders`. */
        fun parse(o: JSONObject) = Reminder(o.getString("id"), o.getString("title"), o.getString("body"), OffsetDateTime.parse(o.getString("due")),
            o.optJSONObject("caregiver")?.let { About(it.getLong("id"), it.getString("name")) })
    }
}

/** What the server answers when a meal is logged: the meal, and today's budget with it counted. */
data class LoggedMeal(val meal: Meal, val budget: Budget) : Serializable {
    /** With the meal [changed], and the budget for [today] in [zone] added up again on the phone. */
    fun with(changed: Meal, today: LocalDate, zone: ZoneId): LoggedMeal {
        fun counted(m: Meal) = if (m.time.atZoneSameInstant(zone).toLocalDate() == today) m.totalKcal else 0
        val more = counted(changed) - counted(meal)
        return LoggedMeal(changed, budget.copy(eaten = budget.eaten + more, remaining = budget.remaining?.minus(more)))
    }
}

/** A weight: [time] is when they weighed, local to where they were. [source]: the app a device's came from; null: typed in. */
data class Weight(val id: String, val weightKg: Double, val time: OffsetDateTime, val source: String? = null) {
    /** As the server sends it ([of]). */
    fun toJson(): JSONObject = JSONObject().put("id", id).put("weight_kg", weightKg).put("time", time.toString()).put("source", source ?: JSONObject.NULL)

    companion object {
        fun of(o: JSONObject) = Weight(o.getString("id"), o.getDouble("weight_kg"), OffsetDateTime.parse(o.getString("time")),
            if (o.isNull("source")) null else o.getString("source"))
    }
}

/** What the server answers when a weight is logged: the entry, and today's budget with the new weight in it. */
data class LoggedWeight(val weight: Weight, val budget: Budget)

/**
 * A bug report sent from the app: the server files the admin's own as GitHub issues. [issueUrl] is null until it is filed
 * (the server keeps trying).
 */
data class BugReport(
    val id: String,
    val title: String,
    val created: OffsetDateTime,
    val issueUrl: String?,
)

/**
 * The latest bug reports sent. [public]: whether the next becomes a public GitHub issue (the admin's own) or goes to the
 * admin only (everyone else's).
 */
data class BugReports(val latest: List<BugReport>, val public: Boolean)

/** JSON over HTTP to the coach server: HTTPS, or plain HTTP to localhost in a debug build. */
class CoachApi(private val baseUrl: String, private val token: String? = null) {
    companion object {
        /** The most calories the server takes for a meal (`MEAL_KCAL`). An earlier meal's items can add up to more; refused, the new one would be lost. */
        const val MEAL_KCAL_MAX = 10_000
    }


    /** Exchanges the one-time code shown by `python -m coach pair-code` for an app token. */
    suspend fun pair(code: String): String =
        call("POST", "/pair", JSONObject().put("code", code).toString()).getString("token")

    /** A new code for this phone to show an owner's new one ([MoveLink]). */
    suspend fun startMove(): String = call("POST", "/phone/move", "{}").getString("code")

    suspend fun moveState(): MoveState = MoveState.parse(call("GET", "/phone/move", null))

    /** This phone's answer to which number the new one shows. */
    suspend fun pickNumber(number: Int): PickResult =
        PickResult.of(call("POST", "/phone/move/pick", JSONObject().put("number", number).toString()).getString("result"))

    /** The number the new phone shows, the same each time it asks, and null once it is paired; [ServerError] 410 if the move ended. */
    suspend fun moveNumber(move: PendingMove): Int? =
        call("POST", "/phone/move/scan", JSONObject().put("code", move.link.code).put("token", move.token).toString())
            .let { if (it.isNull("number")) null else it.getInt("number") }

    /** What the owner is asked and has answered, and the privacy notice; null from a server that doesn't ask yet. */
    suspend fun consent(): Consent? = try {
        Consent.parse(answer(Answer.CONSENT))
    } catch (e: ServerError) {
        if (e.status == 404) null else throw e
    }

    /**
     * Sends the owner's [answers]; [present]: who is with them, asked the first time, and
     * [shown] the people they were told can see it (409 if that has changed). Answers all of them as
     * they now stand.
     */
    suspend fun answerConsent(answers: Map<ConsentQuestion, Boolean>, present: String? = null, shown: List<Caregiver> = emptyList()): Consent =
        Consent.parse(call("POST", "/consent", Consent.answersJson(answers, present, shown).toString()))

    /** Turns coach off, or back on within 30 days. Doing it twice changes nothing. */
    suspend fun turn(on: Boolean) {
        call("POST", if (on) "/turn-on" else "/turn-off", "{}")
    }

    /** Whether to add what this phone still has from the days coach was off; after a yes it has to be sent again ([TokenStore.sendAgain]). */
    suspend fun addDaysOff(add: Boolean) {
        call("POST", "/days-off", JSONObject().put("add", add).toString())
    }

    /** The page to print with the last 3 months. */
    suspend fun copyToPrint(): String = webPage("POST", "${FeaturePages.COPY}/print") { it.readBytes().decodeToString() }

    /** Everything as spreadsheet files, a zip, into [to]. */
    suspend fun copyFiles(to: OutputStream) = webPage("POST", "${FeaturePages.COPY}/files") { it.copyTo(to); Unit }

    /** A file that one of the web pages offers to download, at [path] ([FeaturePages.file]), into [to]. */
    suspend fun file(path: String, to: OutputStream) = webPage("GET", path) { it.copyTo(to); Unit }

    /** From the web pages (`coach/web.py`), which know this phone by a cookie. */
    private suspend fun <T> webPage(method: String, path: String, read: (InputStream) -> T): T = try {
        val cookie = mapOf("Cookie" to "coach_phone=$token")
        if (method == "GET") request(method, path, null, cookie, read)
        else request(method, path, "", cookie + ("Content-Type" to "application/x-www-form-urlencoded"), read)
    } catch (e: ServerError) {
        // The page that says why is for a browser.
        throw ServerError(e.status, "the server said ${e.status}")
    }

    /** Answers whether a night's sleep is missing; null from an older server, which doesn't say. */
    suspend fun upload(batch: SampleBatch, zone: ZoneId = ZoneId.systemDefault()): Boolean? =
        call("POST", "/samples", batch.toJson(zone.id)).let { if (it.has("sleep_missing")) it.getBoolean("sleep_missing") else null }

    /** One of the answers the phone keeps ([SavedAnswers]), as the server sends it. "Today" is taken in the phone's current zone. */
    suspend fun answer(which: Answer): JSONObject = answer(which, ZoneId.systemDefault())

    suspend fun answer(which: Answer, zone: ZoneId): JSONObject {
        val here = "zone=" + URLEncoder.encode(zone.id, Charsets.UTF_8)
        return when (which) {
            Answer.TODAY -> call("GET", "/today?$here", null)
            Answer.ACTIVITY -> call("GET", "/activity?$here", null)
            Answer.MEALS -> LocalDate.now(zone).let { today ->
                coroutineScope { SavedMeals.join(listOf(today, today.minusDays(1)).map { async { call("GET", "/meals?$here&date=$it", null) } }.awaitAll()) }
            }
            Answer.RECENT_MEALS -> call("GET", "/meals/recent", null)
            Answer.RISES -> call("GET", "/rises?$here", null)
            Answer.REMINDERS -> call("GET", "/reminders?$here", null)
            // The kinds an older app didn't know, which the server otherwise leaves out.
            Answer.ALERTS -> call("GET", "/alerts?shows=${CareAlert.OFFLINE},${CareAlert.BACK}", null)
            Answer.CHARTS -> call("GET", "/charts?$here", null)
            Answer.WEIGHTS -> call("GET", "/weights?days=${Charts.WEIGHT_DAYS}", null)
            Answer.CONSENT -> call("GET", "/consent", null)
        }
    }

    /** The stored profile, or null before onboarding. */
    suspend fun profile(): Profile? {
        val body = call("GET", "/profile", null)
        if (body.isNull("sex")) return null
        // The server answers this year's age, which it works out from the birth year it keeps.
        return Profile(body.getString("sex"), Year.now().value - body.getInt("age"), body.getDouble("height_cm"), body.getDouble("weight_kg"))
    }

    suspend fun saveProfile(p: Profile) {
        // The age is for a server from before birth years; a newer one goes by the year.
        val body = JSONObject().put("sex", p.sex).put("birth_year", p.birthYear).put("age", Year.now().value - p.birthYear)
            .put("height_cm", p.heightCm).put("weight_kg", p.weightKg)
        call("PUT", "/profile", body.toString())
    }

    /** Which modules are switched on; all of them from a server that has no switches yet. */
    suspend fun modules(): Modules = try {
        Modules.parse(call("GET", "/settings/modules", null))
    } catch (e: ServerError) {
        if (e.status == 404) Modules.ALL else throw e
    }

    /** Which Home the app shows; Full from a server that has only the one. */
    suspend fun home(): HomeChoice = try {
        HomeChoice.parse(call("GET", "/home", null))
    } catch (e: ServerError) {
        if (e.status == 404) HomeChoice.FULL else throw e
    }

    /** Switches the Home the app shows. */
    suspend fun saveHome(simple: Boolean) {
        call("PUT", "/settings/home", JSONObject().put("home", if (simple) "simple" else "full").toString())
    }

    /** The meals of [date] in [zone]. */
    suspend fun meals(date: LocalDate, zone: ZoneId): List<Meal> =
        call("GET", "/meals?zone=" + URLEncoder.encode(zone.id, Charsets.UTF_8) + "&date=$date", null).list("meals", Meal::parse)

    /** Hands over what the phone holds about its medicine reminders ([DoseReport]) for the [DosePlan] to go on with. */
    suspend fun syncDoses(report: JSONObject): JSONObject = call("POST", "/medicines/sync", report.toString())

    /** The open alerts about people the owner is a caregiver for. */
    suspend fun alerts(): List<CareAlert> = answer(Answer.ALERTS).list("alerts", CareAlert::parse)

    /** Answers an alert. How it is then comes with [alerts]. */
    suspend fun answerAlert(alert: CareAlert, answer: CareAnswer) {
        call("POST", "/circles/${alert.circle}/alerts/${alert.id}/answer", JSONObject().put("answer", answer.wire).put("count", alert.count).toString())
    }

    suspend fun budgetSettings(): BudgetSettings {
        val body = call("GET", "/settings/budget", null)
        return BudgetSettings(body.getInt("deficit"), body.getInt("floor"), body.getDouble("activity_factor"))
    }

    suspend fun saveBudgetSettings(settings: BudgetSettings) {
        val body = JSONObject().put("deficit", settings.deficit).put("floor", settings.floor).put("activity_factor", settings.activityFactor)
        call("PUT", "/settings/budget", body.toString())
    }

    /** The usual meal windows in time order, as the user set them, or null before they have. */
    suspend fun mealWindows(): List<MealWindow>? = mealTimes().own

    /** The user's own meal windows, the ones prompts use now (learned or not), and the days of meal history. */
    suspend fun mealTimes(): MealTimes {
        val body = call("GET", "/settings/meal-windows", null)
        fun windows(field: String) = if (body.isNull(field)) null else body.getJSONArray(field).let { list ->
            (0 until list.length()).map { i ->
                list.getJSONObject(i).let {
                    MealWindow(it.getString("name"), LocalTime.parse(it.getString("start")), LocalTime.parse(it.getString("end")),
                        it.optBoolean("learned"), if (it.has("ask")) LocalTime.parse(it.getString("ask")) else null,
                        it.optBoolean("from_glucose"))
                }
            }
        }
        val logged = body.optInt("history_days")
        return MealTimes(windows("windows"), windows("current"), logged, body.optInt("eaten_days", logged))
    }

    /**
     * Replaces the meal windows; an empty list turns meal prompts off. The phone's [zone] goes with them, so prompts
     * land on local time even before the first sync.
     */
    suspend fun saveMealWindows(windows: List<MealWindow>, zone: ZoneId = ZoneId.systemDefault()) {
        val list = JSONArray(windows.map {
            JSONObject().put("name", it.name).put("start", it.start.format(MealWindow.HHMM)).put("end", it.end.format(MealWindow.HHMM))
        })
        call("PUT", "/settings/meal-windows", JSONObject().put("windows", list).put("zone", zone.id).toString())
    }

    /** The set bedtime and wake time, or null before the user has set them. */
    suspend fun sleepTimes(): SleepTimes? = sleepSettings().times

    suspend fun sleepSettings(): SleepSettings {
        val body = call("GET", "/settings/sleep", null)
        val hasWatch = body.optBoolean("has_watch")
        if (body.isNull("bedtime")) return SleepSettings(null, hasWatch)
        val check = if (body.isNull("wind_down_check")) null else body.optString("wind_down_check").ifBlank { null }
        return SleepSettings(SleepTimes(LocalTime.parse(body.getString("bedtime")), LocalTime.parse(body.getString("wake")), check), hasWatch)
    }

    /**
     * Sets the set bedtime and wake time, and the wind-down check (null clears it). Inside them, unless steps show
     * the user up, the coach sends nothing. The phone's [zone] goes with them, as with meal windows.
     */
    suspend fun saveSleepTimes(times: SleepTimes, zone: ZoneId = ZoneId.systemDefault()) {
        val body = JSONObject().put("bedtime", times.bedtime.format(MealWindow.HHMM)).put("wake", times.wake.format(MealWindow.HHMM))
            .put("wind_down_check", times.windDownCheck?.trim()?.ifBlank { null } ?: JSONObject.NULL)
        call("PUT", "/settings/sleep", body.put("zone", zone.id).toString())
    }

    /**
     * Sends a queued meal: its plate photo ([jpeg]) for an estimate, its caption alone when there's no photo, or, with
     * [PendingMeal.sameAs], a copy of that earlier meal (no estimate). The server stores the meal only if the estimate
     * succeeds, so a failure here (an IOException with the reason) leaves nothing half-saved. The meal's own id makes a
     * retry safe: the server answers a meal it already has without storing it twice, and refuses one deleted since (409).
     */
    suspend fun logMeal(meal: PendingMeal, jpeg: ByteArray?): LoggedMeal {
        val body = JSONObject()
            .put("id", meal.id)
            .put("caption", meal.caption ?: JSONObject.NULL)
            .put("time", meal.time.toString())
            .put("zone", meal.zone)
        // Another one's food and calories are the server's to copy; [PendingMeal.kcal] is what the phone knew of them.
        if (meal.sameAs != null) body.put("same_as", meal.sameAs) else {
            meal.kcal?.let { body.put("total_kcal", it.coerceAtMost(MEAL_KCAL_MAX)) }
            meal.items?.let { body.put("items", it.toJson()) }
            meal.notEaten?.let { body.put("not_eaten", it.toJson()) }
        }
        jpeg?.let { putPhoto(body, it, meal.marked) }
        return logged(call("POST", "/meals", body.toString()))
    }

    /** Marks reminder [id] done: it leaves Home for good. */
    suspend fun reminderDone(id: String) {
        call("POST", "/reminders/" + URLEncoder.encode(id, Charsets.UTF_8) + "/done", "{}")
    }

    /** Ends [caregiver]'s access to the owner's data, at once. */
    suspend fun stopSharing(caregiver: Long) {
        call("POST", "/caregivers/$caregiver/stop", "{}")
    }

    /** "I didn't eat" for the rise that started at [start]: the coach asks about it no more. */
    suspend fun declineRise(start: OffsetDateTime) {
        call("POST", "/rises/declined", JSONObject().put("start", start.toString()).toString())
    }

    /** The times of day for the walk reminder, in order (none: no reminder), or null before the user has chosen. */
    suspend fun walkTimes(): List<LocalTime>? {
        val times = call("GET", "/settings/walk-times", null).optJSONArray("times") ?: return null
        return (0 until times.length()).map { LocalTime.parse(times.getString(it)) }
    }

    /** Replaces the walk reminder's times, local to the phone; none means no reminder. */
    suspend fun saveWalkTimes(times: List<LocalTime>, zone: ZoneId = ZoneId.systemDefault()) {
        val body = JSONObject().put("times", JSONArray(times.map { it.format(MealWindow.HHMM) })).put("zone", zone.id)
        call("PUT", "/settings/walk-times", body.toString())
    }

    /**
     * Corrects meal [id]: what [edit] leaves null stays as it is. [made]: when the owner did it, as it may be sent much later; the server refuses
     * it (409) if the meal was changed after that. The time may be earlier on the day it was set, or the day before, in [zone]; [timeSet]: when
     * that was.
     */
    suspend fun editMeal(id: String, edit: MealEdit, made: Instant, timeSet: Instant? = null, zone: ZoneId = ZoneId.systemDefault()): LoggedMeal {
        val body = JSONObject().put("zone", zone.id).put("changed_at", made.toString())
        edit.items?.let { body.put("items", it.toJson()) }
        edit.notEaten?.let { body.put("not_eaten", it.toJson()) }
        edit.totalKcal?.let { body.put("total_kcal", it) }
        edit.time?.let { body.put("time", it.toString()).put("time_changed_at", (timeSet ?: made).toString()) }
        return logged(call("PUT", mealPath(id), body.toString()))
    }

    /**
     * Estimates meal [id] again after what the user says was wrong ("it's efo riro, not egusi"). The server
     * keeps no photos, so [photo] sends the plate again if the phone still has it. The answer replaces the meal's items and total; a failure
     * changes nothing. Sent again after a lost answer, it is answered without another estimate.
     */
    suspend fun reEstimate(id: String, asked: NewEstimate, photo: ModelPhoto?, zone: ZoneId = ZoneId.systemDefault()): LoggedMeal {
        val body = JSONObject().put("id", asked.id).put("note", asked.notes.last()).put("zone", zone.id).put("changed_at", asked.made.toString())
        asked.notes.dropLast(1).takeIf { it.isNotEmpty() }?.let { body.put("earlier_notes", JSONArray(it)) }
        photo?.let { putPhoto(body, it.jpeg, it.marked) }
        return logged(call("POST", mealPath(id) + "/estimate", body.toString()))
    }

    private fun putPhoto(body: JSONObject, jpeg: ByteArray, marked: Boolean) {
        body.put("photo", Base64.getEncoder().encodeToString(jpeg)).put("mime", "image/jpeg").put("marked", marked)
    }

    /** Deletes a meal, as the owner did at [made]: see [editMeal]. */
    suspend fun deleteMeal(id: String, made: Instant, zone: ZoneId = ZoneId.systemDefault()) {
        call("DELETE", mealPath(id) + "?zone=" + URLEncoder.encode(zone.id, Charsets.UTF_8) + "&changed_at=$made", null)
    }

    /**
     * Logs a weight. The newest by the time it was measured is the profile's, and the budget's fallback estimate follows it. Sending the same
     * entry again after a dropped connection stores it once.
     */
    suspend fun logWeight(weight: PendingWeight, zone: ZoneId = ZoneId.systemDefault()): LoggedWeight {
        val answer = call("POST", "/weights", weight.toJson(zone).toString())
        return LoggedWeight(Weight.of(answer.getJSONObject("weight")), Budget.parse(answer.getJSONObject("budget")))
    }

    /** Whether the owner can say a blood pressure reading: they said yes to voice, and the server can have it written down. */
    suspend fun canSayReading(): Boolean = call("GET", "/blood-pressure/say", null).getBoolean("can")

    /** What the server heard in [recording], a WAV file, to read with [SpokenReading.parse]. Nothing is stored. */
    suspend fun hearReading(recording: ByteArray): JSONObject =
        call("POST", "/blood-pressure/say", JSONObject().put("audio", Base64.getEncoder().encodeToString(recording)).toString())

    /** Stores [reading], once the owner said it is right. Answers whether it is very high. */
    suspend fun saveSpokenReading(reading: SpokenReading): Boolean =
        call("POST", "/blood-pressure/said", reading.toJson().toString()).getBoolean("very_high")

    /** The weights of the last [days] days, oldest first. */
    suspend fun weights(days: Int = 30): List<Weight> {
        val list = call("GET", "/weights?days=$days", null).getJSONArray("weights")
        return (0 until list.length()).map { Weight.of(list.getJSONObject(it)) }
    }

    /**
     * Sends a bug report, which the server files as a public GitHub issue if it is the admin's: [text] with the app and phone details in
     * [app] (version, android, device). [id] makes a retry after a dropped connection file it once.
     */
    suspend fun reportBug(id: String, text: String, app: Map<String, String>): BugReport {
        val body = JSONObject().put("id", id).put("text", text).put("app", JSONObject(app))
        return bugReport(call("POST", "/bugs", body.toString()).getJSONObject("bug"))
    }

    /** The latest bug reports sent, newest first, and who reads the next one. */
    suspend fun bugReports(): BugReports {
        val answer = call("GET", "/bugs", null)
        val list = answer.getJSONArray("bugs")
        // A server from before #70 makes every report public.
        return BugReports((0 until list.length()).map { bugReport(list.getJSONObject(it)) }, answer.optBoolean("public", true))
    }

    private fun bugReport(o: JSONObject): BugReport {
        val issue = o.optJSONObject("issue")
        return BugReport(
            o.getString("id"), o.getString("title"), OffsetDateTime.parse(o.getString("created")),
            issue?.getString("url"),
        )
    }

    private fun mealPath(id: String) = "/meals/" + URLEncoder.encode(id, Charsets.UTF_8)

    /** The meal and today's budget, as POST and PUT /meals answer them. */
    private fun logged(answer: JSONObject) = LoggedMeal(Meal.parse(answer.getJSONObject("meal")), Budget.parse(answer.getJSONObject("budget")))

    /**
     * Tells the server the phone was first unlocked this morning, or after the set wake time, at [at]: a sign the owner is up. The zone
     * goes with it, as after a flight this can come before any upload. False if the server didn't count it.
     */
    suspend fun reportUnlock(at: ZonedDateTime): Boolean {
        val body = JSONObject().put("time", at.toOffsetDateTime().toString()).put("zone", at.zone.id)
        return !call("POST", "/phone/unlocks", body.toString()).isNull("unlocked")
    }

    /** Tells the server how this phone is set up ([PhoneReport]), for the admin. */
    suspend fun reportPhone(report: PhoneReport) {
        call("POST", "/phone/report", report.toJson().toString())
    }

    /**
     * Asks for a place under the day's notification cap for a glucose stall alert the phone wants to show itself
     * ([key] names it, so asking twice counts once). The (title, body) to show, as the tone check wrote them, once the
     * place is taken; null when there is none.
     */
    suspend fun mayPost(key: String, title: String, body: String): Pair<String, String>? {
        val answer = call("POST", "/notifications/phone", JSONObject().put("key", key).put("title", title).put("body", body).toString())
        return if (answer.getBoolean("post")) answer.getString("title") to answer.getString("body") else null
    }

    /** Tells the server this phone has shown every message up to [id]. */
    suspend fun confirmDelivered(id: Long) {
        call("POST", "/notifications/delivered", JSONObject().put("id", id).toString())
    }

    /** The version of this app phones should run, or null when none is published. */
    suspend fun latestApp(): AppRelease? =
        call("GET", "/app", null).optJSONObject("latest")?.let { AppRelease(it.getLong("version_code"), it.getString("sha256")) }

    /** Fetches that version's APK into [to]. */
    suspend fun downloadApp(to: File) {
        request("GET", "/app/apk", null) { answer -> to.outputStream().use { answer.copyTo(it) } }
    }

    private suspend fun call(method: String, path: String, body: String?): JSONObject =
        request(method, path, body) { JSONObject(it.readBytes().decodeToString().ifEmpty { "{}" }) }

    private suspend fun <T> request(method: String, path: String, body: String?, headers: Map<String, String> = emptyMap(), read: (InputStream) -> T): T = withContext(Dispatchers.IO) {
        val conn = URI(baseUrl.trimEnd('/') + path).toURL().openConnection() as HttpURLConnection
        var answered = false
        try {
            conn.requestMethod = method
            conn.connectTimeout = 15_000
            conn.readTimeout = 45_000
            token?.let { conn.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) conn.setRequestProperty("Content-Type", "application/json")
            headers.forEach(conn::setRequestProperty)
            if (body != null) {
                conn.doOutput = true
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val status = conn.responseCode
            answered = true
            if (status == 401) throw NotPairedException()
            if (status == NotAgreedException.STATUS) throw NotAgreedException()
            if (status >= 400) {
                val text = conn.errorStream?.use { it.readBytes().decodeToString() }.orEmpty()
                val reason = runCatching { JSONObject(text).getString("error") }.getOrNull()
                throw ServerError(status, reason ?: "server said $status", isCoachs = reason != null)
            }
            conn.inputStream.use(read)
        } catch (e: IOException) {
            // Once it has answered, [read] may also fail to write a file.
            throw if (!answered || e is SocketException || e is SocketTimeoutException) OutOfReachException(e) else e
        } finally {
            conn.disconnect()
        }
    }
}
