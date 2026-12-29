package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.changes.UpsertionChange
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.BloodPressureRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeartRateVariabilityRmssdRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.request.ChangesTokenRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.ZoneOffset
import kotlin.math.roundToLong
import kotlin.reflect.KClass

/** The Health Connect record types the coach syncs. [wire] is the type name in the upload payload. */
enum class SampleType(val wire: String, val label: String, val record: KClass<out Record>) {
    STEPS("steps", "Steps", StepsRecord::class),
    HEART_RATE("heart_rate", "Heart rate", HeartRateRecord::class),
    RESTING_HEART_RATE("resting_heart_rate", "Resting heart rate", RestingHeartRateRecord::class),
    HRV("hrv", "HRV", HeartRateVariabilityRmssdRecord::class),
    SLEEP("sleep", "Sleep", SleepSessionRecord::class),
    EXERCISE("exercise", "Exercise", ExerciseSessionRecord::class),
    CALORIES_BURNED("calories_burned", "Calories burned", TotalCaloriesBurnedRecord::class),
    BLOOD_GLUCOSE("blood_glucose", "Glucose", BloodGlucoseRecord::class),
    BLOOD_PRESSURE("blood_pressure", "Blood pressure", BloodPressureRecord::class),
    WEIGHT("weight", "Weight", WeightRecord::class),
    SPO2("spo2", "Blood oxygen (SpO2)", OxygenSaturationRecord::class);

    val permission: String get() = HealthPermission.getReadPermission(record)

    companion object {
        fun ofWire(wire: String): SampleType? = entries.firstOrNull { it.wire == wire }
    }
}

/**
 * One Health Connect record as the server stores it. [device]: what measured it, "watch", "band", "phone", "scale" or
 * "unknown". [end] is null for single-moment types (resting heart
 * rate, HRV, glucose, blood pressure, weight, SpO2). Offsets are the record's own, in seconds from UTC. [fields] are the type's own payload
 * fields in upload order: `count`, `series`, `bpm`, `rmssd_ms`, `stages`, `exercise_type`, `kcal`, `mg_dl`, `systolic` and `diastolic`,
 * `kg`, or `percent`. [written]: when its app last wrote it to this phone, which stays here.
 */
data class HealthSample(
    val id: String,
    val type: SampleType,
    val source: String,
    val device: String,
    val start: Instant,
    val end: Instant?,
    val startOffsetSeconds: Int?,
    val endOffsetSeconds: Int?,
    val fields: Map<String, Any>,
    val written: Instant? = null,
)

/**
 * One upload: records to store (or replace), and ids of records deleted in Health Connect. [follows]: the types the owner allowed whose
 * history was all sent before this, so that the server can tell a type that doesn't arrive from one it hasn't been given yet.
 */
data class SampleBatch(val samples: List<HealthSample>, val deleted: List<String> = emptyList(), val follows: Set<SampleType> = emptySet())

/**
 * A Health Connect changes token, the record types it follows, and the types whose backfill hasn't finished
 * yet ([pending], wire names). Changes are followed only once [pending] is empty.
 */
data class ChangesToken(val token: String, val types: String, val pending: Set<String> = emptySet())

/** Where the changes token is kept between runs. */
interface TokenStore {
    var changes: ChangesToken?

    /** How far back the next backfill reaches, if not [HealthSync.BACKFILL]. */
    var backfillFrom: Instant?

    /** Sends the history since [from] again, at most the 30 days Health Connect lets a newly allowed app read. */
    fun sendAgain(from: Instant, now: Instant = Instant.now()) {
        backfillFrom = maxOf(from, now.minus(HealthSync.FURTHEST))
        changes = null
    }
}

class InMemoryTokenStore(override var changes: ChangesToken? = null, override var backfillFrom: Instant? = null) : TokenStore

/**
 * Sends Health Connect records of the given [types] to the server.
 *
 * The first run, a run after Health Connect expires the token, or a run with a different set of [types]
 * (a permission granted or taken away) uploads the last [BACKFILL] of records, then follows Health Connect's
 * changes API. The backfill saves its place after each type, so a run that Android stops part way (background
 * work gets about 10 minutes) is carried on by the next run instead of starting over. The token only moves
 * forward after [upload] succeeds, so a failed upload is retried next run; the server ignores records it
 * already has. Uploads are split so no single request grows too large.
 */
class HealthSync(
    private val client: HealthConnectClient,
    private val tokens: TokenStore,
    private val types: Set<SampleType> = SampleType.entries.toSet(),
    private val clock: Clock = Clock.systemUTC(),
    private val upload: suspend (SampleBatch) -> Unit,
) {
    // The number in front goes up when a fix needs every phone to send its history again. 2: the nights lost to #87. Not for what
    // measured each record (#163): the next one from a watch says enough, and a Fitbit counts without.
    private val signature = "2:" + types.map { it.wire }.sorted().joinToString(",")

    suspend fun run() {
        if (types.isEmpty()) return
        val saved = tokens.changes
        when {
            saved == null || saved.types != signature -> backfill(startBackfill())
            saved.pending.isNotEmpty() -> backfill(saved)
            else -> followChanges(saved.token)
        }
    }

    /** Takes the token first: anything written while the backfill reads arrives again as a change, which is harmless. */
    private suspend fun startBackfill(): ChangesToken {
        val token = client.getChangesToken(ChangesTokenRequest(recordTypes = types.map { it.record }.toSet()))
        return ChangesToken(token, signature, pending = types.map { it.wire }.toSet()).also { tokens.changes = it }
    }

    private suspend fun backfill(start: ChangesToken) {
        var state = start
        val usual = clock.instant().minus(BACKFILL)
        val since = tokens.backfillFrom?.let { minOf(it, usual) } ?: usual
        for (type in SampleType.entries.filter { it.wire in state.pending }) {
            var page: String? = null
            do {
                val response = client.readRecords(
                    ReadRecordsRequest(type.record, TimeRangeFilter.after(since), pageSize = PAGE, pageToken = page)
                )
                send(response.records.mapNotNull { it.toSample() }, emptyList(), types.filter { it.wire !in state.pending }.toSet())
                page = response.pageToken
            } while (page != null)
            state = state.copy(pending = state.pending - type.wire)
            tokens.changes = state
        }
        tokens.backfillFrom = null
        // Changes written during the backfill are picked up by the next run.
    }

    private suspend fun followChanges(start: String) {
        var token = start
        do {
            val response = client.getChanges(token)
            if (response.changesTokenExpired) {
                tokens.changes = null
                return backfill(startBackfill())
            }
            // A record written exists now, whatever else the page says: Fitbit rewrites a night hours later by deleting it
            // and writing it again under the same id. The order can't tell which came last, as Health Connect lists every
            // record written and then every deletion (taking the last one lost most nights, #87).
            val written = response.changes.filterIsInstance<UpsertionChange>().associate { it.record.metadata.id to it.record }
            val samples = written.values.mapNotNull { it.toSample() }
            val deleted = response.changes.filterIsInstance<DeletionChange>().map { it.recordId }.distinct() - written.keys
            send(samples, deleted, types)
            token = response.nextChangesToken
            tokens.changes = ChangesToken(token, signature)
        } while (response.hasMore)
    }

    /** Uploads in chunks of at most [MAX_UPLOAD_WEIGHT] readings; a heart-rate record can hold thousands. */
    private suspend fun send(samples: List<HealthSample>, deleted: List<String>, follows: Set<SampleType>) {
        if (samples.isEmpty() && deleted.isEmpty()) return
        val chunks = mutableListOf(mutableListOf<HealthSample>())
        var weight = 0
        for (sample in samples) {
            val w = sample.weight()
            if (weight + w > MAX_UPLOAD_WEIGHT && chunks.last().isNotEmpty()) {
                chunks += mutableListOf<HealthSample>()
                weight = 0
            }
            chunks.last() += sample
            weight += w
        }
        chunks.forEachIndexed { i, chunk -> upload(SampleBatch(chunk, if (i == chunks.lastIndex) deleted else emptyList(), follows)) }
    }

    private fun HealthSample.weight() = 1 + fields.values.sumOf { if (it is List<*>) it.size else 0 }

    companion object {
        val BACKFILL: Duration = Duration.ofDays(14)
        val FURTHEST: Duration = Duration.ofDays(30)
        private const val PAGE = 1000
        const val MAX_UPLOAD_WEIGHT = 5000
    }
}

/** Maps a Health Connect record to the upload shape, or null for types the coach doesn't sync. */
fun Record.toSample(): HealthSample? {
    fun sample(type: SampleType, start: Instant, end: Instant?, startOffset: ZoneOffset?, endOffset: ZoneOffset?,
               vararg fields: Pair<String, Any>) = HealthSample(
        id = metadata.id, type = type, source = metadata.dataOrigin.packageName, device = deviceName(metadata.device?.type), start = start, end = end,
        startOffsetSeconds = startOffset?.totalSeconds, endOffsetSeconds = endOffset?.totalSeconds,
        fields = linkedMapOf(*fields), written = metadata.lastModifiedTime,
    )
    return when (this) {
        is StepsRecord -> sample(SampleType.STEPS, startTime, endTime, startZoneOffset, endZoneOffset, "count" to count)
        // A heart-rate record with no readings has nothing to store.
        is HeartRateRecord -> if (samples.isEmpty()) null else sample(
            SampleType.HEART_RATE, startTime, endTime, startZoneOffset, endZoneOffset,
            "series" to samples.map { linkedMapOf("time" to it.time, "bpm" to it.beatsPerMinute) },
        )
        is RestingHeartRateRecord -> sample(SampleType.RESTING_HEART_RATE, time, null, zoneOffset, null, "bpm" to beatsPerMinute)
        is HeartRateVariabilityRmssdRecord ->
            sample(SampleType.HRV, time, null, zoneOffset, null, "rmssd_ms" to tenths(heartRateVariabilityMillis))
        is SleepSessionRecord -> sample(
            SampleType.SLEEP, startTime, endTime, startZoneOffset, endZoneOffset,
            "stages" to stages.map { linkedMapOf("start" to it.startTime, "end" to it.endTime, "stage" to stageName(it.stage)) },
        )
        is ExerciseSessionRecord ->
            sample(SampleType.EXERCISE, startTime, endTime, startZoneOffset, endZoneOffset, "exercise_type" to exerciseType)
        is TotalCaloriesBurnedRecord ->
            sample(SampleType.CALORIES_BURNED, startTime, endTime, startZoneOffset, endZoneOffset, "kcal" to tenths(energy.inKilocalories))
        // Health Connect keeps glucose in mmol/L, so 200 mg/dL comes back as 199.99...; tenths hide that.
        is BloodGlucoseRecord ->
            sample(SampleType.BLOOD_GLUCOSE, time, null, zoneOffset, null, "mg_dl" to tenths(level.inMilligramsPerDeciliter))
        is BloodPressureRecord -> sample(
            SampleType.BLOOD_PRESSURE, time, null, zoneOffset, null,
            "systolic" to tenths(systolic.inMillimetersOfMercury), "diastolic" to tenths(diastolic.inMillimetersOfMercury),
        )
        // To the gram, as a scale's pounds don't come to whole tenths of a kilogram.
        is WeightRecord -> sample(SampleType.WEIGHT, time, null, zoneOffset, null, "kg" to (weight.inKilograms * 1000).roundToLong() / 1000.0)
        is OxygenSaturationRecord -> sample(SampleType.SPO2, time, null, zoneOffset, null, "percent" to tenths(percentage.value))
        else -> null
    }
}

/** The app that wrote a record doesn't tell: Samsung Health also counts steps with the phone alone. */
private fun deviceName(type: Int?): String = when (type) {
    Device.TYPE_WATCH -> "watch"
    Device.TYPE_FITNESS_BAND -> "band"
    Device.TYPE_PHONE -> "phone"
    Device.TYPE_SCALE -> "scale"
    else -> "unknown"
}

private fun tenths(x: Double): Double = (x * 10).roundToLong() / 10.0

private fun stageName(stage: Int): String = when (stage) {
    SleepSessionRecord.STAGE_TYPE_AWAKE -> "awake"
    SleepSessionRecord.STAGE_TYPE_SLEEPING -> "sleeping"
    SleepSessionRecord.STAGE_TYPE_OUT_OF_BED -> "out_of_bed"
    SleepSessionRecord.STAGE_TYPE_LIGHT -> "light"
    SleepSessionRecord.STAGE_TYPE_DEEP -> "deep"
    SleepSessionRecord.STAGE_TYPE_REM -> "rem"
    SleepSessionRecord.STAGE_TYPE_AWAKE_IN_BED -> "awake_in_bed"
    else -> "unknown"
}
