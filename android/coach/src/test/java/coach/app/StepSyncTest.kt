package coach.app

import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.testing.FakeHealthConnectClient
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class StepSyncTest {
    private val now = Instant.parse("2026-12-08T18:00:00Z")
    private val fitbit = "com.google.android.apps.fitness"
    private val chicago = ZoneOffset.ofHours(-6)
    private val client = FakeHealthConnectClient(packageName = fitbit, clock = Clock.fixed(now, ZoneOffset.UTC))
    private val tokens = InMemoryTokenStore()
    private val uploads = mutableListOf<SampleBatch>()
    private val sync = StepSync(client, tokens, Clock.fixed(now, ZoneOffset.UTC)) { uploads += it }

    private fun steps(start: String, count: Long, minutes: Long = 15, offset: ZoneOffset = chicago) =
        StepsRecord(
            startTime = Instant.parse(start), startZoneOffset = offset,
            endTime = Instant.parse(start).plusSeconds(minutes * 60), endZoneOffset = offset,
            count = count, metadata = Metadata.autoRecorded(Device(type = Device.TYPE_WATCH)),
        )

    private val uploaded get() = uploads.flatMap { it.samples }

    @Test
    fun `first sync uploads the last week of steps with source, times and offsets`() = runTest {
        val ids = client.insertRecords(listOf(
            steps("2026-12-08T14:00:00Z", 1200),
            steps("2026-12-02T14:00:00Z", 300),
            steps("2026-11-28T14:00:00Z", 999), // older than a week: not sent
        )).recordIdsList

        sync.run()

        assertEquals(
            listOf(
                StepSample(ids[0], fitbit, Instant.parse("2026-12-08T14:00:00Z"), Instant.parse("2026-12-08T14:15:00Z"), -21600, -21600, 1200),
                StepSample(ids[1], fitbit, Instant.parse("2026-12-02T14:00:00Z"), Instant.parse("2026-12-02T14:15:00Z"), -21600, -21600, 300),
            ),
            uploaded.sortedByDescending { it.start },
        )
    }

    @Test
    fun `later syncs send only what changed since the last one`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync.run()
        uploads.clear()

        val newId = client.insertRecords(listOf(steps("2026-12-08T15:00:00Z", 400))).recordIdsList.single()
        sync.run()
        assertEquals(listOf(newId to 400L), uploaded.map { it.id to it.count })
    }

    // Kept apart from the test above: after an empty page, connect-testing alpha04 moves the next token
    // 1000 changes ahead, so changes written after it would be missed. Real Health Connect doesn't.
    @Test
    fun `a sync with nothing new uploads nothing`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync.run()
        uploads.clear()

        sync.run()

        assertEquals(emptyList<SampleBatch>(), uploads)
    }

    @Test
    fun `records deleted in Health Connect are sent as deletions`() = runTest {
        val id = client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200))).recordIdsList.single()
        sync.run()
        uploads.clear()

        client.deleteRecords(StepsRecord::class, recordIdsList = listOf(id), clientRecordIdsList = emptyList())
        sync.run()

        assertEquals(listOf(id), uploads.flatMap { it.deleted })
    }

    @Test
    fun `a failed upload is retried on the next run`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync.run()
        val newId = client.insertRecords(listOf(steps("2026-12-08T15:00:00Z", 400))).recordIdsList.single()

        val failing = StepSync(client, tokens, Clock.fixed(now, ZoneOffset.UTC)) { error("server unreachable") }
        runCatching { failing.run() }
        uploads.clear()
        sync.run()

        assertEquals(listOf(newId), uploaded.map { it.id })
    }

    @Test
    fun `a first sync that fails part way starts over`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        val failing = StepSync(client, tokens, Clock.fixed(now, ZoneOffset.UTC)) { error("server unreachable") }
        runCatching { failing.run() }

        sync.run()

        assertEquals(listOf(1200L), uploaded.map { it.count })
    }

    @Test
    fun `an expired changes token falls back to re-sending the last week`() = runTest {
        client.insertRecords(listOf(steps("2026-12-08T14:00:00Z", 1200)))
        sync.run()
        client.expireToken(tokens.changesToken!!)
        uploads.clear()

        sync.run()

        assertEquals(listOf(1200L), uploaded.map { it.count })
        sync.run() // and carries on from a fresh token
    }

    @Test
    fun `many changes are followed across pages`() = runTest {
        sync.run()
        client.pageSizeGetChanges = 2
        client.insertRecords((0 until 5).map { steps("2026-12-08T1${it}:00:00Z", 100L + it) })

        sync.run()

        assertEquals((100L..104L).toList(), uploaded.map { it.count }.sorted())
    }
}
