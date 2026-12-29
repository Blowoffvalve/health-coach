package coach.app

import java.time.Instant
import java.time.LocalTime
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FirstUnlockTest {
    private class Memory(override var wakeSetting: LocalTime?, override var reportedUnlock: Instant? = null) : UnlockState

    private fun at(time: String, day: Int = 8) = ZonedDateTime.parse("2026-12-%02dT%s:00-06:00[America/Chicago]".format(day, time))

    @Test
    fun `only the day's first unlock in the morning and after the set wake time are reported`() {
        val unlocks = FirstUnlock(Memory(LocalTime.of(7, 0)))
        val reported = listOf(at("02:10"), at("06:59"), at("07:10"), at("07:30"), at("22:00"), at("06:30", 9), at("07:00", 9))
            .flatMap { unlocks.toReport(it).onEach(unlocks::reported) }
        // Not the one at 02:10, in the night.
        assertEquals(listOf(at("06:59"), at("07:10"), at("06:30", 9), at("07:00", 9)), reported)
    }

    @Test
    fun `a first unlock that couldn't be sent goes with the next, at its own time`() {
        val unlocks = FirstUnlock(Memory(LocalTime.of(7, 0)))
        assertEquals(listOf(at("07:10")), unlocks.toReport(at("07:10")))
        assertEquals(listOf(at("07:10")), unlocks.toReport(at("07:45")))
        // Yesterday's is no use today.
        assertEquals(listOf(at("07:20", 9)), unlocks.toReport(at("07:20", 9)))
    }

    @Test
    fun `a restarted app doesn't report a second one`() {
        val memory = Memory(LocalTime.of(7, 0))
        FirstUnlock(memory).run { reported(toReport(at("07:10")).single()) }
        assertEquals(emptyList<ZonedDateTime>(), FirstUnlock(memory).toReport(at("07:30")))
    }

    @Test
    fun `after a flight west the first unlock after the wake time there is reported too`() {
        val unlocks = FirstUnlock(Memory(LocalTime.of(7, 0)))
        unlocks.reported(unlocks.toReport(at("07:10")).single())
        // 09:30 in Chicago is 07:30 in Los Angeles, where 07:10 was 05:10.
        val west = ZonedDateTime.parse("2026-12-08T07:30:00-08:00[America/Los_Angeles]")
        assertEquals(listOf(west), unlocks.toReport(west))
    }

    @Test
    fun `after the wake time is moved later the first unlock after it is reported too`() {
        val memory = Memory(LocalTime.of(7, 0))
        val unlocks = FirstUnlock(memory)
        unlocks.reported(unlocks.toReport(at("07:10")).single())
        memory.wakeSetting = LocalTime.of(9, 0)
        assertEquals(emptyList<ZonedDateTime>(), unlocks.toReport(at("08:30")))
        assertEquals(listOf(at("09:40")), unlocks.toReport(at("09:40")))
    }

    @Test
    fun `one the server didn't count is dropped, and the wake time asked for again`() {
        val memory = Memory(LocalTime.of(7, 0))
        val unlocks = FirstUnlock(memory)
        unlocks.toReport(at("07:10"))
        unlocks.refused()
        assertNull(memory.wakeSetting)
        memory.wakeSetting = LocalTime.of(8, 0)
        assertEquals(listOf(at("08:20")), unlocks.toReport(at("08:20")))
    }

    @Test
    fun `without a set wake time it goes by 7 am`() {
        val unlocks = FirstUnlock(Memory(null))
        assertEquals(emptyList<ZonedDateTime>(), unlocks.toReport(at("03:30")))
        assertEquals(listOf(at("07:10")), unlocks.toReport(at("07:10")))
    }

    @Test
    fun `one that couldn't be sent waits for the connection, for as long as it is today`() {
        val unlocks = FirstUnlock(Memory(LocalTime.of(7, 0)))
        unlocks.toReport(at("07:10"))
        assertEquals(listOf(at("07:10")), unlocks.unsent(at("08:00")))
        assertEquals(emptyList<ZonedDateTime>(), unlocks.unsent(at("08:00", 9)))
    }

    @Test
    fun `an early one that couldn't be sent goes with the one after the wake time`() {
        val unlocks = FirstUnlock(Memory(LocalTime.of(7, 0)))
        assertEquals(listOf(at("05:20")), unlocks.toReport(at("05:20")))
        assertEquals(listOf(at("05:20"), at("07:10")), unlocks.toReport(at("07:10")))
        unlocks.reported(at("05:20"))
        assertEquals(listOf(at("07:10")), unlocks.toReport(at("07:20")))
    }

    @Test
    fun `the morning begins 3 hours before the wake time, never the day before`() {
        assertEquals(LocalTime.of(4, 0), FirstUnlock.morning(LocalTime.of(7, 0)))
        assertEquals(LocalTime.MIDNIGHT, FirstUnlock.morning(LocalTime.of(1, 30)))
        assertEquals(false, FirstUnlock(Memory(LocalTime.of(7, 0))).mayReport(at("03:59")))
    }
}
