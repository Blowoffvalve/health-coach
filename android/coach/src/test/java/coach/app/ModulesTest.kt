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
    fun `medicines are on only once the server says so`() {
        assertFalse(Module.MEDICATION in Modules.parse(JSONObject()))
        assertTrue(Module.MEDICATION in Modules.parse(JSONObject("""{"medication": true}""")))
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
