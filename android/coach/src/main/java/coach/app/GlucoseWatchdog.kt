package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalTime

/** The stall the user was told about, if any, so each stall alerts once and reminders keep to one a day. */
interface WatchdogState {
    /** Time of the last reading before the stall the user was alerted to; null when glucose is flowing. */
    var stallFrom: Instant?
    /** When the last alert or reminder for that stall was posted. */
    var notifiedAt: Instant?
}

class InMemoryWatchdogState(override var stallFrom: Instant? = null, override var notifiedAt: Instant? = null) : WatchdogState

/**
 * Notices when Lingo stops writing glucose to Health Connect, keeps reminding while it stays stopped, and takes the
 * alert down when it comes back.
 *
 * While it works, Lingo writes each reading ~3 h after it was taken. A newest reading older than [STALE] is a
 * stall. Measured on the phone (2026-12-10): in a stall that lasted a day, Lingo's process and foreground service
 * were alive and it re-connected to the sensor every minute, but each connection failed authentication, so Lingo
 * itself had no reading newer than the stall's start. Opening Lingo then rewrites what it has (the stalled
 * reading's lastModifiedTime moves) and nothing newer arrives. So a reminder says whether Lingo has run since the
 * stall began: if it has, opening it again won't help, and the sensor or Bluetooth is the place to look.
 *
 * Alerts are only posted between [DAY_START] and [DAY_END], so they never wake the user; one due at night waits
 * until 07:00. Glucose coming back takes the alert down silently, so that happens at once.
 */
class GlucoseWatchdog(
    private val client: HealthConnectClient,
    private val state: WatchdogState,
    private val clock: Clock = Clock.systemDefaultZone(),
) {
    sealed interface Notice {
        /** Glucose stopped arriving. */
        data object Stalled : Notice

        /** Still stopped, [hours] after the last reading. [lingoRan]: Lingo has written since the stall began, with nothing newer. */
        data class StillStalled(val hours: Long, val lingoRan: Boolean) : Notice

        /** Glucose arrives again; the stall began [hours] ago and [missingHours] of its readings never arrived. */
        data class Back(val hours: Long, val missingHours: Long) : Notice
    }

    /**
     * The notice due now, if any. [alert] shows a stall alert or reminder (given the stall's last reading, which names
     * the stall) if it gets a place under the day's cap, and says whether it did; one that wasn't shown changes
     * nothing, so a later check offers it again. When glucose flows again, [withdraw] takes the alert down: at once,
     * night or day (it makes no sound), and without asking for a place, so it comes down even with the cap full. After a month of nothing the sensor no longer counts as theirs (#163):
     * [forget] takes the alert down for good.
     */
    suspend fun check(
        alert: suspend (Notice, Instant) -> Boolean = { _, _ -> true },
        withdraw: (Notice.Back) -> Unit = {},
        forget: () -> Unit = {},
    ): Notice? {
        val now = clock.instant()
        val stallFrom = state.stallFrom
        val newest = newestReading(now) ?: return null // no glucose in a month: nothing to watch
        if (Duration.between(newest.time, now) > LOOK_BACK.last()) {
            state.stallFrom = null
            state.notifiedAt = null
            forget()
            return null
        }
        val daytime = now.atZone(clock.zone).toLocalTime().let { it >= DAY_START && it < DAY_END }

        if (stallFrom != null && newest.time > stallFrom) {
            val back = Notice.Back(hours(Duration.between(stallFrom, now)), hours(missingSince(stallFrom, newest.time)))
            state.stallFrom = null
            state.notifiedAt = null
            withdraw(back)
            return back
        }
        if (Duration.between(newest.time, now) <= STALE || !daytime) return null
        if (stallFrom == null) {
            if (!alert(Notice.Stalled, newest.time)) return null
            state.stallFrom = newest.time
            state.notifiedAt = now
            return Notice.Stalled
        }
        val last = state.notifiedAt
        if (last != null && Duration.between(last, now) < REMIND_EVERY) return null
        val lingoRan = Duration.between(newest.time, newest.written) > STALE
        val still = Notice.StillStalled(hours(Duration.between(stallFrom, now)), lingoRan)
        if (!alert(still, stallFrom)) return null
        state.notifiedAt = now
        return still
    }

    private class Reading(val time: Instant, val written: Instant)

    /**
     * The newest reading up to [now]: searched from the stall's last reading when there is one (a stall can last
     * days), else over the last day, then the last month.
     */
    private suspend fun newestReading(now: Instant): Reading? {
        val starts = state.stallFrom?.let { listOf(it) } ?: LOOK_BACK.map { now.minus(it) }
        for (start in starts) {
            var newest: Reading? = null
            var page: String? = null
            do {
                val response = client.readRecords(
                    ReadRecordsRequest(BloodGlucoseRecord::class, TimeRangeFilter.between(start, now.plusSeconds(1)), pageSize = 1000, pageToken = page)
                )
                response.records.forEach { if (newest == null || it.time > newest!!.time) newest = Reading(it.time, it.metadata.lastModifiedTime) }
                page = response.pageToken
            } while (page != null)
            if (newest != null) return newest
        }
        return null
    }

    /** Total length of the holes over [MISSING] between readings from [from] to [to]: readings that never arrived. */
    private suspend fun missingSince(from: Instant, to: Instant): Duration {
        val times = mutableListOf(from)
        var page: String? = null
        do {
            val response = client.readRecords(
                ReadRecordsRequest(BloodGlucoseRecord::class, TimeRangeFilter.between(from.plusMillis(1), to.plusMillis(1)), pageSize = 1000, pageToken = page)
            )
            response.records.forEach { times += it.time }
            page = response.pageToken
        } while (page != null)
        times.sort()
        return times.zipWithNext { a, b -> Duration.between(a, b) }.filter { it > MISSING }.fold(Duration.ZERO, Duration::plus)
    }

    private fun hours(d: Duration) = (d.toMinutes() + 30) / 60

    companion object {
        val STALE: Duration = Duration.ofHours(4)
        val LOOK_BACK: List<Duration> = listOf(Duration.ofDays(1), Duration.ofDays(30))
        val REMIND_EVERY: Duration = Duration.ofHours(24)
        /** Lingo writes a reading every 5 min; a hole longer than this counts as lost readings. */
        val MISSING: Duration = Duration.ofHours(1)
        val DAY_START: LocalTime = LocalTime.of(7, 0)
        val DAY_END: LocalTime = LocalTime.of(22, 0)
    }
}
