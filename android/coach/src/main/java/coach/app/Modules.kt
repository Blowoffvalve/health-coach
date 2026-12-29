package coach.app

import org.json.JSONObject

/** A set of features a circle can switch off. [wire] is the server's name for it. */
enum class Module(val wire: String) {
    GLUCOSE("glucose"),
    MEALS("meals"),
    WEIGH_IN("weigh_in"),
    WALK("walk"),
    SLEEP("sleep"),
    MEDICATION("medication"),
    BLOOD_PRESSURE("blood_pressure"),
}

/** The modules switched on. The screens and settings of the others are hidden; their data stays on the server. */
data class Modules(val on: Set<Module>) {
    operator fun contains(module: Module) = module in on

    /** Whether missed meals are asked about: that takes glucose to see the rise and meals to log it. */
    val missedMeals: Boolean get() = Module.GLUCOSE in on && Module.MEALS in on

    /** Whether a notification or shortcut may open [screen]; otherwise it opens Home. */
    fun show(screen: OpenScreen): Boolean = when (screen) {
        OpenScreen.HOME, OpenScreen.GOOGLE_HEALTH, OpenScreen.SAMSUNG_HEALTH -> true
        OpenScreen.CAMERA, OpenScreen.MEALS -> Module.MEALS in on
        OpenScreen.WEIGHT -> Module.WEIGH_IN in on
        OpenScreen.MISSED_MEAL -> missedMeals
    }

    companion object {
        /** Until the server says, and with a server that has no switches: everything there was before there were any. */
        val ALL = Modules(Module.entries.toSet() - Module.MEDICATION - Module.BLOOD_PRESSURE)

        /** `GET /settings/modules`. One the server doesn't mention is as in [ALL]. */
        fun parse(o: JSONObject) = Modules(Module.entries.filter { o.optBoolean(it.wire, it in ALL) }.toSet())
    }
}
