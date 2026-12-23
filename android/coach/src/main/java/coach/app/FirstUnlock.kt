package coach.app

import java.time.Instant
import java.time.LocalTime
import java.time.ZonedDateTime

/** What [FirstUnlock] must remember when the app is restarted, or it would report a second unlock. */
interface UnlockState {
    /** The usual wake time as last seen on the server; null if the app doesn't know one. */
    var usualWake: LocalTime?

    /** The last first unlock the server took. */
    var reportedUnlock: Instant?
}

/**
 * Which phone unlock to report to the server: each day's first after the usual wake time, and no other. It is a sign the
 * owner is up when nothing else says so (the Fitbit charging overnight, the phone on the nightstand).
 */
class FirstUnlock(private val state: UnlockState) {
    /** Today's, not yet with the server. */
    private var first: ZonedDateTime? = null

    /** Whether an unlock at [at] could be the day's first. Not before the usual wake time, nor once one is reported that
     * is still after it today: a flight west or a later wake time can put a reported one before it. */
    @Synchronized
    fun mayReport(at: ZonedDateTime): Boolean {
        val wake = state.usualWake ?: return true
        val reported = state.reportedUnlock?.atZone(at.zone)
        return at.toLocalTime() >= wake && (reported == null || !isFirst(reported, at, wake))
    }

    /** The unlock to report now that the phone was unlocked at [at], if any: the day's first, even if this is a later one
     * because the first couldn't be sent. None without a usual wake time. */
    @Synchronized
    fun toReport(at: ZonedDateTime): ZonedDateTime? {
        val wake = state.usualWake ?: return null
        if (!mayReport(at)) return null
        val waiting = first?.withZoneSameInstant(at.zone)
        return if (waiting != null && isFirst(waiting, at, wake)) waiting else at.also { first = it }
    }

    /** The server has taken [unlock]: nothing more to report that day. */
    @Synchronized
    fun reported(unlock: ZonedDateTime) {
        state.reportedUnlock = unlock.toInstant()
        first = null
    }

    /** The server didn't count it: its wake time isn't the one known here. Asked for again at the next unlock. */
    @Synchronized
    fun refused() {
        state.usualWake = null
        first = null
    }

    private fun isFirst(unlock: ZonedDateTime, now: ZonedDateTime, wake: LocalTime) =
        unlock.toLocalDate() == now.toLocalDate() && unlock.toLocalTime() >= wake
}
