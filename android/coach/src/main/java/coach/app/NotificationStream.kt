package coach.app

import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import org.json.JSONObject

/** What a notification opens when tapped: a screen, or another [app] (its package, also under `queries` in the manifest). [wire] is the server's name for it. */
enum class OpenScreen(val wire: String, val app: String? = null) {
    HOME("home"),
    CAMERA("camera"),
    MEALS("meals"),

    /** Weight entry, for the morning weigh-in. */
    WEIGHT("weight"),

    /** "Did you eat around 12:00?": the rises in glucose waiting for an answer. */
    MISSED_MEAL("missed_meal"),

    /** The app a Fitbit syncs with. */
    GOOGLE_HEALTH("google_health", app = "com.fitbit.FitbitMobile"),

    /** The app a Galaxy Watch syncs with. */
    SAMSUNG_HEALTH("samsung_health", app = "com.sec.android.app.shealth");

    companion object {
        /** A screen this version doesn't know opens home. */
        fun of(wire: String?): OpenScreen = entries.firstOrNull { it.wire == wire } ?: HOME
    }
}

/**
 * One message from the server's notification stream. [id] is the stream's event id, confirmed on reconnect.
 * [expires]: when it stops being worth showing (its lifetime on the server); null from a server that doesn't say.
 */
data class CoachMessage(
    val id: Long, val kind: String, val title: String, val body: String, val screen: OpenScreen, val expires: Instant? = null,
) {
    companion object {
        fun parse(event: StreamEvent): CoachMessage {
            val o = JSONObject(event.data)
            val expires = o.optString("expires").takeIf { it.isNotEmpty() }?.let(Instant::parse)
            return CoachMessage(event.id, o.getString("kind"), o.getString("title"), o.getString("body"), OpenScreen.of(o.optString("screen")), expires)
        }
    }
}

/** Where a message sits in the shade: one in the same slot as a newer message is replaced by it. */
data class Slot(val tag: String, val id: Int)

/** What stays in the shade: which messages replace which, when each comes down, and which meal answers a prompt. */
object ShadeRules {
    /**
     * Kinds where only the newest matters: today's summary replaces yesterday's, and a "did you eat around 15:00?"
     * the one before it (both open the same list of rises). Other kinds (reminders, tests) are each about their own
     * thing.
     */
    private val NEWEST_ONLY = setOf("meal_prompt", "weigh_in", "walk", "missed_meal", "wind_down", "missing_sleep", "summary", "flags", "weekly", "alert")

    /** A meal eaten this long before a meal prompt was shown, or any time after, answers it: a meal window's length. */
    val MEAL_BEFORE_PROMPT: Duration = Duration.ofHours(2)

    /** How often the server asks for a weight, in days (`engine.WEIGH_IN_EVERY`). */
    private const val WEIGH_IN_EVERY = 7L

    fun slot(message: CoachMessage): Slot = when {
        message.kind in NEWEST_ONLY -> Slot(message.kind, 0)
        else -> Slot(message.kind, (message.id % Int.MAX_VALUE).toInt())
    }

    /** Whether [message] comes without a sound: it can wait until they look at the phone. */
    fun isSilent(message: CoachMessage): Boolean = message.kind == "missing_sleep" || message.kind == "weight_refused"

    /** How long [message] stays up from [now]: until it expires (zero if it has), or null to stay until dismissed. */
    fun showFor(message: CoachMessage, now: Instant): Duration? =
        message.expires?.let { Duration.between(now, it).coerceAtLeast(Duration.ZERO) }

    /** Whether a meal [eaten] then answers a meal prompt shown at [asked]. */
    fun answersMealPrompt(asked: Instant, eaten: Instant): Boolean = eaten >= asked.minus(MEAL_BEFORE_PROMPT)

    /**
     * Whether a synced weight answers a weigh-in shown at [asked], by the server's rule (`_weighed_lately`): measured that day or in
     * the 6 before, not later than [now], and one a person can have. A first sync also sends older ones.
     */
    fun answersWeighIn(asked: Instant, weight: HealthSample, zone: ZoneId, now: Instant): Boolean =
        weight.type == SampleType.WEIGHT && weight.fields["kg"] as Double in WeightInput.KG && weight.start <= now &&
            weight.start.atZone(zone).toLocalDate() > asked.atZone(zone).toLocalDate().minusDays(WEIGH_IN_EVERY)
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
