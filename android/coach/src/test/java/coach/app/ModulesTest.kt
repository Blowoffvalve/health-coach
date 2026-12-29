package coach.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ModulesTest {
    private fun without(vararg off: Module) = Modules(Modules.ALL.on - off.toSet())

    @Test
    fun `reads the server's switches, and one it doesn't mention is on`() {
        val answer = JSONObject("""{"glucose": false, "meals": true, "weigh_in": true, "walk": false}""")
        assertEquals(setOf(Module.MEALS, Module.WEIGH_IN, Module.SLEEP), Modules.parse(answer).on)
        assertEquals(Modules.ALL, Modules.parse(JSONObject()))
    }

    @Test
    fun `medicines and blood pressure are on only once the server says so`() {
        assertFalse(Module.MEDICATION in Modules.parse(JSONObject()))
        assertFalse(Module.BLOOD_PRESSURE in Modules.parse(JSONObject()))
        assertTrue(Module.BLOOD_PRESSURE in Modules.parse(JSONObject("""{"blood_pressure": true}""")))
        assertTrue(Module.MEDICATION in Modules.parse(JSONObject("""{"medication": true}""")))
    }

    @Test
    fun `blood pressure is asked for only by those who use it`() {
        val it = SampleType.BLOOD_PRESSURE.permission
        assertFalse(it in Sync.permissions(Modules.ALL))
        assertTrue(it in Sync.permissions(Modules(setOf(Module.BLOOD_PRESSURE))))
        for (type in listOf(SampleType.STEPS, SampleType.WEIGHT, SampleType.SPO2)) assertTrue(type.permission in Sync.permissions(Modules(emptySet())))
    }

    @Test
    fun `sync status names glucose and SpO2 only to someone whose device sends them`() {
        val none = Sync.listed(Modules.ALL, emptySet(), hasWatch = true)
        assertFalse(SampleType.SPO2 in none || SampleType.BLOOD_GLUCOSE in none || SampleType.BLOOD_PRESSURE in none)
        assertTrue(SampleType.WEIGHT in none)
        val both = Sync.listed(Modules.ALL, setOf("spo2", "blood_glucose"), hasWatch = true)
        assertTrue(SampleType.SPO2 in both && SampleType.BLOOD_GLUCOSE in both)
        assertFalse(SampleType.BLOOD_GLUCOSE in Sync.listed(Modules(emptySet()), setOf("blood_glucose"), hasWatch = true))
    }

    @Test
    fun `sync status names what a watch or band measures only to someone who has one, or whose phone sends it`() {
        val off = Modules(emptySet())
        assertEquals(listOf(SampleType.STEPS, SampleType.WEIGHT), Sync.listed(off, emptySet(), hasWatch = false))
        assertEquals(listOf(SampleType.STEPS, SampleType.SLEEP, SampleType.WEIGHT), Sync.listed(off, setOf("sleep"), hasWatch = false))
        assertTrue(Sync.listed(off, emptySet(), hasWatch = true).containsAll(
            listOf(SampleType.HEART_RATE, SampleType.RESTING_HEART_RATE, SampleType.HRV, SampleType.SLEEP, SampleType.EXERCISE, SampleType.CALORIES_BURNED)))
    }

    @Test
    fun `with everything on every screen opens`() {
        assertTrue(OpenScreen.entries.all(Modules.ALL::show))
    }

    @Test
    fun `a module that is off takes its screens with it, and home always opens`() {
        fun hidden(modules: Modules) = OpenScreen.entries.filterNot(modules::show).toSet()
        assertEquals(setOf(OpenScreen.CAMERA, OpenScreen.MEALS, OpenScreen.MISSED_MEAL), hidden(without(Module.MEALS)))
        assertEquals(setOf(OpenScreen.MISSED_MEAL), hidden(without(Module.GLUCOSE)))
        assertEquals(setOf(OpenScreen.WEIGHT), hidden(without(Module.WEIGH_IN)))
        assertEquals(emptySet<OpenScreen>(), hidden(without(Module.WALK, Module.SLEEP)))
        assertTrue(Modules(emptySet()).show(OpenScreen.HOME))
        assertFalse(Modules(emptySet()).missedMeals)
    }

    @Test
    fun `today's glucose warning replaces yesterday's`() {
        fun warning(id: Long) = ShadeRules.slot(CoachMessage(id, "flags", "About your glucose", "", OpenScreen.HOME))
        assertEquals(warning(1), warning(2))
    }
}
