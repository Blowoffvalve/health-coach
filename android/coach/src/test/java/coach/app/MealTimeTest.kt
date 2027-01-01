package coach.app

import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The day and time of a meal being corrected. */
class MealTimeTest {
    private val chicago = ZoneId.of("America/Chicago")
    private fun at(day: Int, time: String): ZonedDateTime = OffsetDateTime.parse("2026-12-%02dT$time:00-06:00".format(day)).atZoneSameInstant(chicago)
    private fun meal(day: Int, time: String, opened: ZonedDateTime = at(8, "17:10")) = MealTime(at(day, time).toOffsetDateTime(), opened)

    @Test
    fun `a meal of today or yesterday can move within those days`() {
        val today = meal(8, "13:05")
        assertEquals(listOf(true, false, "13", "05"), listOf(today.canChange, today.isYesterday, today.hour, today.minute))
        assertEquals(at(8, "12:30"), today.typed(false, "12", "30"))
        assertEquals(at(7, "20:00"), today.typed(true, "20", "0"))
        val yesterday = meal(7, "00:00")
        assertEquals(listOf(true, true), listOf(yesterday.canChange, yesterday.isYesterday))
        assertEquals(at(7, "09:15"), yesterday.typed(yesterday.isYesterday, "9", "15"))
    }

    @Test
    fun `an older meal shows its own day and can't move to another by accident`() {
        for (old in listOf(meal(4, "13:15"), meal(6, "23:59"))) {
            assertEquals(listOf(false, false), listOf(old.canChange, old.isYesterday))
            assertNull(old.typed(yesterday = true, "14", "15"))
            assertNull(old.typed(yesterday = false, "14", "15"))
        }
        assertEquals("Friday 4 December, 1:15 pm", meal(4, "13:15").shown)
    }

    @Test
    fun `the day is the one where the phone is`() {
        // 9 pm on the 6th in Chicago is the 7th in Lagos.
        val lagos = at(8, "10:00").withZoneSameInstant(ZoneId.of("Africa/Lagos"))
        assertEquals(true, meal(6, "21:00", opened = lagos).isYesterday)
        assertEquals(false, meal(6, "21:00").canChange)
    }

    @Test
    fun `a time the server would refuse is caught first`() {
        val now = at(8, "17:10")
        assertEquals("Enter the time as hours (0–23) and minutes.", MealTime.problem(meal(8, "13:05").typed(false, "24", "00"), now))
        assertEquals("That's later than now.", MealTime.problem(at(8, "17:12"), now))
        assertNull(MealTime.problem(at(7, "00:00"), now))
        assertEquals("open past midnight", "Enter a time today or yesterday.", MealTime.problem(at(7, "20:00"), at(9, "00:01")))
    }
}
