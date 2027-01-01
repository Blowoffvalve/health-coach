package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/**
 * What Home's charts show, read at [at]. Null is a chart that isn't there: nothing measured it lately, or the phone can't read it.
 * [glucose] and [heart] begin [Charts.GAP] before the chart does. [resting]: the heart rate at rest, today's or the last one before it.
 */
data class HomeReadings(
    val at: Instant,
    val glucose: List<Glucose>? = null,
    val steps: StepsDay? = null,
    val heart: List<Reading>? = null,
    val resting: Double? = null,
    val nights: List<Pair<LocalDate, Night?>>? = null,
)

/** Reads for the charts what Health Connect on this phone has, so they show without a connection, as Home's numbers do (#178). */
class ChartReader(private val client: HealthConnectClient, private val granted: Set<String>, private val clock: Clock = Clock.systemDefaultZone()) {
    val now: Instant = clock.instant()
    private val zone = clock.zone
    val today: LocalDate = now.atZone(zone).toLocalDate()

    private fun midnight(date: LocalDate) = date.atStartOfDay(zone).toInstant()

    /** The days before today, oldest first. */
    private val week = (Charts.WEEK downTo 1L).map { today.minusDays(it) }

    suspend fun home(withGlucose: Boolean): HomeReadings {
        val heart = if (isMeasured(SampleType.HEART_RATE)) heart(now.minus(DAY), now) else null
        return HomeReadings(
            now,
            glucose = if (withGlucose && isMeasured(SampleType.BLOOD_GLUCOSE)) glucose(now.minus(HOME_GLUCOSE), now) else null,
            steps = if (isMeasured(SampleType.STEPS)) steps(today) else null,
            heart = heart,
            resting = if (heart != null) resting(today) else null,
            nights = if (isMeasured(SampleType.SLEEP)) nights() else null,
        ).also { last = it }
    }

    /** Whether there is one from the last [HomeRules.KEPT]: a device that has been quiet for longer is no longer theirs. */
    private suspend fun isMeasured(type: SampleType): Boolean = ifAllowed(type, granted) {
        client.readRecords(ReadRecordsRequest(type.record, TimeRangeFilter.between(now.minus(HomeRules.KEPT), now), ascendingOrder = false, pageSize = 1)).records.isNotEmpty()
    } ?: false

    suspend fun glucose(from: Instant, to: Instant): List<Glucose>? = ifAllowed(SampleType.BLOOD_GLUCOSE, granted) {
        client.all(SampleType.BLOOD_GLUCOSE, TimeRangeFilter.between(from.minus(Charts.GAP), to.plusMillis(1)))
            .map { Glucose(it.fields.getValue("mg_dl") as Double, it.start, it.source) }.let { Charts.glucose(it, from) }
    }

    suspend fun heart(from: Instant, to: Instant): List<Reading>? = ifAllowed(SampleType.HEART_RATE, granted) {
        Charts.heart(beats(from, to), from, to)
    }

    /** The records with a heart rate in that time, and some around it: one can last hours, and would be missed if it's only partly in there. */
    private suspend fun beats(from: Instant, to: Instant) =
        client.all(SampleType.HEART_RATE, TimeRangeFilter.between(from.minus(LONG_RECORD), to.plus(LONG_RECORD)))

    suspend fun steps(date: LocalDate): StepsDay? = ifAllowed(SampleType.STEPS, granted) {
        val (start, end) = midnight(date) to midnight(date.plusDays(1))
        val heart = ifAllowed(SampleType.HEART_RATE, granted) { beats(start, minOf(end, now)) }.orEmpty()
        Charts.stepsDay(date, client.all(SampleType.STEPS, TimeRangeFilter.between(start, end)), heart, now, zone)
    }

    /** Null for a day without any record. */
    suspend fun stepsWeek(): List<Pair<LocalDate, Long?>>? = ifAllowed(SampleType.STEPS, granted) {
        val records = client.all(SampleType.STEPS, TimeRangeFilter.between(midnight(week.first()), midnight(today)))
        week.map { date -> date to HomeRules.busiest(records, midnight(date), midnight(date.plusDays(1))).ifEmpty { null }?.let { with(HomeRules) { it.sumOf { r -> r.count } } } }
    }

    /** From as far back as the server looks for what is usual (`usual.LATELY`), so that both go by the same device. */
    private suspend fun restingByDay(): Map<LocalDate, Double>? = ifAllowed(SampleType.RESTING_HEART_RATE, granted) {
        Charts.resting(client.all(SampleType.RESTING_HEART_RATE, TimeRangeFilter.between(midnight(today.minusWeeks(4)), now.plusMillis(1))), today, zone)
    }

    suspend fun restingWeek(): List<Pair<LocalDate, Double?>>? = restingByDay()?.let { days -> week.map { it to days[it] } }

    /** The resting heart rate on [date], or the last one before it. */
    suspend fun resting(date: LocalDate): Double? = restingByDay()?.filterKeys { it <= date && it >= week.first() }?.maxByOrNull { it.key }?.value

    /** By the morning they ended, last night's last. */
    suspend fun nights(): List<Pair<LocalDate, Night?>>? = ifAllowed(SampleType.SLEEP, granted) {
        val mornings = (Charts.WEEK - 1L downTo 0L).map { today.minusDays(it) }
        val slept = HomeRules.nights(client.all(SampleType.SLEEP, TimeRangeFilter.after(midnight(mornings.first()).minus(PhoneReadings.SLEEP_BACK))), now, zone)
        mornings.map { it to slept[it]?.let { night -> Charts.night(it, night) } }
    }

    companion object {
        @Volatile
        private var last: HomeReadings? = null

        /** What Home showed last, if that was today: shown at once when it is opened again. */
        fun latest(today: LocalDate): HomeReadings? = last?.takeIf { it.at.atZone(ZoneId.systemDefault()).toLocalDate() == today }

        /** How much Home's charts show. */
        val HOME_GLUCOSE: Duration = Duration.ofHours(12)
        val DAY: Duration = Duration.ofHours(24)
        private val LONG_RECORD: Duration = Duration.ofHours(6)
    }
}
