package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.BloodPressureRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeartRateVariabilityRmssdRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.response.ChangesResponse
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.units.BloodGlucose
import androidx.health.connect.client.units.Energy
import androidx.health.connect.client.units.Mass
import androidx.health.connect.client.units.Percentage
import androidx.health.connect.client.units.Pressure
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class HealthSyncTest {
    private val now = Instant.parse("2026-12-08T18:00:00Z")
    private val fitbit = "com.google.android.apps.fitness"
    private val chicago = ZoneOffset.ofHours(-6)
    private val lagos = ZoneOffset.ofHours(1)
    private val fake = FakeHealthConnectClient(packageName = fitbit, clock = Clock.fixed(now, ZoneOffset.UTC))

    /** The fake lists changes in the order they happened. A phone lists every record written, then every deletion. */
    private val client = object : HealthConnectClient by fake {
        override suspend fun getChanges(changesToken: String): ChangesResponse {
            val real = fake.getChanges(changesToken)
            return ChangesResponse(real.changes.sortedBy { it is DeletionChange }, real.nextChangesToken, real.hasMore, real.changesTokenExpired)
        }
    }
    private val tokens = InMemoryTokenStore()
    private val uploads = mutableListOf<SampleBatch>()
    private fun sync(types: Set<SampleType> = SampleType.entries.toSet(), upload: suspend (SampleBatch) -> Unit = { uploads += it }) =
        HealthSync(client, tokens, types, Clock.fixed(now, ZoneOffset.UTC), upload)

    private val meta get() = Metadata.autoRecorded(Device(type = Device.TYPE_WATCH))
    private fun t(s: String) = Instant.parse(s)

    private fun steps(start: String, count: Long, minutes: Long = 15, offset: ZoneOffset = chicago) =
        StepsRecord(
            startTime = t(start), startZoneOffset = offset,
            endTime = t(start).plusSeconds(minutes * 60), endZoneOffset = offset,
            count = count, metadata = meta,
        )

    private fun heartRate(start: String, readings: Int) = HeartRateRecord(
        startTime = t(start), startZoneOffset = chicago,
        endTime = t(start).plusSeconds(readings.toLong()), endZoneOffset = chicago,
        samples = (0 until readings).map { HeartRateRecord.Sample(t(start).plusSeconds(it.toLong()), 60L + it % 40) },
        metadata = meta,
    )

    private fun glucose(at: String, mgDl: Double, offset: ZoneOffset = chicago) = BloodGlucoseRecord(
        time = t(at), zoneOffset = offset, level = BloodGlucose.milligramsPerDeciliter(mgDl), metadata = meta,
    )

    private fun weight(at: String, mass: Mass, metadata: Metadata = meta) = WeightRecord(t(at), chicago, mass, metadata)

    /** One synthetic record of each type. */
    private fun oneOfEach() = listOf(
        steps("2026-12-08T14:00:00Z", 1200),
        HeartRateRecord(
            t("2026-12-08T14:00:00Z"), chicago, t("2026-12-08T14:05:00Z"), chicago,
            listOf(HeartRateRecord.Sample(t("2026-12-08T14:00:00Z"), 72), HeartRateRecord.Sample(t("2026-12-08T14:05:00Z"), 80)),
            meta,
        ),
        RestingHeartRateRecord(t("2026-12-08T06:00:00Z"), chicago, 61, meta),
        HeartRateVariabilityRmssdRecord(t("2026-12-08T10:00:00Z"), chicago, 32.5, meta),
        SleepSessionRecord(
            startTime = t("2026-12-08T05:00:00Z"), startZoneOffset = chicago,
            endTime = t("2026-12-08T12:30:00Z"), endZoneOffset = chicago, metadata = meta,
            stages = listOf(
                SleepSessionRecord.Stage(t("2026-12-08T05:00:00Z"), t("2026-12-08T05:20:00Z"), SleepSessionRecord.STAGE_TYPE_LIGHT),
                SleepSessionRecord.Stage(t("2026-12-08T05:20:00Z"), t("2026-12-08T06:00:00Z"), SleepSessionRecord.STAGE_TYPE_DEEP),
            ),
        ),
        ExerciseSessionRecord(
            startTime = t("2026-12-08T16:00:00Z"), startZoneOffset = chicago,
            endTime = t("2026-12-08T16:30:00Z"), endZoneOffset = chicago, metadata = meta,
            exerciseType = ExerciseSessionRecord.EXERCISE_TYPE_WALKING,
        ),
        TotalCaloriesBurnedRecord(
            t("2026-12-08T14:00:00Z"), chicago, t("2026-12-08T15:00:00Z"), chicago, Energy.kilocalories(95.5), meta,
        ),
        glucose("2026-12-08T13:55:00Z", 200.0),
        BloodPressureRecord(
            time = t("2026-12-08T13:10:00Z"), zoneOffset = chicago, metadata = meta,
            systolic = Pressure.millimetersOfMercury(138.0), diastolic = Pressure.millimetersOfMercury(84.0),
        ),
        weight("2026-12-08T13:05:00Z", Mass.pounds(177.2)),
        OxygenSaturationRecord(t("2026-12-08T09:00:00Z"), chicago, Percentage(96.0), meta),
    )

    private val uploaded get() = uploads.flatMap { it.samples }

    @Test
    fun `first sync uploads every type with its source, times, offsets and value`() = runTest {
        val ids = client.insertRecords(oneOfEach()).recordIdsList

        sync().run()

        fun expect(i: Int, type: SampleType, start: String, end: String?, vararg fields: Pair<String, Any>) = HealthSample(
            ids[i], type, fitbit, "watch", t(start), end?.let(::t), -21600, if (end == null) null else -21600, linkedMapOf(*fields),
        )
        val expected = listOf(
            expect(0, SampleType.STEPS, "2026-12-08T14:00:00Z", "2026-12-08T14:15:00Z", "count" to 1200L),
            expect(1, SampleType.HEART_RATE, "2026-12-08T14:00:00Z", "2026-12-08T14:05:00Z", "series" to listOf(
                linkedMapOf("time" to t("2026-12-08T14:00:00Z"), "bpm" to 72L),
                linkedMapOf("time" to t("2026-12-08T14:05:00Z"), "bpm" to 80L),
            )),
            expect(2, SampleType.RESTING_HEART_RATE, "2026-12-08T06:00:00Z", null, "bpm" to 61L),
            expect(3, SampleType.HRV, "2026-12-08T10:00:00Z", null, "rmssd_ms" to 32.5),
            expect(4, SampleType.SLEEP, "2026-12-08T05:00:00Z", "2026-12-08T12:30:00Z", "stages" to listOf(
                linkedMapOf("start" to t("2026-12-08T05:00:00Z"), "end" to t("2026-12-08T05:20:00Z"), "stage" to "light"),
                linkedMapOf("start" to t("2026-12-08T05:20:00Z"), "end" to t("2026-12-08T06:00:00Z"), "stage" to "deep"),
            )),
            expect(5, SampleType.EXERCISE, "2026-12-08T16:00:00Z", "2026-12-08T16:30:00Z", "exercise_type" to ExerciseSessionRecord.EXERCISE_TYPE_WALKING),
            expect(6, SampleType.CALORIES_BURNED, "2026-12-08T14:00:00Z", "2026-12-08T15:00:00Z", "kcal" to 95.5),
            expect(7, SampleType.BLOOD_GLUCOSE, "2026-12-08T13:55:00Z", null, "mg_dl" to 200.0),
            expect(8, SampleType.BLOOD_PRESSURE, "2026-12-08T13:10:00Z", null, "systolic" to 138.0, "diastolic" to 84.0),
            expect(9, SampleType.WEIGHT, "2026-12-08T13:05:00Z", null, "kg" to 80.377),
            expect(10, SampleType.SPO2, "2026-12-08T09:00:00Z", null, "percent" to 96.0),
        )
        assertEquals(expected, uploaded.sortedBy { it.type.ordinal }.map { it.copy(written = null) })
        assertTrue(uploaded.all { it.written != null })
    }

    @Test
    fun `a record says what measured it, and unknown when Health Connect doesn't`() {
        fun said(metadata: Metadata) = StepsRecord(t("2026-12-08T14:00:00Z"), chicago, t("2026-12-08T14:15:00Z"), chicago, 10, metadata).toSample()!!.device
        fun by(type: Int) = said(Metadata.autoRecorded(Device(type = type)))
        assertEquals(listOf("watch", "band", "phone", "scale"),
            listOf(Device.TYPE_WATCH, Device.TYPE_FITNESS_BAND, Device.TYPE_PHONE, Device.TYPE_SCALE).map(::by))
        assertEquals(listOf("unknown", "unknown"), listOf(Device.TYPE_UNKNOWN, Device.TYPE_RING).map(::by))
        assertEquals("unknown", said(Metadata.manualEntry()))
    }

    @Test
    fun `first sync sends only the last two weeks`() = runTest {
        client.insertRecords(listOf(
            steps("2026-12-02T14:00:00Z", 300),
            steps("2026-11-20T14:00:00Z", 999), // older than two weeks: not sent
            glucose("2026-11-20T14:00:00Z", 99.0),
        ))

        sync().run()

        assertEquals(listOf(300L), uploaded.map { it.fields["count"] })
    }

    @Test
    fun `history asked for again reaches as far back as it was asked, once`() = runTest {
        val old = steps("2026-11-15T10:00:00Z", 100)
        client.insertRecords(listOf(old, steps("2026-12-07T10:00:00Z", 200)))
        sync().run()
        assertEquals(1, uploads.sumOf { it.samples.size })
        uploads.clear()
        tokens.sendAgain(t("2026-11-14T00:00:00Z"), now)
        sync().run()
        assertEquals(2, uploads.sumOf { it.samples.size })
        assertEquals(null, tokens.backfillFrom)
    }

    @Test
    fun `history asked for again never reaches past what Health Connect lets an app read, and a late one still sends two weeks`() {
        tokens.sendAgain(t("2026-10-01T00:00:00Z"), now)
        assertEquals(now.minus(HealthSync.FURTHEST), tokens.backfillFrom)
    }

    @Test
    fun `samples from two time zones each keep their own offset`() = runTest {
        client.insertRecords(listOf(
            glucose("2026-12-06T14:00:00Z", 95.0, offset = chicago),
            glucose("2026-12-08T09:00:00Z", 120.0, offset = lagos),
            steps("2026-12-08T09:30:00Z", 500, offset = lagos),
        ))

        sync().run()

        assertEquals(
            setOf(
                Triple(SampleType.BLOOD_GLUCOSE, t("2026-12-06T14:00:00Z"), -21600),
                Triple(SampleType.BLOOD_GLUCOSE, t("2026-12-08T09:00:00Z"), 3600),
                Triple(SampleType.STEPS, t("2026-12-08T09:30:00Z"), 3600),
            ),
            uploaded.map { Triple(it.type, it.start, it.startOffsetSeconds) }.toSet(),
        )
        assertEquals(listOf(3600), uploaded.filter { it.type == SampleType.STEPS }.map { it.endOffsetSeconds })
    }

    @Test
    fun `each sample carries its Health Connect record id, so the server can drop repeats`() = runTest {
        val ids = client.insertRecords(oneOfEach()).recordIdsList
        sync().run()
        assertEquals(ids.toSet(), uploaded.map { it.id }.toSet())
        assertTrue(ids.all { it.isNotEmpty() })
    }

    @Test
    fun `glucose read back from Health Connect's mmol storage is rounded to tenths`() = runTest {
        client.insertRecords(listOf(glucose("2026-12-08T13:55:00Z", 11.1 * 18.0182)))
        sync().run()
        assertEquals(listOf(200.0), uploaded.map { it.fields["mg_dl"] })
    }

    @Test
    fun `only the allowed types are read`() = runTest {
        client.insertRecords(oneOfEach())
        sync(types = setOf(SampleType.STEPS, SampleType.BLOOD_GLUCOSE)).run()
        assertEquals(setOf(SampleType.STEPS, SampleType.BLOOD_GLUCOSE), uploaded.map { it.type }.toSet())
    }

    @Test
    fun `allowing more types re-sends the last week so the new types arrive`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200), glucose("2026-12-08T13:55:00Z", 104.0)))
        sync(types = setOf(SampleType.STEPS)).run()
        assertEquals(listOf(SampleType.STEPS), uploaded.map { it.type })
        uploads.clear()

        sync().run()

        assertEquals(setOf(SampleType.STEPS, SampleType.BLOOD_GLUCOSE), uploaded.map { it.type }.toSet())
    }

    @Test
    fun `a phone that hasn't allowed weight and SpO2 still sends everything else`() = runTest {
        client.insertRecords(oneOfEach())
        val allowed = SampleType.entries.toSet() - SampleType.WEIGHT - SampleType.SPO2
        sync(types = allowed).run()
        assertEquals(allowed, uploaded.map { it.type }.toSet())
    }

    @Test
    fun `a weight corrected in Health Connect is sent again under its id`() = runTest {
        val scale = Metadata.autoRecorded(Device(type = Device.TYPE_SCALE), clientRecordId = "monday")
        val id = client.insertRecords(listOf(weight("2026-12-08T13:05:00Z", Mass.kilograms(80.0), scale))).recordIdsList.single()
        sync().run()
        uploads.clear()

        client.insertRecords(listOf(weight("2026-12-08T13:05:00Z", Mass.kilograms(79.0), scale)))
        sync().run()

        assertEquals(listOf(id to 79.0), uploaded.map { it.id to it.fields["kg"] })
    }

    @Test
    fun `a token saved by the steps-only app is replaced by a full backfill`() = runTest {
        client.insertRecords(listOf(glucose("2026-12-08T13:55:00Z", 104.0)))
        sync(types = setOf(SampleType.STEPS)).run()
        sync().run()

        assertEquals(listOf(104.0), uploaded.map { it.fields["mg_dl"] })
    }

    @Test
    fun `an app updated to the fix for lost nights sends its history again, once`() = runTest {
        client.insertRecords(listOf(steps("2026-12-01T14:00:00Z", 1200)))
        sync().run()
        // As the app before the fix saved it: the same types, no number in front.
        tokens.changes = tokens.changes!!.let { it.copy(types = it.types.substringAfter(':')) }
        uploads.clear()

        repeat(2) { sync().run() }

        assertEquals(listOf(1200L), uploaded.map { it.fields["count"] })
    }

    @Test
    fun `later syncs send only what changed since the last one`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync().run()
        uploads.clear()

        val newIds = client.insertRecords(listOf(
            steps("2026-12-08T15:00:00Z", 400), glucose("2026-12-08T14:30:00Z", 130.0),
        )).recordIdsList
        sync().run()
        assertEquals(newIds.toSet(), uploaded.map { it.id }.toSet())
    }

    // Kept apart from the test above: after an empty page, connect-testing alpha04 moves the next token
    // 1000 changes ahead, so changes written after it would be missed. Real Health Connect doesn't.
    @Test
    fun `a sync with nothing new uploads nothing`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync().run()
        uploads.clear()

        sync().run()

        assertEquals(emptyList<SampleBatch>(), uploads)
    }

    @Test
    fun `records deleted in Health Connect are sent as deletions`() = runTest {
        val id = client.insertRecords(listOf(glucose("2026-12-08T13:55:00Z", 104.0))).recordIdsList.single()
        sync().run()
        uploads.clear()

        client.deleteRecords(BloodGlucoseRecord::class, recordIdsList = listOf(id), clientRecordIdsList = emptyList())
        sync().run()

        assertEquals(listOf(id), uploads.flatMap { it.deleted })
    }

    @Test
    fun `a sleep session Fitbit deletes and writes again is sent, not deleted`() = runTest {
        // Fitbit rewrites a night hours later under the same client record id, so Health Connect keeps its record id:
        // one page of changes holds the session's upsertion and its deletion. It exists now, so it must arrive.
        fun night(end: String) = SleepSessionRecord(
            startTime = t("2026-12-08T05:00:00Z"), startZoneOffset = chicago, endTime = t(end), endZoneOffset = chicago,
            metadata = Metadata.autoRecorded(Device(type = Device.TYPE_WATCH), clientRecordId = "night-2026-12-08"),
        )
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync().run()
        uploads.clear()

        val first = client.insertRecords(listOf(night("2026-12-08T11:00:00Z"))).recordIdsList.single()
        client.deleteRecords(SleepSessionRecord::class, recordIdsList = emptyList(), clientRecordIdsList = listOf("night-2026-12-08"))
        val again = client.insertRecords(listOf(night("2026-12-08T12:30:00Z"))).recordIdsList.single()
        sync().run()

        val sent = uploaded.filter { it.type == SampleType.SLEEP }
        assertEquals(listOf(t("2026-12-08T12:30:00Z")), sent.map { it.end })
        assertTrue("first=$first again=$again deleted=${uploads.flatMap { it.deleted }}",
            sent.single().id !in uploads.flatMap { it.deleted })
    }

    @Test
    fun `a failed upload is retried on the next run`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync().run()
        val newId = client.insertRecords(listOf(steps("2026-12-08T15:00:00Z", 400))).recordIdsList.single()

        runCatching { sync { error("server unreachable") }.run() }
        uploads.clear()
        sync().run()

        assertEquals(listOf(newId), uploaded.map { it.id })
    }

    @Test
    fun `a first sync that fails part way starts over`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        runCatching { sync { error("server unreachable") }.run() }

        sync().run()

        assertEquals(listOf(1200L), uploaded.map { it.fields["count"] })
    }

    @Test
    fun `a first sync stopped part way carries on from the type it reached`() = runTest {
        client.insertRecords(oneOfEach())
        // Android stops the job while SpO2 (the last type) is uploading.
        runCatching { sync { if (it.samples.any { s -> s.type == SampleType.SPO2 }) error("stopped") else uploads += it }.run() }
        assertEquals(10, uploaded.size)
        uploads.clear()

        sync().run()

        assertEquals(listOf(SampleType.SPO2), uploaded.map { it.type })
    }

    @Test
    fun `after a resumed first sync, later changes still arrive`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200), glucose("2026-12-08T13:55:00Z", 104.0)))
        runCatching { sync { if (it.samples.any { s -> s.type == SampleType.BLOOD_GLUCOSE }) error("stopped") else uploads += it }.run() }
        sync().run()
        uploads.clear()

        val newId = client.insertRecords(listOf(glucose("2026-12-08T15:00:00Z", 120.0))).recordIdsList.single()
        sync().run()

        assertEquals(listOf(newId), uploaded.map { it.id })
    }

    @Test
    fun `an expired changes token falls back to re-sending the last two weeks`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync().run()
        fake.expireToken(tokens.changes!!.token)
        uploads.clear()

        sync().run()

        assertEquals(listOf(1200L), uploaded.map { it.fields["count"] })
        sync().run() // and carries on from a fresh token
    }

    @Test
    fun `many changes are followed across pages`() = runTest {
        sync().run()
        fake.pageSizeGetChanges = 2
        client.insertRecords((0 until 5).map { steps("2026-12-08T1${it}:00:00Z", 100L + it) })

        sync().run()

        assertEquals((100L..104L).toList(), uploaded.map { it.fields["count"] as Long }.sorted())
    }

    @Test
    fun `long heart-rate series are split across uploads`() = runTest {
        client.insertRecords(listOf(
            heartRate("2026-12-08T10:00:00Z", 2000),
            heartRate("2026-12-08T11:00:00Z", 2000),
            heartRate("2026-12-08T12:00:00Z", 2000),
        ))

        sync().run()

        assertEquals(listOf(2, 1), uploads.map { it.samples.size })
        assertEquals(6000, uploaded.sumOf { (it.fields["series"] as List<*>).size })
    }

    @Test
    fun `a type is followed once all of its history was sent`() = runTest {
        client.insertRecords(oneOfEach())
        val types = setOf(SampleType.STEPS, SampleType.HRV, SampleType.SLEEP)
        sync(types).run()
        // HRV goes before sleep: until sleep has gone too, the server mustn't take it to be missing.
        assertEquals(
            listOf(emptySet(), setOf(SampleType.STEPS), setOf(SampleType.STEPS, SampleType.HRV)),
            uploads.map { it.follows },
        )

        uploads.clear()
        client.insertRecords(listOf(steps("2026-12-08T15:00:00Z", 10)))
        sync(types).run()
        assertEquals(listOf(types), uploads.map { it.follows })
    }
}
