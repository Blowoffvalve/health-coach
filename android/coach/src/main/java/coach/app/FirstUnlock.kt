package coach.app

import java.time.Duration
import java.time.Instant
import java.time.LocalTime
import java.time.ZonedDateTime

/** What [FirstUnlock] must remember when the app is restarted, or it would report a second unlock. */
interface UnlockState {
    /** The set wake time as last seen on the server; null if the app doesn't know one. */
    var wakeSetting: LocalTime?

    /** The last unlock the server took. */
    var reportedUnlock: Instant?
}

/**
 * Which phone unlocks to report to the server: each day's first since the morning began, [EARLY] before the set wake time, and its
 * first after the set wake time, and no other. They are signs the owner is up when nothing else says so (the Fitbit charging overnight,
 * the phone on the nightstand). The server doesn't count the early one if a watch says they slept on.
 */
class FirstUnlock(private val state: UnlockState) {
    /** Today's, not yet with the server: at most one before the set wake time and one after it. */
    private val waiting = mutableListOf<ZonedDateTime>()

    /** Whether an unlock at [at] could be one to report. Not in the night, nor once one is reported that still is the first in its
     * part of today: a flight west or a later wake time can put a reported one in an earlier part. */
    @Synchronized
    fun mayReport(at: ZonedDateTime): Boolean {
        val wake = state.wakeSetting ?: WAKE
        if (at.toLocalTime() < morning(wake)) return false
        val reported = state.reportedUnlock?.atZone(at.zone)
        return reported == null || !isIn(reported, at, partOf(at, wake))
    }

    /** The unlocks to report now that the phone was unlocked at [at], oldest first: also one from before that couldn't be sent. */
    @Synchronized
    fun toReport(at: ZonedDateTime): List<ZonedDateTime> {
        val wake = state.wakeSetting ?: WAKE
        unsent(at)
        if (mayReport(at) && waiting.none { isIn(it, at, partOf(at, wake)) }) waiting += at
        return waiting.toList()
    }

    /** Those of today, [now], that couldn't be sent. */
    @Synchronized
    fun unsent(now: ZonedDateTime): List<ZonedDateTime> {
        waiting.replaceAll { it.withZoneSameInstant(now.zone) }
        waiting.removeAll { !isIn(it, now, morning(state.wakeSetting ?: WAKE)) }
        return waiting.toList()
    }

    /** The server has taken [unlock]. */
    @Synchronized
    fun reported(unlock: ZonedDateTime) {
        state.reportedUnlock = unlock.toInstant()
        waiting.removeAll { it.toInstant() == unlock.toInstant() }
    }

    /** The server didn't count one: its wake time isn't the one known here. Asked for again at the next unlock. */
    @Synchronized
    fun refused() {
        state.wakeSetting = null
        waiting.clear()
    }

    /** From when on the part of the day [at] is in counts. */
    private fun partOf(at: ZonedDateTime, wake: LocalTime) = if (at.toLocalTime() >= wake) wake else morning(wake)

    private fun isIn(unlock: ZonedDateTime, now: ZonedDateTime, from: LocalTime) =
        unlock.toLocalDate() == now.toLocalDate() && unlock.toLocalTime() >= from

    companion object {
        /** As the server has it (`coach/first_up.py`). */
        private val EARLY: Duration = Duration.ofHours(3)

        /** When someone who hasn't set a wake time is taken to have set it, as the server does. */
        private val WAKE: LocalTime = LocalTime.of(7, 0)

        /** When a morning begins; never the day before. */
        fun morning(wake: LocalTime): LocalTime = if (wake.toSecondOfDay() < EARLY.seconds) LocalTime.MIDNIGHT else wake.minus(EARLY)
    }
}
