package coach.app

import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The phone adds up the day itself: the same with and without a connection. */
class DayOfMealsTest {
    private val chicago = ZoneId.of("America/Chicago")
    private val today = LocalDate.of(2026, 12, 8)
    private fun at(day: Int, time: String) = OffsetDateTime.parse("2026-12-%02dT$time:00-06:00".format(day))
    private fun meal(id: String, time: OffsetDateTime, kcal: Int, name: String = "oats") = Meal(id, time, null, listOf(MealItem(name, kcal)), kcal)
    private fun waits(id: String, time: OffsetDateTime, kcal: Int? = null, caption: String? = null, sameAs: String? = null, added: Instant = time.toInstant()) =
        PendingMeal(id, time, chicago.id, caption, sameAs, kcal = kcal, added = added)

    private val server = SavedMeals("America/Chicago", listOf(meal("late", at(7, "21:00"), 900), meal("b", at(8, "08:10"), 320)),
        mapOf(today to Budget(320, 2000, 1680, "fitbit", 2500), today.minusDays(1) to Budget(900, 2100, 1200, "fitbit", 2600)), laterTarget = 1900)

    private fun day(waiting: List<PendingMeal> = emptyList(), date: LocalDate = today, now: LocalDate = today, zone: ZoneId = chicago, from: SavedMeals? = server) =
        DayOfMeals.of(from, waiting, date, now, zone)

    @Test
    fun `a waiting meal is in the list at its time, and its calories count once they are known`() {
        val photo = waits("p", at(8, "07:00"))
        val again = waits("o", at(8, "12:00"), kcal = 640, caption = "Jollof rice", sameAs = "x")
        val day = day(listOf(photo, again))
        assertEquals(listOf("Photo" to null, "oats" to 320, "Jollof rice" to 640), day.meals.map { it.name to it.kcal })
        assertEquals(Budget(960, 2000, 1040, "fitbit", 2500), day.budget)
    }

    @Test
    fun `a meal that is both waiting and saved is there once, with the calories the owner gave it`() {
        val both = day(listOf(waits("b", at(8, "08:10"))))
        assertEquals(listOf("b" to 320), both.meals.map { it.id to it.kcal })
        assertEquals(500, day(listOf(waits("b", at(8, "08:10"), kcal = 500))).budget.eaten)
        assertEquals("a copy's are the server's", 320, day(listOf(waits("b", at(8, "08:10"), kcal = 500, sameAs = "x"))).budget.eaten)
    }

    @Test
    fun `on a new day the total starts afresh, with the target from the profile`() {
        val tomorrow = today.plusDays(1)
        assertEquals(DayOfMeals(emptyList(), Budget(0, 1900, 1900)), day(date = tomorrow, now = tomorrow))
        // The day before keeps its own.
        assertEquals(Budget(320, 2000, 1680, "fitbit", 2500), day(date = today, now = tomorrow).budget)
        // One the phone knows no target of has none.
        assertEquals(Budget(0, null, null), day(date = tomorrow, now = tomorrow.plusDays(1)).budget)
    }

    @Test
    fun `in another time zone meals fall on that zone's days, and the target of the old one's day no longer holds`() {
        // 9 pm on Monday in Chicago is Tuesday in Lagos.
        val there = day(zone = ZoneId.of("Africa/Lagos"))
        assertEquals(listOf("late", "b"), there.meals.map { it.id })
        assertEquals(Budget(1220, 1900, 680), there.budget)
    }

    @Test
    fun `without anything from the server the waiting meals are still added up`() {
        assertEquals(Budget(640, null, null), day(listOf(waits("o", at(8, "12:00"), kcal = 640)), from = null).budget)
    }

    @Test
    fun `a meal is asked about 2 hours after it was logged, today only, until it has calories`() {
        val photo = waits("p", at(8, "13:15"))
        fun asked(meal: PendingMeal, now: OffsetDateTime) = DayOfMeals.uncounted(listOf(meal), now.toInstant(), chicago).map { it.id }
        assertEquals(emptyList<String>(), asked(photo, at(8, "15:14")))
        assertEquals(listOf("p"), asked(photo, at(8, "15:15")))
        assertEquals(emptyList<String>(), asked(photo.copy(kcal = 500), at(8, "15:15")))
        assertEquals(emptyList<String>(), asked(photo, at(9, "00:01")))
        // A missed meal is logged hours after it was eaten.
        assertEquals(emptyList<String>(), asked(waits("m", at(8, "09:00"), added = at(8, "13:15").toInstant()), at(8, "13:20")))
    }

    @Test
    fun `the saved answer takes a meal as it is now, and lets a deleted one go`() {
        val day = { date: LocalDate, meal: Meal ->
            JSONObject().put("date", "$date").put("zone", "America/Chicago").put("later_target", JSONObject.NULL)
                .put("budget", JSONObject("""{"eaten": 1, "target": null, "remaining": null, "basis": null, "burn": null}""")).put("meals", JSONArray(listOf(meal.toJson())))
        }
        val joined = SavedMeals.join(listOf(day(today, meal("b", at(8, "08:10"), 320)), day(today.minusDays(1), meal("late", at(7, "21:00"), 900))))
        val stored = { JSONObject(joined.toString()) }
        assertNull(SavedMeals.parse(stored()).laterTarget)
        val corrected = meal("b", at(8, "09:00"), 400, "porridge").copy(caption = "breakfast", notes = listOf("it's porridge"), notEaten = listOf(MealItem("milk", 80)))
        assertEquals(setOf(corrected, meal("late", at(7, "21:00"), 900)), SavedMeals.parse(JSONObject(SavedMeals.with(stored(), corrected).toString())).meals.toSet())
        assertEquals(listOf("late"), SavedMeals.parse(SavedMeals.without(stored(), "b")).meals.map { it.id })
    }

    @Test
    fun `a rise is asked about until a meal near it is logged, also one that only waits, and not half a day later`() {
        val rise = Rise(at(8, "12:00"), 95.0, 160.0)
        fun open(vararg meals: OffsetDateTime, now: OffsetDateTime = at(8, "16:00")) = Rise.open(listOf(rise), meals.map { it.toInstant() }, now.toInstant()).size
        assertEquals(1, open())
        assertEquals(0, open(at(8, "12:00")))
        assertEquals(0, open(at(8, "10:30")))
        assertEquals(1, open(at(8, "10:29"), at(8, "12:31")))
        assertEquals(0, open(now = at(9, "00:01")))
    }

    @Test
    fun `a change or deletion that waits shows at once in the list and the total`() {
        val now = at(8, "13:00").toInstant()
        val oats = server.meals.first { it.id == "b" }
        val late = server.meals.first { it.id == "late" }
        fun day(vararg waiting: Correction, date: LocalDate = today) = day(date = date, from = server.corrected(waiting.toList()))
        assertEquals(Budget(500, 2000, 1500, "fitbit", 2500), day(Correction(oats).edited(MealEdit(totalKcal = 500), now, chicago)).budget)
        val moved = Correction(oats).edited(MealEdit(time = at(7, "22:00")), now, chicago)
        assertEquals(emptyList<ListedMeal>(), day(moved).meals)
        assertEquals(listOf("late", "b"), day(moved, date = today.minusDays(1)).meals.map { it.id })
        assertEquals(Budget(0, 2000, 2000, "fitbit", 2500), day(Correction(oats).deleted(now), Correction(late).estimateAgain("rice", now)).budget)
        assertEquals("the old calories count until the new ones come", 320, day(Correction(oats).estimateAgain("it's porridge", now)).budget.eaten)
    }

    @Test
    fun `a waiting meal can be corrected once it has calories`() {
        val day = day(listOf(waits("p", at(8, "07:00")), waits("o", at(8, "12:00"), kcal = 640, caption = "Jollof rice")))
        assertEquals(listOf(null, server.meals.last(), Meal("o", at(8, "12:00"), "Jollof rice", listOf(MealItem("Jollof rice", 640)), 640)), day.meals.map { it.toCorrect })
    }

    @Test
    fun `the budget under a meal just logged follows a change to it, if it was eaten today`() {
        val logged = LoggedMeal(meal("b", at(8, "08:10"), 320), Budget(320, 2000, 1680))
        assertEquals(Budget(100, 2000, 1900), logged.with(meal("b", at(8, "08:10"), 100), today, chicago).budget)
        assertEquals(Budget(320, 2000, 1680), LoggedMeal(meal("b", at(7, "08:10"), 320), logged.budget).with(meal("b", at(7, "08:10"), 100), today, chicago).budget)
    }
}
