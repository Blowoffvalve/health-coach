package coach.app

import java.net.URI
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

    companion object {
        /** Whether [serverUrl] is reached over Tailscale (a MagicDNS name or a 100.64.0.0/10 address). */
        fun onTailnet(serverUrl: String): Boolean {
            val host = runCatching { URI(serverUrl).host }.getOrNull()?.lowercase() ?: return false
            if (host.endsWith(".ts.net")) return true
            val octets = host.split(".").map { it.toIntOrNull() ?: return false }
            return octets.size == 4 && octets[0] == 100 && octets[1] in 64..127
        }
    }
}
