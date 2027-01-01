package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import kotlin.coroutines.cancellation.CancellationException
import kotlin.math.round

/** What the phone found for one number: [value] is null when there is nothing, such as no sleep last night. */
data class Found<T>(val value: T?)

/**
 * Home's numbers as Health Connect on this phone has them on [date], so they show without a connection (#178). Null is what the phone
 * can't read: there Home shows what the server has. [sleep]: last night's, in minutes.
 */
data class PhoneReadings(val date: LocalDate, val steps: Long? = null, val sleep: Found<Int>? = null, val glucose: Found<Glucose>? = null) {
    /** Today's steps, with what [server] has where the phone can't read them; null if that is from another day. */
    fun steps(server: Today?): Long? = steps ?: server?.takeIf { it.date == date.toString() }?.steps

    /** The newest glucose, likewise, whenever it was taken. */
    fun glucose(server: Today?): Glucose? = if (glucose != null) glucose.value else server?.glucose

    companion object {
        /** What was read last, so that Home shows it at once when it is opened again. */
        @Volatile
        private var last: PhoneReadings? = null

        /** Today's as last read; without any, nothing, for which Home shows what the server had. */
        fun latest(today: LocalDate): PhoneReadings = last?.takeIf { it.date == today } ?: PhoneReadings(today)

        /** Reads those of [types] that the owner allowed ([granted]). One that fails is left to the server. */
        suspend fun read(client: HealthConnectClient, types: Set<SampleType>, granted: Set<String>, clock: Clock = Clock.systemDefaultZone()): PhoneReadings {
            val now = clock.instant()
            val today = now.atZone(clock.zone).toLocalDate()
            suspend fun <T> of(type: SampleType, read: suspend () -> T): T? = if (type in types) ifAllowed(type, granted, read) else null
            return PhoneReadings(
                today,
                steps = of(SampleType.STEPS) {
                    val (start, end) = listOf(today, today.plusDays(1)).map { it.atStartOfDay(clock.zone).toInstant() }
                    HomeRules.steps(client.all(SampleType.STEPS, TimeRangeFilter.between(start, end)), start, end)
                },
                sleep = of(SampleType.SLEEP) {
                    Found(HomeRules.lastNight(client.all(SampleType.SLEEP, TimeRangeFilter.after(now.minus(SLEEP_BACK))), now, clock.zone))
                },
                glucose = of(SampleType.BLOOD_GLUCOSE) {
                    // The last day first: a month of a sensor's readings is thousands, and Home waits for them.
                    Found(listOf(Duration.ofDays(1), HomeRules.KEPT).firstNotNullOfOrNull { back ->
                        HomeRules.newestGlucose(client.all(SampleType.BLOOD_GLUCOSE, TimeRangeFilter.after(now.minus(back))), now)
                    })
                },
            ).also { last = it }
        }

        /** Further than last night, which begins earlier where the person slept, and for the pieces that a session is joined with. */
        val SLEEP_BACK: Duration = Duration.ofDays(3)
    }
}

/** What [read] finds of a [type] the owner allowed ([granted]); null if they didn't, or if it fails. */
internal suspend fun <T> ifAllowed(type: SampleType, granted: Set<String>, read: suspend () -> T): T? {
    if (type.permission !in granted) return null
    return try {
        read()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        null
    }
}

/** Every record of [type] in [time], page by page. */
internal suspend fun HealthConnectClient.all(type: SampleType, time: TimeRangeFilter): List<HealthSample> = buildList {
    var page: String? = null
    do {
        val response = readRecords(ReadRecordsRequest(type.record, time, pageSize = 1000, pageToken = page))
        response.records.mapNotNullTo(this) { it.toSample() }
        page = response.pageToken
    } while (page != null)
}

/**
 * The server's rules for Home's numbers. Both are tested with `server/tests/fixtures/home.json`, so change them together, there too.
 */
object HomeRules {
    /** `devices.KEPT`: a glucose sensor that has been quiet this long is no longer theirs. */
    val KEPT: Duration = Duration.ofDays(30)

    /** `weekly.NIGHT_FROM` and `NIGHT_UNTIL`: sleep that begins between these belongs to the morning it ends. */
    private val NIGHT_FROM: LocalTime = LocalTime.of(18, 0)
    private val NIGHT_UNTIL: LocalTime = LocalTime.of(12, 0)

    /** `CircleCoach._steps_between`: of the records that begin in the day, the busiest source's. A watch and the phone count the same steps. */
    fun steps(records: List<HealthSample>, start: Instant, end: Instant): Long = busiest(records, start, end).sumOf { it.count }

    /** The records that [steps] adds up. */
    fun busiest(records: List<HealthSample>, start: Instant, end: Instant): List<HealthSample> =
        records.filter { it.start >= start && it.start < end }.groupBy { it.source }.values.maxByOrNull { source -> source.sumOf { it.count } }.orEmpty()

    /** Of a record of steps. */
    val HealthSample.count: Long get() = fields.getValue("count") as Long

    /** `Overview.nights`, for the morning of today only: in minutes, null without any. [zone]: for a session that doesn't say where it was. */
    fun lastNight(sessions: List<HealthSample>, now: Instant, zone: ZoneId): Int? =
        nights(sessions, now, zone)[now.atZone(zone).toLocalDate()]?.let(::minutes)

    /** `Overview.nights`: when they slept, by the morning it ended. Each piece begins on the clock where the person slept. */
    fun nights(sessions: List<HealthSample>, now: Instant, zone: ZoneId): Map<LocalDate, List<Pair<OffsetDateTime, Instant>>> =
        spans(sessions.filter { it.start <= now }, zone)
            .filter { (from, _) -> from.toLocalTime() >= NIGHT_FROM || from.toLocalTime() < NIGHT_UNTIL }
            .groupBy { (from, _) -> if (from.toLocalTime() >= NIGHT_FROM) from.toLocalDate().plusDays(1) else from.toLocalDate() }

    /** How long those are together, to the nearest even one from a half, as the server rounds. */
    fun minutes(night: List<Pair<OffsetDateTime, Instant>>): Int =
        round(night.sumOf { (from, to) -> Duration.between(from.toInstant(), to).toMillis() } / 60_000.0).toInt()

    /** `engine.spans`: overlapping or touching sessions (pieces, two sources) joined. Each begins on the clock where the person slept. */
    private fun spans(sessions: List<HealthSample>, zone: ZoneId): List<Pair<OffsetDateTime, Instant>> {
        val out = mutableListOf<Pair<OffsetDateTime, Instant>>()
        for (s in sessions.sortedBy { it.start }) {
            val end = s.end ?: continue
            val last = out.lastOrNull()
            if (last != null && s.start <= last.second) {
                out[out.lastIndex] = last.first to maxOf(last.second, end)
            } else {
                val there = s.startOffsetSeconds?.let(ZoneOffset::ofTotalSeconds) ?: zone.rules.getOffset(s.start)
                out += s.start.atOffset(there) to end
            }
        }
        return out
    }

    /** `CircleCoach._today`: the newest reading, unless the sensor is no longer theirs. */
    fun newestGlucose(readings: List<HealthSample>, now: Instant): Glucose? =
        readings.filter { it.start > now.minus(KEPT) }.maxByOrNull { it.start }
            ?.let { Glucose(it.fields.getValue("mg_dl") as Double, it.start, it.source) }
}
