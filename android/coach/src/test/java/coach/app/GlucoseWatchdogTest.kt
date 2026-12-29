package coach.app

import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.units.BloodGlucose
import coach.app.GlucoseWatchdog.Notice
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.ZonedDateTime
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class GlucoseWatchdogTest {
    private val zone = ZoneId.of("America/New_York")

    /** Health Connect stamps each write with this clock's time, as lastModifiedTime. */
    private val writeClock = object : Clock() {
        var now: Instant = at(1, 0)
        override fun instant() = now
        override fun getZone(): ZoneId = zone
        override fun withZone(zone: ZoneId?) = this
    }
    private val client = FakeHealthConnectClient(packageName = "com.abbott.lingo.wellness", clock = writeClock)
    private val state = InMemoryWatchdogState()

    private fun at(day: Int, hour: Int, minute: Int = 0): Instant =
        ZonedDateTime.of(2026, 12, day, hour, minute, 0, 0, zone).toInstant()

    private fun watchdog(now: Instant) = GlucoseWatchdog(client, state, Clock.fixed(now, zone))

    private fun record(time: Instant) = BloodGlucoseRecord(
        time = time, zoneOffset = ZoneOffset.ofHours(-5), level = BloodGlucose.milligramsPerDeciliter(100.0),
        metadata = Metadata.autoRecorded(Device(type = Device.TYPE_UNKNOWN)),
    )

    /** Lingo writes readings every 5 minutes from [from] to [to], inclusive, at [writtenAt]. */
    private suspend fun readings(from: Instant, to: Instant, writtenAt: Instant = to.plus(Duration.ofHours(3))) {
        writeClock.now = writtenAt
        client.insertRecords(generateSequence(from) { it.plus(Duration.ofMinutes(5)) }.takeWhile { it <= to }.map(::record).toList())
    }

    private suspend fun reading(time: Instant) = readings(time, time)

    /** Lingo opened: it rewrites every reading it has, so their lastModifiedTime moves to [at]. */
    private suspend fun lingoRewrites(at: Instant) {
        writeClock.now = at
        val all = client.readRecords(
            androidx.health.connect.client.request.ReadRecordsRequest(
                BloodGlucoseRecord::class,
                androidx.health.connect.client.time.TimeRangeFilter.before(at),
            )
        ).records
        client.updateRecords(all)
    }

    @Test
    fun `readings held back by Lingo's usual three hours are not a stall`() = runTest {
        reading(at(9, 9, 0))
        assertNull(watchdog(at(9, 12, 10)).check())
    }

    @Test
    fun `a reading over four hours old raises one alert per stall`() = runTest {
        reading(at(9, 6, 45))
        assertEquals(Notice.Stalled, watchdog(at(9, 11, 0)).check())
        assertNull(watchdog(at(9, 11, 15)).check())
        assertNull(watchdog(at(9, 18, 0)).check())
    }

    @Test
    fun `a stall at night waits until seven`() = runTest {
        reading(at(9, 22, 0))
        assertNull(watchdog(at(10, 3, 0)).check())
        assertNull(watchdog(at(10, 6, 45)).check())
        assertEquals(Notice.Stalled, watchdog(at(10, 7, 0)).check())
    }

    @Test
    fun `after glucose flows again a new stall alerts again`() = runTest {
        reading(at(9, 6, 45))
        assertEquals(Notice.Stalled, watchdog(at(9, 11, 0)).check())
        readings(at(9, 6, 50), at(9, 9, 0), writtenAt = at(9, 11, 30)) // Lingo opened: backlog written
        assertEquals(Notice.Back(hours = 5, missingHours = 0), watchdog(at(9, 12, 0)).check())
        assertEquals(Notice.Stalled, watchdog(at(9, 13, 30)).check())
    }

    @Test
    fun `no glucose in the last day alerts once`() = runTest {
        reading(at(7, 8, 0))
        assertEquals(Notice.Stalled, watchdog(at(9, 10, 0)).check())
        assertNull(watchdog(at(9, 16, 0)).check())
    }

    @Test
    fun `the evening cut-off is ten at night`() = runTest {
        reading(at(9, 16, 0))
        assertEquals(Notice.Stalled, watchdog(at(9, 21, 59)).check())
        state.stallFrom = null
        state.notifiedAt = null
        assertNull(watchdog(at(9, 22, 0)).check())
        assertNull(state.stallFrom)
    }

    @Test
    fun `a stall that outlasts the look-back window stays the same stall`() = runTest {
        reading(at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check())
        // A day later the last reading has left the one-day window: still the same stall, not a new first alert.
        assertNull(watchdog(at(10, 14, 30)).check())
    }

    @Test
    fun `a stall still going a day after the alert reminds once a day`() = runTest {
        reading(at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check())
        assertNull(watchdog(at(10, 20, 0)).check())
        assertEquals(Notice.StillStalled(hours = 30, lingoRan = false), watchdog(at(10, 20, 15)).check())
        assertNull(watchdog(at(10, 21, 0)).check())
        assertEquals(Notice.StillStalled(hours = 54, lingoRan = false), watchdog(at(11, 20, 15)).check())
    }

    @Test
    fun `after 30 days without a reading the sensor is no longer theirs and the reminders end`() = runTest {
        reading(at(1, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(1, 20, 13)).check())
        val month = at(1, 14, 20).plus(Duration.ofDays(30))
        assertEquals(Notice.StillStalled(hours = 719, lingoRan = false), watchdog(month.minus(Duration.ofHours(1))).check())
        var gone = 0
        assertNull(watchdog(month.plus(Duration.ofHours(24))).check(forget = { gone++ }))
        assertNull(watchdog(month.plus(Duration.ofHours(48))).check(forget = { gone++ }))
        assertEquals(1, gone)
        assertNull(state.stallFrom)
    }

    @Test
    fun `the reminder says when Lingo ran and still had nothing new`() = runTest {
        reading(at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check())
        lingoRewrites(at(9, 21, 46)) // opened from the alert: rewrote what it had, nothing newer
        assertEquals(Notice.StillStalled(hours = 30, lingoRan = true), watchdog(at(10, 20, 15)).check())
    }

    @Test
    fun `reminders respect quiet hours`() = runTest {
        reading(at(9, 16, 0))
        assertEquals(Notice.Stalled, watchdog(at(9, 21, 30)).check())
        assertNull(watchdog(at(10, 21, 15)).check())
        assertNull(watchdog(at(10, 23, 0)).check())
        assertNull(watchdog(at(11, 6, 59)).check())
        assertEquals(Notice.StillStalled(hours = 39, lingoRan = false), watchdog(at(11, 7, 0)).check())
    }

    @Test
    fun `glucose coming back says whether the gap was filled in`() = runTest {
        readings(at(9, 10, 0), at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check())
        // The sensor's history comes through: every reading of the gap arrives.
        readings(at(9, 14, 25), at(10, 9, 0), writtenAt = at(10, 12, 0))
        assertEquals(Notice.Back(hours = 22, missingHours = 0), watchdog(at(10, 12, 15)).check())
    }

    @Test
    fun `glucose coming back reports the hours that never arrived`() = runTest {
        readings(at(9, 10, 0), at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check())
        // Readings resume from 03:00; 14:20 to 03:00 is lost.
        readings(at(10, 3, 0), at(10, 9, 0), writtenAt = at(10, 12, 0))
        assertEquals(Notice.Back(hours = 22, missingHours = 13), watchdog(at(10, 12, 15)).check())
        assertNull(state.stallFrom)
    }

    @Test
    fun `glucose coming back at night takes the alert down at once`() = runTest {
        val shade = Shade(places = 10)
        reading(at(9, 14, 20))
        assertEquals(Notice.Stalled, watchdog(at(9, 20, 13)).check(shade::alert, shade::withdraw))
        readings(at(9, 14, 25), at(9, 23, 0), writtenAt = at(10, 2, 0))
        // Taking it down makes no sound, so it needn't wait for the morning.
        assertEquals(Notice.Back(hours = 12, missingHours = 0), watchdog(at(10, 2, 15)).check(shade::alert, shade::withdraw))
        assertNull(shade.showing)
    }

    @Test
    fun `a stall that clears before anyone was told says nothing`() = runTest {
        reading(at(9, 22, 0))
        assertNull(watchdog(at(10, 3, 0)).check()) // night: not alerted
        readings(at(9, 22, 5), at(10, 3, 30), writtenAt = at(10, 6, 30))
        assertNull(watchdog(at(10, 7, 0)).check())
    }

    @Test
    fun `an alert with no place under the cap is tried again until there is one`() = runTest {
        reading(at(9, 6, 45))
        val asked = mutableListOf<Instant>()
        val full: suspend (Notice, Instant) -> Boolean = { _, from -> asked += from; false }
        assertNull(watchdog(at(9, 11, 0)).check(full))
        assertNull(watchdog(at(9, 11, 15)).check(full))
        assertEquals(listOf(at(9, 6, 45), at(9, 6, 45)), asked)
        assertEquals(Notice.Stalled, watchdog(at(10, 7, 0)).check(alert = { _, _ -> true }))
        assertNull(watchdog(at(10, 7, 15)).check())
    }

    @Test
    fun `the stall alert comes down when glucose flows again, even with the day's cap full`() = runTest {
        val shade = Shade(places = 1)
        reading(at(9, 6, 45))
        assertEquals(Notice.Stalled, watchdog(at(9, 11, 0)).check(shade::alert, shade::withdraw))
        assertEquals(Notice.Stalled, shade.showing)
        readings(at(9, 6, 50), at(9, 12, 0))
        assertEquals(Notice.Back(hours = 9, missingHours = 0), watchdog(at(9, 15, 30)).check(shade::alert, shade::withdraw))
        assertNull(shade.showing)
        assertEquals("taking it down asks for no place", 1, shade.asked)
        // A new stall is watched for at once; with the cap still full it waits for a place.
        assertNull(watchdog(at(9, 16, 5)).check(shade::alert, shade::withdraw))
        assertNull(shade.showing)
        shade.places = 1
        assertEquals(Notice.Stalled, watchdog(at(10, 7, 0)).check(shade::alert, shade::withdraw))
    }

    /** The notification shade, with [places] left under the day's cap. */
    private class Shade(var places: Int) {
        var showing: Notice? = null
        var asked = 0

        suspend fun alert(notice: Notice, stallFrom: Instant): Boolean {
            asked++
            if (places == 0) return false
            places--
            showing = notice
            return true
        }

        fun withdraw(back: Notice.Back) {
            showing = null
        }
    }
}
