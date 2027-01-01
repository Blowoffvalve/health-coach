package coach.app

import java.time.Duration
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class LabelsTest {
    private val now = Instant.parse("2026-12-08T18:00:00Z")
    private fun before(d: Duration) = now.minus(d)

    @Test
    fun `a meal goes by its caption until its estimate is corrected, then by its dishes`() {
        val meal = Meal("m", java.time.OffsetDateTime.parse("2026-12-08T12:10:00-06:00"), "egusi", listOf(MealItem("efo riro", 500), MealItem("eba", 400)), 900)
        assertEquals("egusi", Labels.meal(meal))
        assertEquals("efo riro, eba", Labels.meal(meal.copy(caption = null)))
        assertEquals("efo riro, eba", Labels.meal(meal.copy(notes = listOf("it's efo riro"))))
    }

    @Test
    fun `glucose at Lingo's 200 ceiling reads as 200 or higher`() {
        assertEquals("200 or higher", Labels.glucose(200.0))
        assertEquals("200 or higher", Labels.glucose(199.6)) // mmol/L round trip inside Health Connect
        assertEquals("199", Labels.glucose(199.2))
        assertEquals("104", Labels.glucose(104.4))
    }

    @Test
    fun `glucose is labelled with how old it is`() {
        assertEquals("as of 3 h ago", Labels.glucoseAge(before(Duration.ofMinutes(195)), now))
        assertEquals("as of 40 min ago", Labels.glucoseAge(before(Duration.ofMinutes(40)), now))
        assertEquals("as of just now", Labels.glucoseAge(before(Duration.ofSeconds(20)), now))
        assertEquals("as of 2 days ago", Labels.glucoseAge(before(Duration.ofHours(50)), now))
    }

    @Test
    fun `a time slightly ahead of the phone clock reads as just now`() {
        assertEquals("just now", Labels.ago(now.plusSeconds(30), now))
    }

    @Test
    fun `known source apps get their names`() {
        assertEquals("Fitbit", Labels.source("com.google.android.apps.fitness"))
        assertEquals("Lingo", Labels.source("com.abbott.lingo.wellness"))
        assertEquals("Phone", Labels.source("com.android.healthconnect.phone.jb26d91d698583ccea0e6db4099ae5628"))
        assertEquals("com.example.other", Labels.source("com.example.other"))
    }

    @Test
    fun `the budget says whether its target comes from Fitbit or the profile`() {
        assertEquals("Target from your measured calories: about 2,413 kcal burned by the end of today",
            Labels.budgetBasis(Budget(0, 1913, 1913, basis = "fitbit", burn = 2413), hasWatch = true))
        assertEquals("Target from your profile's estimate of 2,226 kcal a day: none measured recently",
            Labels.budgetBasis(Budget(0, 1726, 1726, basis = "profile", burn = 2226), hasWatch = true))
        assertEquals("Target from your profile's estimate of 2,226 kcal a day",
            Labels.budgetBasis(Budget(0, 1726, 1726, basis = "profile", burn = 2226), hasWatch = false))
        assertEquals(null, Labels.budgetBasis(Budget(0, null, null), hasWatch = true))
    }

    @Test
    fun `meal times say whether they are learned, from what, and how far learning has got`() {
        val noon = java.time.LocalTime.NOON
        val own = MealWindow("lunch", noon, noon.plusHours(2))
        val learned = own.copy(learned = true)
        fun says(window: MealWindow, historyDays: Int, eatenDays: Int = historyDays) =
            Labels.mealTimes(MealTimes(listOf(own), listOf(window), historyDays, eatenDays))
        assertEquals("Learned from the meals you logged on 20 days in the last 4 weeks.", says(learned, 20))
        assertEquals("Learned from the meals you logged and the rises in your glucose, on 18 days in the last 4 weeks.",
            says(learned.copy(fromGlucose = true), 5, 18))
        assertEquals("Meals logged on 3 of the 14 days the coach needs (in 4 weeks) to learn when you eat.", says(own, 3))
        assertEquals("Meals logged, or seen as a rise in your glucose, on 9 of the 14 days the coach needs (in 4 weeks) " +
            "to learn when you eat.", says(own, 3, 9))
        // 14 days of meals, but every meal rarely logged: nothing learned, nothing left to wait for.
        assertEquals("Meals logged on 14 days in the last 4 weeks, none often enough at one time to learn from yet.",
            says(own, 14))
    }

    @Test
    fun `a meal window reads with when it asks and where it came from`() {
        val at = { t: String -> java.time.LocalTime.parse(t) }
        assertEquals(
            "Lunch: 11:35–13:35, asks at 13:05 (learned)",
            Labels.mealWindow(MealWindow("lunch", at("11:35"), at("13:35"), learned = true, ask = at("13:05"))),
        )
        assertEquals(
            "Snack: 15:00–16:00 (learned, partly from your glucose)",
            Labels.mealWindow(MealWindow("snack", at("15:00"), at("16:00"), learned = true, fromGlucose = true)),
        )
        assertEquals(
            "Dinner: 18:00–20:00, asks at 19:00 (your time)",
            Labels.mealWindow(MealWindow("Dinner", at("18:00"), at("20:00"), ask = at("19:00"))),
        )
    }

    @Test
    fun `a weight says where it came from, never as a package name`() {
        assertEquals("typed in", Labels.weightFrom(null))
        assertEquals("from Withings", Labels.weightFrom("com.withings.wiscale2"))
        assertEquals("from another app", Labels.weightFrom("com.example.scale"))
    }

    @Test
    fun `a total set by hand is shown next to what the items add up to`() {
        val meal = Meal("m", java.time.OffsetDateTime.parse("2026-12-08T13:15:00-06:00"), null, listOf(MealItem("Jollof rice", 520), MealItem("Chicken", 210)), 730)
        assertEquals(null, Labels.totalByHand(meal))
        assertEquals("You set the total to 700 kcal. The items add up to 730 kcal. If you change an item, the total becomes their sum.",
            Labels.totalByHand(meal.copy(totalKcal = 700)))
    }
}
