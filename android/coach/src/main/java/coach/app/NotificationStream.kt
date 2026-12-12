package coach.app

import java.time.Duration
import org.json.JSONObject

/** The screen a notification opens when tapped. [wire] is the server's name for it. */
enum class OpenScreen(val wire: String) {
    HOME("home"),
    CAMERA("camera"),
    MEALS("meals"),

    /** Weight entry, for the morning weigh-in. */
    WEIGHT("weight"),

    /** "Did you eat around 12:00?": the rises in glucose waiting for an answer. */
    MISSED_MEAL("missed_meal");

    companion object {
        /** A screen this version doesn't know opens home. */
        fun of(wire: String?): OpenScreen = entries.firstOrNull { it.wire == wire } ?: HOME
    }
}

/** One message from the server's notification stream. [id] is the stream's event id, confirmed on reconnect. */
data class CoachMessage(val id: Long, val kind: String, val title: String, val body: String, val screen: OpenScreen) {
    companion object {
        fun parse(event: StreamEvent): CoachMessage {
            val o = JSONObject(event.data)
            return CoachMessage(event.id, o.getString("kind"), o.getString("title"), o.getString("body"), OpenScreen.of(o.optString("screen")))
        }
    }
}

data class StreamEvent(val id: Long, val data: String)

/**
 * Reads the server-sent events of `GET /events` one line at a time. Comments (`: ready`, `: keepalive`) carry no
 * message. They still count as traffic, so the connection's read timeout doesn't fire while the server is quiet.
 */
class EventReader {
    private var id: Long? = null
    private val data = StringBuilder()

    /** Feeds one line, without its line break; answers the event this line completes, if any. */
    fun line(line: String): StreamEvent? {
        if (line.isEmpty()) {
            val event = id?.takeIf { data.isNotEmpty() }?.let { StreamEvent(it, data.toString()) }
            id = null
            data.clear()
            return event
        }
        if (line.startsWith(":")) return null
        val name = line.substringBefore(":")
        val value = line.substringAfter(":", "").removePrefix(" ")
        when (name) {
            "id" -> id = value.toLongOrNull()
            "data" -> {
                if (data.isNotEmpty()) data.append('\n')
                data.append(value)
            }
        }
        return null
    }
}

/** How long to wait before reconnecting: doubles from [initial] up to [max]; [reset] after a good connection. */
class Backoff(private val initial: Duration = Duration.ofSeconds(2), private val max: Duration = Duration.ofMinutes(5)) {
    private var current: Duration? = null

    fun next(): Duration {
        val wait = current?.multipliedBy(2)?.coerceAtMost(max) ?: initial
        current = wait
        return wait
    }

    fun reset() {
        current = null
    }
}
