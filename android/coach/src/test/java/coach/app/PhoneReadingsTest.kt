package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.response.ReadRecordsResponse
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.units.BloodGlucose
import java.io.File
import java.time.Clock
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.test.runTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneReadingsTest {
    private val types = setOf(SampleType.STEPS, SampleType.SLEEP, SampleType.BLOOD_GLUCOSE)
    private val allowed = types.map { it.permission }.toSet()

    /** Health Connect as it answers a long read: a few records at a time. */
    private class Paged(private val fake: FakeHealthConnectClient, private val broken: Set<SampleType> = emptySet()) : HealthConnectClient by fake {
        var pages = 0

        override suspend fun <T : Record> readRecords(request: ReadRecordsRequest<T>): ReadRecordsResponse<T> {
            if (broken.any { it.record == request.recordType }) throw IllegalStateException("Health Connect is busy")
            pages++
            return fake.readRecords(ReadRecordsRequest(request.recordType, request.timeRangeFilter, request.dataOriginFilter, request.ascendingOrder,
                pageSize = 2, pageToken = request.pageToken))
        }
    }

    private fun JSONObject.at(field: String) = Instant.parse(getString(field))
    private fun JSONObject.offset(field: String) = ZoneOffset.ofTotalSeconds(getInt(field))

    private fun record(o: JSONObject): Record {
        val metadata = Metadata.autoRecorded(Device(type = Device.TYPE_WATCH))
        return when (o.getString("type")) {
            "steps" -> StepsRecord(o.at("start"), o.offset("start_offset"), o.at("end"), o.offset("end_offset"), o.getLong("count"), metadata)
            "sleep" -> SleepSessionRecord(o.at("start"), o.offset("start_offset"), o.at("end"), o.offset("end_offset"), metadata)
            else -> BloodGlucoseRecord(o.at("start"), o.offset("start_offset"), metadata, BloodGlucose.milligramsPerDeciliter(o.getDouble("mg_dl")))
        }
    }

    private class Case(val name: String, val clock: Clock, val fake: FakeHealthConnectClient, val home: JSONObject)

    /** The server's tests upload the same records and expect the same, so the two can't drift apart. */
    private suspend fun cases(): List<Case> {
        val cases = JSONArray(File("../../server/tests/fixtures/home.json").readText())
        return (0 until cases.length()).map(cases::getJSONObject).map { case ->
            val clock = Clock.fixed(case.at("now"), ZoneId.of(case.getString("zone")))
            val fake = FakeHealthConnectClient(clock = clock)
            val samples = case.getJSONArray("samples")
            for (sample in (0 until samples.length()).map(samples::getJSONObject)) {
                fake.setPackageName(sample.getString("source"))
                fake.insertRecords(listOf(record(sample)))
            }
            Case(case.getString("name"), clock, fake, case.getJSONObject("home"))
        }
    }

    @Test
    fun `the phone gets the same numbers as the server from the same records`() = runTest {
        for (case in cases()) {
            val phone = PhoneReadings.read(Paged(case.fake), types, allowed, case.clock)
            assertEquals(case.name, case.home.getLong("steps"), phone.steps)
            assertEquals(case.name, Found(if (case.home.isNull("sleep_minutes")) null else case.home.getInt("sleep_minutes")), phone.sleep)
            assertEquals(case.name, Found(case.home.optJSONObject("glucose")?.let { Glucose(it.getDouble("mg_dl"), it.at("time"), it.getString("source")) }), phone.glucose)
        }
    }

    @Test
    fun `every page is read`() = runTest {
        val case = cases().first()
        val client = Paged(case.fake)
        PhoneReadings.read(client, setOf(SampleType.STEPS), allowed, case.clock)
        assertTrue("${client.pages} pages", client.pages > 1)
    }

    @Test
    fun `what isn't allowed, asked for or answered is left to the server, and the rest shows`() = runTest {
        val case = cases().first()
        val noSteps = PhoneReadings.read(Paged(case.fake), types, allowed - SampleType.STEPS.permission, case.clock)
        assertNull(noSteps.steps)
        assertEquals(Found(434), noSteps.sleep)
        assertNull(PhoneReadings.read(Paged(case.fake), types - SampleType.SLEEP, allowed, case.clock).sleep)
        val broken = PhoneReadings.read(Paged(case.fake, broken = setOf(SampleType.BLOOD_GLUCOSE)), types, allowed, case.clock)
        assertNull(broken.glucose)
        assertEquals(2040L, broken.steps)
    }

    @Test
    fun `leaving Home stops the reading`() = runTest {
        val case = cases().first()
        val stopped = object : HealthConnectClient by case.fake {
            override suspend fun <T : Record> readRecords(request: ReadRecordsRequest<T>): ReadRecordsResponse<T> = throw CancellationException("left")
        }
        assertTrue(runCatching { PhoneReadings.read(stopped, types, allowed, case.clock) }.exceptionOrNull() is CancellationException)
    }

    private val day = LocalDate.of(2026, 12, 8)
    private val old = Glucose(104.0, Instant.parse("2026-12-08T12:00:00Z"), "com.abbott.lingo.wellness")
    private val new = Glucose(112.0, Instant.parse("2026-12-08T15:00:00Z"), "com.abbott.lingo.wellness")
    private fun server(steps: Long, glucose: Glucose?) = Today(day.toString(), steps, glucose, Budget(0, null, null), null, hasWatch = false)

    @Test
    fun `a reading and steps that weren't uploaded show, and the server's only where the phone can't read`() {
        val phone = PhoneReadings(day, steps = 500, glucose = Found(new))
        assertEquals(new, phone.glucose(null))
        assertEquals(new, phone.glucose(server(300, old)))
        assertEquals(500L, phone.steps(server(300, old)))
        assertNull(PhoneReadings(day, glucose = Found(null)).glucose(server(300, old)))
        assertEquals(old, PhoneReadings(day).glucose(server(300, old)))
        assertEquals(300L, PhoneReadings(day).steps(server(300, old)))
        assertNull(PhoneReadings(day).steps(null))
    }

    @Test
    fun `after midnight the server's steps from yesterday aren't today's`() {
        assertNull(PhoneReadings(day.plusDays(1)).steps(server(300, old)))
        assertEquals(0L, PhoneReadings(day.plusDays(1), steps = 0).steps(server(300, old)))
    }
}
