package coach.spike

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ActiveCaloriesBurnedRecord
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeartRateVariabilityRmssdRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Duration
import java.time.Instant
import kotlin.coroutines.cancellation.CancellationException
import kotlin.reflect.KClass

/** Reads recent Health Connect records and turns them into [Sample]s. */
class HealthReader(private val client: HealthConnectClient) {

    private val recordTypes: Map<DataType, KClass<out Record>> = mapOf(
        DataType.STEPS to StepsRecord::class,
        DataType.HEART_RATE to HeartRateRecord::class,
        DataType.RESTING_HEART_RATE to RestingHeartRateRecord::class,
        DataType.HRV to HeartRateVariabilityRmssdRecord::class,
        DataType.SLEEP to SleepSessionRecord::class,
        DataType.EXERCISE to ExerciseSessionRecord::class,
        DataType.TOTAL_CALORIES to TotalCaloriesBurnedRecord::class,
        DataType.ACTIVE_CALORIES to ActiveCaloriesBurnedRecord::class,
        DataType.BLOOD_GLUCOSE to BloodGlucoseRecord::class,
    )

    /** Read permission per type, plus reading while the app isn't on screen (for the background job). */
    val permissions: Set<String> = recordTypes.values.map { HealthPermission.getReadPermission(it) }.toSet() +
        HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND

    suspend fun missingPermissions(): Set<String> =
        permissions - client.permissionController.getGrantedPermissions()

    /** Samples and per-type read failures. */
    data class Result(val samples: List<Sample>, val failures: Map<DataType, String>)

    /**
     * Samples from the last [WINDOW], newest first, capped per type so a busy type can't stall the read.
     * A type that can't be read (permission not granted, or the app isn't visible because the phone is locked)
     * is reported as a failure, not thrown, so the other types still show.
     */
    suspend fun read(): Result {
        val since = Instant.now().minus(WINDOW)
        val samples = mutableListOf<Sample>()
        val failures = mutableMapOf<DataType, String>()
        for ((type, kind) in recordTypes) {
            try {
                samples += readType(type, kind, since, MAX_PER_TYPE)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                failures[type] = e.message ?: e.toString()
            }
        }
        return Result(samples, failures)
    }

    private suspend fun readType(type: DataType, kind: KClass<out Record>, since: Instant, max: Int): List<Sample> {
        val out = mutableListOf<Sample>()
        var token: String? = null
        do {
            val response = client.readRecords(
                ReadRecordsRequest(kind, TimeRangeFilter.after(since), ascendingOrder = false, pageSize = 1000, pageToken = token)
            )
            response.records.mapNotNullTo(out) { it.toSample(type) }
            token = response.pageToken
        } while (token != null && out.size < max)
        return out
    }

    private fun Record.toSample(type: DataType): Sample? {
        val (start, end) = when (this) {
            is StepsRecord -> startTime to endTime
            is HeartRateRecord -> startTime to endTime
            is SleepSessionRecord -> startTime to endTime
            is ExerciseSessionRecord -> startTime to endTime
            is TotalCaloriesBurnedRecord -> startTime to endTime
            is ActiveCaloriesBurnedRecord -> startTime to endTime
            is RestingHeartRateRecord -> time to null
            is HeartRateVariabilityRmssdRecord -> time to null
            is BloodGlucoseRecord -> time to null
            else -> return null
        }
        return Sample(type, metadata.dataOrigin.packageName, start, end, metadata.lastModifiedTime)
    }

    companion object {
        val WINDOW: Duration = Duration.ofHours(48)
        private const val MAX_PER_TYPE = 5000
    }
}
