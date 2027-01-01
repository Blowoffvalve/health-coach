package coach.app

import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

/*
 * What the owner changes about a meal, kept on the phone until the server has it (#181). [MealQueue] stores it beside the meals themselves.
 */

/** What the owner changed by hand; null is what they left as it was. New [items] recount the total, unless [totalKcal] is given too. */
data class MealEdit(
    val items: List<MealItem>? = null,
    val notEaten: List<MealItem>? = null,
    val totalKcal: Int? = null,
    val time: OffsetDateTime? = null,
) {
    /** Whether it says what was eaten or its calories, which no estimate asked for before replaces. */
    val isAboutFood: Boolean get() = items != null || notEaten != null || totalKcal != null

    val isEmpty: Boolean get() = !isAboutFood && time == null

    fun applyTo(meal: Meal): Meal = meal.copy(
        items = items ?: meal.items,
        notEaten = notEaten ?: meal.notEaten,
        totalKcal = totalKcal ?: items?.sumOf { it.kcal } ?: meal.totalKcal,
        time = time ?: meal.time,
    )

    /** This and then a [later] one, as one. */
    fun then(later: MealEdit) = MealEdit(
        later.items ?: items, later.notEaten ?: notEaten, later.totalKcal ?: totalKcal.takeIf { later.items == null }, later.time ?: time)

    /** Made to [shown], the meal on the screen: a dish typed in again is no longer one they didn't eat, as on the server (`_still_off`). */
    fun on(shown: Meal): MealEdit {
        if (items == null || notEaten != null || shown.notEaten.isEmpty()) return this
        val back = items.map(::dish).toSet() - shown.items.map(::dish).toSet()
        return copy(notEaten = shown.notEaten.filter { dish(it) !in back })
    }

    private fun dish(item: MealItem) = item.name.substringBefore(",").trim().lowercase()
}

/**
 * A new estimate the owner asked for, by what they said the last one got wrong: [notes], oldest first. [id] lets the server tell a request it has
 * answered already. [failed]: how often the model couldn't.
 */
data class NewEstimate(val id: String, val notes: List<String>, val made: Instant, val failed: Int = 0)

/**
 * What the owner changed about one meal and the server doesn't have yet: an [edit] and then a [newEstimate], or that it is [deleted]. The change made
 * last wins, so this is always as they want it now. [meal]: as the server had it, which it goes back to if this is refused. Each part has the moment
 * it was made, [timeSet] being the time's own, which was checked against the day it was set on in [zone].
 * [circle]: whose meal it is ([Settings.circle]), as the phone can be paired for another owner while this waits.
 */
data class Correction(
    val meal: Meal,
    val circle: String? = null,
    val edit: MealEdit? = null,
    val edited: Instant? = null,
    val timeSet: Instant? = null,
    val zone: String? = null,
    val newEstimate: NewEstimate? = null,
    val deleted: Instant? = null,
) {
    val id: String get() = meal.id

    val isDone: Boolean get() = edit == null && newEstimate == null && deleted == null

    private val last: Instant? get() = listOfNotNull(edited, newEstimate?.made, deleted).maxOrNull()

    /** [now], but never before the change it follows: the phone's clock may have been put back. */
    private fun after(now: Instant) = maxOf(now, last ?: now)

    /** Calories changed by hand stay: a new estimate that is waiting is dropped. One that only gets another time still goes, after that. */
    fun edited(change: MealEdit, now: Instant, here: ZoneId): Correction {
        val at = after(now)
        return copy(edit = edit?.then(change) ?: change, edited = at, timeSet = if (change.time != null) at else timeSet,
            zone = if (change.time != null) here.id else zone, newEstimate = if (change.isAboutFood) null else newEstimate?.copy(made = at))
    }

    /** One request with every note the server may not have; the same note twice in a row is one. */
    fun estimateAgain(note: String, now: Instant): Correction {
        if (newEstimate?.notes?.lastOrNull() == note) return this
        return copy(newEstimate = NewEstimate(UUID.randomUUID().toString(), (newEstimate?.notes.orEmpty() + note).takeLast(NOTES_MAX), after(now)))
    }

    fun deleted(now: Instant) = Correction(meal, circle, deleted = after(now))

    /** [server]'s meal as the owner sees it: null once deleted. A new estimate shows when it's there. */
    fun applyTo(server: Meal): Meal? = if (deleted != null) null else edit?.applyTo(server) ?: server

    fun toJson(): JSONObject = JSONObject().put("meal", meal.toJson()).putOpt("circle", circle).putOpt("zone", zone).putOpt("deleted", deleted?.toString())
        .putOpt("edited", edited?.toString()).putOpt("time_set", timeSet?.toString())
        .putOpt("edit", edit?.let {
            JSONObject().putOpt("items", it.items?.toJson()).putOpt("not_eaten", it.notEaten?.toJson()).putOpt("total_kcal", it.totalKcal).putOpt("time", it.time?.toString())
        })
        .putOpt("estimate", newEstimate?.let { JSONObject().put("id", it.id).put("notes", JSONArray(it.notes)).put("made", it.made.toString()).put("failed", it.failed) })

    companion object {
        /** As many as the server keeps of a meal (`MEAL_NOTES_KEPT`). */
        private const val NOTES_MAX = 10

        fun parse(o: JSONObject) = Correction(
            Meal.parse(o.getJSONObject("meal")), o.text("circle"),
            o.optJSONObject("edit")?.let { e ->
                MealEdit(e.optJSONArray("items")?.let(::mealItems), e.optJSONArray("not_eaten")?.let(::mealItems),
                    if (e.has("total_kcal")) e.getInt("total_kcal") else null, e.text("time")?.let(OffsetDateTime::parse))
            },
            o.moment("edited"), o.moment("time_set"), o.text("zone"),
            o.optJSONObject("estimate")?.let { e ->
                NewEstimate(e.getString("id"), e.getJSONArray("notes").let { n -> (0 until n.length()).map(n::getString) }, Instant.parse(e.getString("made")), e.getInt("failed"))
            },
            o.moment("deleted"),
        )
    }
}

/** A change the server refused, which the owner has to be told of. [meal]: what it is now, or was if it [isGone]. */
data class RefusedChange(val meal: Meal, val isGone: Boolean, val circle: String? = null) {
    val id: String get() = meal.id

    /** What the notification says, or Home; [here]: where the phone is now. */
    fun title(here: ZoneId): String = "Your change to the meal at ${Words.clock(meal.time.atZoneSameInstant(here).toOffsetDateTime())} wasn't saved"

    val body: String get() = if (isGone) "That meal was already deleted." else "The meal is as it was before."

    fun toJson(): JSONObject = JSONObject().put("meal", meal.toJson()).put("gone", isGone).putOpt("circle", circle)

    companion object {
        fun parse(o: JSONObject) = RefusedChange(Meal.parse(o.getJSONObject("meal")), o.getBoolean("gone"), o.text("circle"))
    }
}

/** Sends the parts of a [Correction] to the server; each answers the meal as it is then. */
interface CorrectionSender {
    suspend fun edit(correction: Correction, edit: MealEdit): LoggedMeal
    suspend fun estimate(correction: Correction, asked: NewEstimate): LoggedMeal
    suspend fun delete(correction: Correction, at: Instant)
}

private fun JSONObject.moment(name: String): Instant? = text(name)?.let(Instant::parse)
