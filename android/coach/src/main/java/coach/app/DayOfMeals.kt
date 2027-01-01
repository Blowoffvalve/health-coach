package coach.app

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import org.json.JSONArray
import org.json.JSONObject

/**
 * The meals of the last two days as the server has them, with each day's budget there and the target for a later day ([laterTarget]), from the profile
 * alone. The budgets are for the days of [zone].
 */
data class SavedMeals(val zone: String, val meals: List<Meal>, val budgets: Map<LocalDate, Budget>, val laterTarget: Int?) {
    /** With what the owner changed and the server doesn't have yet. */
    fun corrected(waiting: List<Correction>): SavedMeals = copy(meals = meals.corrected(waiting))

    companion object {
        /** One saved answer of what `GET /meals` says of each day. */
        fun join(days: List<JSONObject>): JSONObject = JSONObject()
            .put("zone", days.first().getString("zone"))
            .put("later_target", days.first().opt("later_target") ?: JSONObject.NULL)
            .put("budgets", JSONObject().apply { days.forEach { put(it.getString("date"), it.getJSONObject("budget")) } })
            .put("meals", JSONArray(days.flatMap { day -> day.list("meals") { it } }.distinctBy { it.getString("id") }))

        /** What [join] made. */
        fun parse(o: JSONObject) = SavedMeals(
            o.getString("zone"), o.list("meals", Meal::parse),
            o.getJSONObject("budgets").let { all -> all.keys().asSequence().associate { LocalDate.parse(it) to Budget.parse(all.getJSONObject(it)) } },
            if (o.isNull("later_target")) null else o.getInt("later_target"),
        )

        /** The saved answer with [meal] as it is now. */
        fun with(o: JSONObject, meal: Meal): JSONObject = without(o, meal.id).apply { getJSONArray("meals").put(meal.toJson()) }

        fun without(o: JSONObject, id: String): JSONObject = o.each("meals") { it.takeIf { it.getString("id") != id } }
    }
}

/** These meals as the owner changed them; those they deleted are gone. */
fun List<Meal>.corrected(waiting: List<Correction>): List<Meal> {
    val changed = waiting.associateBy { it.id }
    return mapNotNull { meal -> changed[meal.id].let { if (it == null) meal else it.applyTo(meal) } }
}

/**
 * A meal in the day's list: [saved] is the one the server has, [waiting] the one still on the phone; one on its way can be both. [kcal] is null while
 * nobody knows.
 */
data class ListedMeal(val id: String, val time: OffsetDateTime, val name: String, val kcal: Int?, val saved: Meal? = null, val waiting: PendingMeal? = null) {
    /** The meal to correct; null for one without calories yet, which it needs first. */
    val toCorrect: Meal? get() = saved ?: waiting?.takeIf { it.kcal != null }?.asMeal()
}

/**
 * One day's meals, oldest first, with those that still wait to be sent, and its budget, which the phone adds up itself against the last target it
 * got. So it is the same with and without a connection.
 */
data class DayOfMeals(val meals: List<ListedMeal>, val budget: Budget) {
    companion object {
        /**
         * [date] in [zone], which is where the phone is now. The day's own target holds only on that day in that zone. Otherwise [today]'s is the
         * profile's, and an earlier day has none.
         */
        fun of(server: SavedMeals?, waiting: List<PendingMeal>, date: LocalDate, today: LocalDate, zone: ZoneId): DayOfMeals {
            val pending = waiting.associateBy { it.id }
            val saved = server?.meals.orEmpty().map { meal ->
                // Calories the owner gave while it was on its way count, not the estimate.
                val given = pending[meal.id]?.givenKcal
                ListedMeal(meal.id, meal.time, Labels.meal(meal), given ?: meal.totalKcal, meal, pending[meal.id])
            }
            val there = saved.map { it.id }.toSet()
            val meals = (saved + waiting.filter { it.id !in there }.map { ListedMeal(it.id, it.time, it.caption ?: PHOTO, it.kcal, waiting = it) })
                .filter { it.time.atZoneSameInstant(zone).toLocalDate() == date }.sortedBy { it.time.toInstant() }
            val eaten = meals.sumOf { it.kcal ?: 0 }
            val own = server?.budgets?.get(date)?.takeIf { server.zone == zone.id }
            val target = if (own != null) own.target else server?.laterTarget?.takeIf { date == today }
            return DayOfMeals(meals, Budget(eaten, target, target?.minus(eaten), own?.basis, own?.burn))
        }

        /** What a photo without words is called, also by the server (`PHOTO`). */
        const val PHOTO = "Photo"

        /** After so long without calories Home says that a meal isn't counted. */
        val ASK_AFTER: Duration = Duration.ofHours(2)

        /** Today's meals that have waited for their calories for that long, oldest first. */
        fun uncounted(waiting: List<PendingMeal>, now: Instant, zone: ZoneId): List<PendingMeal> = waiting.filter {
            it.kcal == null && !now.isBefore((it.added ?: it.time.toInstant()).plus(ASK_AFTER)) &&
                it.time.atZoneSameInstant(zone).toLocalDate() == now.atZone(zone).toLocalDate()
        }
    }
}
