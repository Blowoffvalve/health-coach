package coach.app

import java.time.Duration
import java.time.Instant

/**
 * When to tell the user the server can't be reached. A dropped connection is normal (a server restart, a network
 * change), so nothing is said until it has failed for [after]. Failures while the phone has no network at all don't
 * count: the cause is obvious and the user can't act on it from Coach.
 */
class OutageWatch(private val after: Duration = Duration.ofMinutes(30)) {
    private var since: Instant? = null

    /** Whether the notice is up, so a good connection knows to take it down. */
    var noticeUp = false
        private set

    /** A connection attempt failed at [now], [online] or not. Answers whether to show the notice now (once per outage). */
    fun failed(now: Instant, online: Boolean): Boolean {
        if (!online) {
            since = null
            return false
        }
        val start = since ?: now.also { since = it }
        if (noticeUp || Duration.between(start, now) < after) return false
        noticeUp = true
        return true
    }

    /** Connected: the outage is over. Answers whether a notice is up to take down. */
    fun connected(): Boolean {
        since = null
        return noticeUp.also { noticeUp = false }
    }
}
