package coach.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SimpleHomeTest {
    // 14 January 2027 is a Thursday.
    private fun activity(steps: Long = 0, usual: Long? = null, sameWeekday: Boolean = false, sleep: Int? = null, usualSleep: Int? = null) =
        DayActivity.parse(JSONObject().put("date", "2027-01-14")
            .put("steps", JSONObject().put("today", steps).put("usual", usual ?: JSONObject.NULL).put("same_weekday", sameWeekday))
            .put("sleep", JSONObject().put("minutes", sleep ?: JSONObject.NULL).put("usual", usualSleep ?: JSONObject.NULL)))

    @Test
    fun `steps are next to the usual for the weekday, or for all days if it says so`() {
        assertEquals("2,450 steps", activity(steps = 2450).stepsSoFar)
        assertEquals("1 step", activity(steps = 1).stepsSoFar)
        assertEquals("Usually about 3,600 on a Thursday", activity(usual = 3631, sameWeekday = true).usualSteps)
        assertEquals("Usually about 3,600 a day, counting all weekdays", activity(usual = 3631).usualSteps)
        assertEquals("Usually about 40 on a Thursday", activity(usual = 42, sameWeekday = true).usualSteps)
        assertNull(activity(steps = 2450).usualSteps)
    }

    @Test
    fun `last night's sleep is next to the usual night`() {
        assertEquals("6 h 50 min of sleep", activity(sleep = 410).lastNight)
        assertEquals("7 h of sleep", activity(sleep = 420).lastNight)
        assertEquals("45 min of sleep", activity(sleep = 45).lastNight)
        assertEquals("Usually about 7 h", activity(sleep = 410, usualSleep = 417).usualSleep)
        assertNull(activity(sleep = 410).usualSleep)
    }

    @Test
    fun `a night that isn't there is said only to someone whose sleep is recorded`() {
        assertEquals("No sleep recorded last night", activity(usualSleep = 420).lastNight)
        assertNull(activity().lastNight)
    }

    @Test
    fun `Home is what the server says, and Full for anything this version doesn't know`() {
        assertEquals(HomeChoice(simple = true, name = "Rose"), HomeChoice.parse(JSONObject("""{"home": "simple", "name": "Rose"}""")))
        assertEquals(HomeChoice(simple = false, name = null), HomeChoice.parse(JSONObject("""{"home": "full", "name": null}""")))
        assertFalse(HomeChoice.parse(JSONObject("""{"home": "other", "name": null}""")).simple)
    }

    @Test
    fun `the Home page opens inside the app and leaving it closes the page`() {
        assertTrue(FeaturePages.shows("http://my-server:8765", "http://my-server:8765" + FeaturePages.HOME))
        assertFalse(FeaturePages.shows("http://my-server:8765", "http://my-server:8765/"))
    }
}
