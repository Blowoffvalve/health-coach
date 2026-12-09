package coach.app

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Clock
import java.time.Duration
import java.time.LocalTime

/** Remembers which stall was already alerted, so each one notifies once. */
interface WatchdogState {
    var alertedFor: String?
}

class InMemoryWatchdogState(override var alertedFor: String? = null) : WatchdogState

/**
 * Notices when Lingo stops writing glucose to Health Connect.
 *
 * Lingo holds readings back ~3 h, and writes only while its process is alive: when Android stops it, nothing
 * arrives until Lingo is opened, which then writes the whole backlog (ticket 01, 2026-12-08). So a newest
 * reading older than [STALE] means Lingo has stalled. Alerts once per stall (keyed by the newest reading's
 * time) and only between [DAY_START] and [DAY_END], so it never wakes the user; a night stall alerts at 07:00.
 */
class GlucoseWatchdog(
    private val client: HealthConnectClient,
    private val state: WatchdogState,
    private val clock: Clock = Clock.systemDefaultZone(),
) {
    suspend fun shouldAlert(): Boolean {
        val now = clock.instant()
        val newest = newestReading(now)
        if (newest != null && Duration.between(newest, now) <= STALE) return false
        val local = now.atZone(clock.zone).toLocalTime()
        if (local < DAY_START || local >= DAY_END) return false
        val stall = newest?.toString() ?: "none in the last day"
        if (state.alertedFor == stall) return false
        state.alertedFor = stall
        return true
    }

    private suspend fun newestReading(now: java.time.Instant): java.time.Instant? {
        var newest: java.time.Instant? = null
        var page: String? = null
        do {
            val response = client.readRecords(
                ReadRecordsRequest(BloodGlucoseRecord::class, TimeRangeFilter.between(now.minus(LOOK_BACK), now.plusSeconds(1)), pageSize = 1000, pageToken = page)
            )
            response.records.forEach { if (newest == null || it.time > newest) newest = it.time }
            page = response.pageToken
        } while (page != null)
        return newest
    }

    companion object {
        val STALE: Duration = Duration.ofHours(4)
        val LOOK_BACK: Duration = Duration.ofDays(1)
        val DAY_START: LocalTime = LocalTime.of(7, 0)
        val DAY_END: LocalTime = LocalTime.of(22, 0)
    }
}
