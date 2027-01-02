package coach.app

import java.time.LocalTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WalkTimesInputTest {
    private fun at(vararg times: String) = times.map(LocalTime::parse)

    @Test
    fun `times as typed are read in order, each once, skipping empty rows`() {
        assertEquals(at("07:30", "12:30", "18:00"), WalkTimesInput.times(listOf("18:00", " 7:30", "", "12:30", "18:00")))
        assertEquals(at(), WalkTimesInput.times(listOf("", " ")))
    }

    @Test
    fun `one time that isn't a time of day refuses them all`() {
        listOf("24:00", "12", "1230", "12:60", "noon").forEach { assertNull(it, WalkTimesInput.times(listOf("08:00", it))) }
    }

    @Test
    fun `what can't be saved says why, and no time at all points to its own button`() {
        assertNull(WalkTimesInput.problem(at("07:30")))
        assertEquals("Times are 24-hour, like 07:30 or 18:00.", WalkTimesInput.problem(null))
        assertEquals("Type a time, or tap “No reminder”.", WalkTimesInput.problem(emptyList()))
    }
}
