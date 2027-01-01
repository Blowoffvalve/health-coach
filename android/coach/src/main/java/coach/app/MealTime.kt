package coach.app

import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * When a meal was eaten, on the screen that corrects it: [opened] then, so that "today" keeps its meaning past midnight. The time can move within today
 * and yesterday. An older meal, which a refused change can open days later, keeps its time: those two words would put it on the wrong day.
 */
class MealTime(eaten: OffsetDateTime, private val opened: ZonedDateTime) {
    private val here = eaten.atZoneSameInstant(opened.zone)
    private val today = opened.toLocalDate()

    val isYesterday: Boolean = here.toLocalDate() == today.minusDays(1)

    val canChange: Boolean = isYesterday || here.toLocalDate() == today

    val hour: String = "%02d".format(here.hour)
    val minute: String = "%02d".format(here.minute)

    /** "Friday 4 December, 1:15 pm". */
    val shown: String = here.format(DAY) + ", " + Words.clock(here.toOffsetDateTime())

    /** The time as typed; null if it isn't one, or can't be changed. */
    fun typed(yesterday: Boolean, hour: String, minute: String): ZonedDateTime? {
        val h = hour.toIntOrNull()?.takeIf { it in 0..23 }
        val m = minute.toIntOrNull()?.takeIf { it in 0..59 }
        if (!canChange || h == null || m == null) return null
        return today.minusDays(if (yesterday) 1 else 0).atTime(LocalTime.of(h, m)).atZone(opened.zone)
    }

    companion object {
        private val DAY = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)

        /** What is wrong with a [typed] time, which the server would refuse; null if nothing. */
        fun problem(typed: ZonedDateTime?, now: ZonedDateTime): String? = when {
            typed == null -> "Enter the time as hours (0–23) and minutes."
            typed.isAfter(now.plusMinutes(1)) -> "That's later than now."
            // The screen was open past midnight.
            typed.toLocalDate() < now.toLocalDate().minusDays(1) -> "Enter a time today or yesterday."
            else -> null
        }
    }
}
