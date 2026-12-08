package coach.spike

import java.time.Duration
import java.time.Instant

/** The Health Connect data types the coach reads, in display order. */
enum class DataType(val label: String) {
    STEPS("Steps"),
    HEART_RATE("Heart rate"),
    RESTING_HEART_RATE("Resting heart rate"),
    HRV("HRV"),
    SLEEP("Sleep"),
    EXERCISE("Exercise"),
    TOTAL_CALORIES("Total calories burned"),
    ACTIVE_CALORIES("Active calories burned"),
    BLOOD_GLUCOSE("Blood glucose"),
}

/** One Health Connect record. [end] is null for point-in-time records such as a glucose reading. */
data class Sample(val type: DataType, val sourcePackage: String, val start: Instant, val end: Instant?, val writtenAt: Instant)

/**
 * Freshness of one type from one source.
 * [newest] is the latest sample time (end time for intervals), [age] how old it is now,
 * [arrivalDelay] the median time between a sample and its being written to Health Connect,
 * [newestDelay] that time for the newest sample alone (unaffected by history backfilled when sync was switched on).
 */
data class Row(
    val type: DataType,
    val source: String,
    val newest: Instant?,
    val age: Duration?,
    val arrivalDelay: Duration?,
    val newestDelay: Duration?,
)

private val SOURCE_NAMES = mapOf(
    "com.abbott.lingo.wellness" to "Lingo",
    "com.fitbit.FitbitMobile" to "Fitbit",
)

fun freshnessReport(samples: List<Sample>, now: Instant): List<Row> {
    val byType = samples.groupBy { it.type }
    return DataType.entries.flatMap { type ->
        val ofType = byType[type] ?: return@flatMap listOf(Row(type, "no data", null, null, null, null))
        ofType.groupBy { it.sourcePackage }.map { (pkg, group) ->
            val newest = group.maxBy { it.time }
            Row(type, SOURCE_NAMES[pkg] ?: pkg, newest.time, Duration.between(newest.time, now),
                median(group.map { Duration.between(it.time, it.writtenAt) }),
                Duration.between(newest.time, newest.writtenAt))
        }
    }
}

private val Sample.time: Instant get() = end ?: start

private fun median(values: List<Duration>): Duration {
    val sorted = values.sorted()
    val mid = sorted.size / 2
    return if (sorted.size % 2 == 1) sorted[mid] else sorted[mid - 1].plus(sorted[mid]).dividedBy(2)
}
