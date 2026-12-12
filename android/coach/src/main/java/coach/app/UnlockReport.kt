package coach.app

import java.time.Duration
import java.time.Instant

/**
 * Which phone unlocks to report to the server: the first, then at most one every [every]. The server only needs to
 * know the phone was in use since the usual wake time (a sign of being up when the Fitbit charged overnight), not
 * every glance at it.
 */
class UnlockThrottle(private val every: Duration = Duration.ofMinutes(5)) {
    private var last: Instant? = null

    /** Whether to report an unlock at [at]; if so, it counts as reported. */
    @Synchronized
    fun report(at: Instant): Boolean {
        val previous = last
        if (previous != null && at < previous.plus(every)) return false
        last = at
        return true
    }

    /** The last report didn't reach the server: the next unlock is reported whenever it comes. */
    @Synchronized
    fun failed() {
        last = null
    }
}
