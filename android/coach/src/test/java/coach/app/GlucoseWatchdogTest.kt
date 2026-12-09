package coach.app

import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.units.BloodGlucose
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.ZonedDateTime
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GlucoseWatchdogTest {
    private val zone = ZoneId.of("America/New_York")
    private val client = FakeHealthConnectClient(packageName = "com.abbott.lingo.wellness")
    private val state = InMemoryWatchdogState()

    private fun at(day: Int, hour: Int, minute: Int = 0): Instant =
        ZonedDateTime.of(2026, 12, day, hour, minute, 0, 0, zone).toInstant()

    private fun watchdog(now: Instant) = GlucoseWatchdog(client, state, Clock.fixed(now, zone))

    private suspend fun reading(at: Instant) {
        client.insertRecords(listOf(BloodGlucoseRecord(
            time = at, zoneOffset = ZoneOffset.ofHours(-5), level = BloodGlucose.milligramsPerDeciliter(100.0),
            metadata = Metadata.autoRecorded(Device(type = Device.TYPE_UNKNOWN)),
        )))
    }

    @Test
    fun `readings held back by Lingo's usual three hours are not a stall`() = runTest {
        reading(at(9, 9, 0))
        assertFalse(watchdog(at(9, 12, 10)).shouldAlert())
    }

    @Test
    fun `a reading over four hours old raises one alert per stall`() = runTest {
        reading(at(9, 6, 45))
        assertTrue(watchdog(at(9, 11, 0)).shouldAlert())
        assertFalse(watchdog(at(9, 11, 15)).shouldAlert())
        assertFalse(watchdog(at(9, 18, 0)).shouldAlert())
    }

    @Test
    fun `a stall at night waits until seven`() = runTest {
        reading(at(9, 22, 0))
        assertFalse(watchdog(at(10, 3, 0)).shouldAlert())
        assertFalse(watchdog(at(10, 6, 45)).shouldAlert())
        assertTrue(watchdog(at(10, 7, 0)).shouldAlert())
    }

    @Test
    fun `after glucose flows again a new stall alerts again`() = runTest {
        reading(at(9, 6, 45))
        assertTrue(watchdog(at(9, 11, 0)).shouldAlert())
        reading(at(9, 9, 0)) // Lingo opened: backlog written
        assertFalse(watchdog(at(9, 12, 0)).shouldAlert())
        assertTrue(watchdog(at(9, 13, 30)).shouldAlert())
    }

    @Test
    fun `no glucose in the last day alerts once`() = runTest {
        reading(at(7, 8, 0))
        assertTrue(watchdog(at(9, 10, 0)).shouldAlert())
        assertFalse(watchdog(at(9, 16, 0)).shouldAlert())
    }

    @Test
    fun `the evening cut-off is ten at night`() = runTest {
        reading(at(9, 16, 0))
        assertTrue(watchdog(at(9, 21, 59)).shouldAlert())
        state.alertedFor = null
        assertFalse(watchdog(at(9, 22, 0)).shouldAlert())
        assertEquals(null, state.alertedFor)
    }
}
