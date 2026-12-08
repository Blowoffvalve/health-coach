package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.changes.UpsertionChange
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.request.ChangesTokenRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.Instant

/** One Health Connect steps record as the server stores it. Offsets are the record's own, in seconds from UTC. */
data class StepSample(
    val id: String,
    val source: String,
    val start: Instant,
    val end: Instant,
    val startOffsetSeconds: Int?,
    val endOffsetSeconds: Int?,
    val count: Long,
)

/** One upload: records to store (or replace), and ids of records deleted in Health Connect. */
data class SampleBatch(val samples: List<StepSample>, val deleted: List<String> = emptyList())

/** Where the Health Connect changes token is kept between runs. */
interface TokenStore {
    var changesToken: String?
}

class InMemoryTokenStore(override var changesToken: String? = null) : TokenStore

/**
 * Sends Health Connect steps to the server.
 *
 * The first run (or a run after Health Connect expires the token) uploads the last [BACKFILL] of records,
 * then follows Health Connect's changes API. The token only moves forward after [upload] succeeds, so a
 * failed upload is retried next run; the server ignores records it already has.
 */
class StepSync(
    private val client: HealthConnectClient,
    private val tokens: TokenStore,
    private val clock: Clock = Clock.systemUTC(),
    private val upload: suspend (SampleBatch) -> Unit,
) {
    suspend fun run() {
        val token = tokens.changesToken
        if (token == null) backfill() else followChanges(token)
    }

    private suspend fun backfill() {
        // Take the token first: anything written while we read arrives again as a change, which is harmless.
        val token = client.getChangesToken(ChangesTokenRequest(recordTypes = setOf(StepsRecord::class)))
        val since = clock.instant().minus(BACKFILL)
        var page: String? = null
        do {
            val response = client.readRecords(
                ReadRecordsRequest(StepsRecord::class, TimeRangeFilter.after(since), pageSize = PAGE, pageToken = page)
            )
            if (response.records.isNotEmpty()) upload(SampleBatch(response.records.map { it.toSample() }))
            page = response.pageToken
        } while (page != null)
        tokens.changesToken = token
    }

    private suspend fun followChanges(start: String) {
        var token = start
        do {
            val response = client.getChanges(token)
            if (response.changesTokenExpired) {
                tokens.changesToken = null
                return backfill()
            }
            val samples = response.changes.filterIsInstance<UpsertionChange>()
                .mapNotNull { (it.record as? StepsRecord)?.toSample() }
            val deleted = response.changes.filterIsInstance<DeletionChange>().map { it.recordId }
            if (samples.isNotEmpty() || deleted.isNotEmpty()) upload(SampleBatch(samples, deleted))
            token = response.nextChangesToken
            tokens.changesToken = token
        } while (response.hasMore)
    }

    private fun StepsRecord.toSample() = StepSample(
        id = metadata.id,
        source = metadata.dataOrigin.packageName,
        start = startTime,
        end = endTime,
        startOffsetSeconds = startZoneOffset?.totalSeconds,
        endOffsetSeconds = endZoneOffset?.totalSeconds,
        count = count,
    )

    companion object {
        val BACKFILL: Duration = Duration.ofDays(7)
        private const val PAGE = 1000
    }
}
