package coach.app

import java.time.Duration
import java.time.Instant

/** Wording for times and glucose values on screen. */
object Labels {
    /**
     * Lingo writes to Health Connect only between 55 and 200 mg/dL, so a stored 200 may have been higher.
     * Half a unit of slack covers the mmol/L round trip inside Health Connect.
     */
    const val GLUCOSE_CEILING = 200.0

    fun glucose(mgDl: Double): String =
        if (mgDl >= GLUCOSE_CEILING - 0.5) "200 or higher" else Math.round(mgDl).toString()

    /** What Home says after pairing, while all of this phone's health data goes to the server. */
    const val FIRST_SYNC = "Sending this phone's health history. This can take 20 minutes or more. You can use the app or close it meanwhile."

    /** "as of 3 h ago": glucose arrives about 3 h late and must not read as live. */
    fun glucoseAge(time: Instant, now: Instant): String = "as of ${ago(time, now)}"

    fun ago(time: Instant, now: Instant): String {
        val d = Duration.between(time, now)
        return when {
            d < Duration.ofMinutes(1) -> "just now"
            d < Duration.ofHours(1) -> "${d.toMinutes()} min ago"
            d < Duration.ofHours(48) -> "${d.toHours()} h ago"
            else -> "${d.toDays()} days ago"
        }
    }

    /**
     * What a meal is called in lists and on tiles: its caption, else its dishes. Once the user has corrected the
     * estimate, the dishes: a caption from before may name the wrong food.
     */
    fun meal(meal: Meal): String =
        meal.caption?.takeIf { meal.notes.isEmpty() } ?: meal.items.joinToString(", ") { it.name }

    /** Why a meal's total isn't what its items add up to, with both numbers, so that it doesn't read as a wrong sum; null if it is. */
    fun totalByHand(meal: Meal): String? {
        val sum = meal.items.sumOf { it.kcal }
        return if (sum == meal.totalKcal) null
        else "You set the total to %,d kcal. The items add up to %,d kcal. If you change an item, the total becomes their sum.".format(meal.totalKcal, sum)
    }

    /** One of the meal times the coach uses: "Lunch: 11:35–13:35, asks at 13:05 (learned)". */
    fun mealWindow(w: MealWindow): String {
        val hhmm = MealWindow.HHMM
        val asks = w.ask?.let { ", asks at ${it.format(hhmm)}" } ?: ""
        return "${w.name.replaceFirstChar { it.uppercase() }}: ${w.start.format(hhmm)}–${w.end.format(hhmm)}$asks" +
            when {
                w.fromGlucose -> " (learned, partly from your glucose)"
                w.learned -> " (learned)"
                else -> " (your time)"
            }
    }

    /** The server learns meal times once meals are logged, or seen in glucose, on this many days within the last 4 weeks (engine.LEARN_DAYS). */
    const val LEARN_DAYS = 14

    /**
     * Above the meal times: whether the times the coach uses are learned (any is) and, if not, how far learning has
     * got. Days with a meal only glucose showed count too, and are said to.
     */
    fun mealTimes(times: MealTimes): String {
        val inUse = times.current.orEmpty()
        val days = times.eatenDays
        val seen = if (days > times.historyDays) "Meals logged, or seen as a rise in your glucose," else "Meals logged"
        return when {
            inUse.any { it.fromGlucose } ->
                "Learned from the meals you logged and the rises in your glucose, on $days days in the last 4 weeks."
            inUse.any { it.learned } -> "Learned from the meals you logged on ${times.historyDays} days in the last 4 weeks."
            days < LEARN_DAYS -> "$seen on $days of the $LEARN_DAYS days the coach needs (in 4 weeks) to learn when you eat."
            else -> "$seen on $days days in the last 4 weeks, none often enough at one time to learn from yet."
        }
    }

    /** Where today's target comes from, for the home screen; null when there is no target yet. [hasWatch]: something could have measured it. */
    fun budgetBasis(budget: Budget, hasWatch: Boolean): String? {
        val burn = budget.burn ?: return null
        return when (budget.basis) {
            "fitbit" -> "Target from your measured calories: about %,d kcal burned by the end of today".format(burn)
            "profile" -> "Target from your profile's estimate of %,d kcal a day".format(burn) + if (hasWatch) ": none measured recently" else ""
            else -> null
        }
    }

    fun steps(count: Long): String = if (count == 1L) "1 step" else "%,d steps".format(count)

    /**
     * Under Home's steps: how fresh they are, null with nothing to say. [at]: when the server sent them, null for the phone's own.
     * [stepsDelay]: how late their device's steps are, if they have one the server knows.
     */
    fun stepsFrom(at: String?, stepsDelay: String?): String? =
        listOfNotNull(at?.let { "From the server at $it." }, stepsDelay?.let { "Steps reach the phone $it late." }).ifEmpty { null }?.joinToString(" ")

    /** What the set sleep times do. [hasWatch]: a watch or band sends their sleep. */
    fun quietHours(hasWatch: Boolean): String =
        "The coach never messages you while you sleep. " +
            (if (hasWatch) "Last night's sleep only arrives after you wake, so between" else "Between") +
            " these times it stays quiet unless your steps show you're up. Prompts that come due while you " +
            "sleep are skipped; summaries wait until you wake."

    /** Where a weight came from ([Weight.source]). */
    fun weightFrom(source: String?): String =
        if (source == null) "typed in" else "from ${source(source).takeIf { it != source } ?: "another app"}"

    /** Friendly names for the apps that write to Health Connect; anything else shows its package name. */
    fun source(packageName: String): String = when {
        packageName == "com.google.android.apps.fitness" || packageName == "com.fitbit.FitbitMobile" -> "Fitbit"
        packageName == "com.abbott.lingo.wellness" -> "Lingo"
        packageName == "com.sec.android.app.shealth" -> "Samsung Health"
        packageName == "com.withings.wiscale2" -> "Withings"
        // The phone's own step counter writes as com.android.healthconnect.phone.<device id>.
        packageName == "android" || packageName.startsWith("com.android.healthconnect.phone") -> "Phone"
        else -> packageName
    }
}
