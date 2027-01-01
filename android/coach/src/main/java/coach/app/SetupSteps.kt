package coach.app

import android.content.Context
import android.os.Build
import java.time.Instant

/**
 * What a phone needs before the coach works on it, one step per screen (#132). [title] and [why] are the step's line in the list.
 * [wire]: the server's name for it, which the admin follows.
 */
enum class SetupStep(val wire: String, val title: String, val why: String) {
    HEALTH("health", "Health readings", "Let the app read them"),
    BACKGROUND("background", "Running in the background", "So reminders come on time"),
    NOTIFICATIONS("notifications", "Notifications", "So reminders can show"),
    FULL_SCREEN("full_screen", "Medicine alarm on a locked phone", "So you see it without unlocking"),
    SAMSUNG_BATTERY("samsung_battery", "Samsung's battery saver", "So it leaves the app alone"),
    SAMSUNG_HEALTH("samsung_health", "Samsung Health", "Share its readings with the app"),
    WATCH_HELP("watch_help", "Help from the watch", "SOS and falls"),
    BLOOD_PRESSURE("blood_pressure", "Blood pressure", "Check that a reading arrives");

    /** On every phone. The report's own settings tell the server about these ([PhoneReport]). */
    val always: Boolean get() = this <= NOTIFICATIONS

    /** Only for someone whose watch has sent something: nobody is asked whether they wear one (ADR 0009). */
    val forWatch: Boolean get() = this == WATCH_HELP || this == BLOOD_PRESSURE

    companion object {
        fun ofWire(wire: String): SetupStep? = entries.firstOrNull { it.wire == wire }
    }
}

/**
 * What Samsung Health has written to this phone since it was paired. Not what was there before: Android copies old readings to a new
 * phone, and those don't say that Samsung Health shares anything on this one.
 */
data class Arrived(val samsungHealth: Boolean = false, val watch: Boolean = false, val bloodPressure: Boolean = false) {
    /** With what a sync has just sent. [pairedAt] is null on a phone paired before this was kept. */
    fun with(samples: List<HealthSample>, pairedAt: Instant?): Arrived {
        val new = samples.filter { it.source == OpenScreen.SAMSUNG_HEALTH.app && (pairedAt == null || it.written != null && it.written >= pairedAt) }
        return Arrived(samsungHealth || new.isNotEmpty(), watch || new.any { it.device == "watch" },
            bloodPressure || new.any { it.type == SampleType.BLOOD_PRESSURE })
    }
}

/**
 * How far this phone is set up. [health] is null when Health Connect didn't answer. [said]: the steps the person says are done, as the
 * app can't check them. [withBloodPressure]: the feature is on.
 */
data class PhoneSetup(
    val health: HealthAccess?,
    val batteryExempt: Boolean,
    val canNotify: Boolean,
    /** Null while no medicine alarm is to fill the screen: no such feature, or turned off. */
    val canFillScreen: Boolean?,
    val isSamsung: Boolean,
    val arrived: Arrived,
    val said: Set<SetupStep>,
    val withBloodPressure: Boolean,
) {
    /** The steps that show, in order, and whether each is done. */
    val steps: Map<SetupStep, Boolean> = SetupStep.entries.filter(::shows).associateWith(::isDone)

    /** The steps still to do. */
    val left: List<SetupStep> get() = steps.filterValues { !it }.keys.toList()

    /** The steps the watch has just added to the list: none any more once one of them is done. */
    val newForWatch: List<SetupStep> get() = steps.keys.filter { it.forWatch }.takeIf { all -> all.none { steps.getValue(it) } }.orEmpty()

    private fun shows(step: SetupStep) = when (step) {
        SetupStep.HEALTH, SetupStep.BACKGROUND, SetupStep.NOTIFICATIONS -> true
        SetupStep.FULL_SCREEN -> canFillScreen != null
        SetupStep.SAMSUNG_BATTERY, SetupStep.SAMSUNG_HEALTH -> isSamsung
        SetupStep.WATCH_HELP -> arrived.watch
        SetupStep.BLOOD_PRESSURE -> arrived.watch && withBloodPressure
    }

    private fun isDone(step: SetupStep) = when (step) {
        SetupStep.HEALTH -> health != null && health.background && health.types.values.all { it }
        SetupStep.BACKGROUND -> batteryExempt
        SetupStep.NOTIFICATIONS -> canNotify
        SetupStep.FULL_SCREEN -> canFillScreen == true
        SetupStep.SAMSUNG_BATTERY, SetupStep.WATCH_HELP -> step in said
        SetupStep.SAMSUNG_HEALTH -> arrived.samsungHealth
        SetupStep.BLOOD_PRESSURE -> arrived.bloodPressure
    }

    /** What the app may not read yet, as "sleep and reading in the background"; null when that is everything or nothing. */
    val stillOff: String? get() {
        val access = health ?: return null
        if (access.types.values.none { it }) return null
        val off = access.types.filterValues { !it }.keys.map { type -> type.label.takeIf { it == "HRV" } ?: type.label.replaceFirstChar(Char::lowercase) } +
            listOfNotNull("reading in the background".takeIf { !access.background })
        return if (off.size < 2) off.firstOrNull() else off.dropLast(1).joinToString(", ") + " and " + off.last()
    }

    /** What comes once [step] is done, or left for later: null is the last screen, which names what is left. */
    fun after(step: SetupStep): SetupStep? = left.firstOrNull { it > step }

    companion object {
        suspend fun of(context: Context, modules: Modules): PhoneSetup {
            val settings = Settings(context)
            return PhoneSetup(
                health = HealthAccess.read(context, modules),
                batteryExempt = PhoneReport.isBatteryExempt(context),
                canNotify = CoachNotifications.canPost(context),
                canFillScreen = DoseAlarm.mayFillScreen(context).takeIf { Module.MEDICATION in modules && DoseReminders.plan(context)?.fullScreen == true },
                isSamsung = isSamsung(Build.MANUFACTURER),
                arrived = settings.arrived,
                said = settings.setupSaid,
                withBloodPressure = Module.BLOOD_PRESSURE in modules,
            )
        }

        fun isSamsung(maker: String) = maker.trim().equals("samsung", ignoreCase = true)
    }
}
