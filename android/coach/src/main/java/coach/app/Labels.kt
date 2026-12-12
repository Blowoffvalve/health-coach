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

    /** Where today's target comes from, for the home screen; null when there is no target yet. */
    fun budgetBasis(budget: Budget): String? {
        val burn = budget.burn ?: return null
        return when (budget.basis) {
            "fitbit" -> "Target from Fitbit: about %,d kcal burned by the end of today".format(burn)
            "profile" -> "Target from your profile's estimate of %,d kcal a day: no recent Fitbit burn".format(burn)
            else -> null
        }
    }

    /** "Work: read 12 min ago", with why its busy times may be out of date when they may be. */
    fun calendar(c: CalendarStatus, now: Instant): String {
        val read = c.lastOk?.let { "read ${ago(it, now)}" } ?: "not read yet"
        val failed = c.error?.let { "; last try failed: $it" } ?: ""
        val stale = if (c.stale && c.lastOk != null) ". Busy times may be out of date." else ""
        return "${c.name}: $read$failed$stale"
    }

    /** Friendly names for the apps that write to Health Connect; anything else shows its package name. */
    fun source(packageName: String): String = when {
        packageName == "com.google.android.apps.fitness" || packageName == "com.fitbit.FitbitMobile" -> "Fitbit"
        packageName == "com.abbott.lingo.wellness" -> "Lingo"
        // The phone's own step counter writes as com.android.healthconnect.phone.<device id>.
        packageName == "android" || packageName.startsWith("com.android.healthconnect.phone") -> "Phone"
        else -> packageName
    }
}
