package coach.app

import java.time.LocalDate
import kotlinx.coroutines.runBlocking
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

    private val thursday = LocalDate.of(2027, 1, 14)

    @Test
    fun `the phone's own numbers show before the server has said anything`() {
        val shown = DayActivity.of(PhoneReadings(thursday, steps = 2450, sleep = Found(410)), null)!!
        assertEquals(listOf("2,450 steps", null, "6 h 50 min of sleep", null), listOf(shown.stepsSoFar, shown.usualSteps, shown.lastNight, shown.usualSleep))
        assertNull(DayActivity.of(PhoneReadings(thursday, steps = 0, sleep = Found(null)), null)!!.lastNight)
        assertNull(DayActivity.of(PhoneReadings(thursday), null))
        assertNull(DayActivity.of(null, null))
    }

    @Test
    fun `the phone's numbers go before the server's, next to the server's usual`() {
        val server = activity(steps = 2000, usual = 3631, sameWeekday = true, sleep = 300, usualSleep = 417)
        val shown = DayActivity.of(PhoneReadings(thursday, steps = 2450, sleep = Found(410)), server)!!
        assertEquals(listOf("2,450 steps", "Usually about 3,600 on a Thursday", "6 h 50 min of sleep", "Usually about 7 h"),
            listOf(shown.stepsSoFar, shown.usualSteps, shown.lastNight, shown.usualSleep))
        assertEquals("No sleep recorded last night", DayActivity.of(PhoneReadings(thursday, steps = 0, sleep = Found(null)), server)!!.lastNight)
    }

    @Test
    fun `what the phone can't read is the server's`() {
        val server = activity(steps = 2000, sleep = 300)
        assertEquals("2,000 steps", DayActivity.of(PhoneReadings(thursday, sleep = Found(410)), server)!!.stepsSoFar)
        assertEquals("5 h of sleep", DayActivity.of(PhoneReadings(thursday, steps = 2450), server)!!.lastNight)
        // Offline, with only sleep allowed.
        val sleepOnly = DayActivity.of(PhoneReadings(thursday, sleep = Found(410)), null)!!
        assertEquals(listOf("…", "6 h 50 min of sleep"), listOf(sleepOnly.stepsSoFar, sleepOnly.lastNight))
    }

    @Test
    fun `after midnight nothing of what the server said yesterday is left`() {
        val server = activity(steps = 9000, usual = 3631, sameWeekday = true, sleep = 300, usualSleep = 417)
        val shown = DayActivity.of(PhoneReadings(thursday.plusDays(1), steps = 0, sleep = Found(null)), server)!!
        assertEquals(listOf("0 steps", null, null), listOf(shown.stepsSoFar, shown.usualSteps, shown.lastNight))
        assertNull(DayActivity.of(PhoneReadings(thursday.plusDays(1)), server))
    }

    @Test
    fun `Home is what the server says, and Full for anything this version doesn't know`() {
        assertEquals(HomeChoice(simple = true, name = "Rose"), HomeChoice.parse(JSONObject("""{"home": "simple", "name": "Rose"}""")))
        assertEquals(HomeChoice(simple = false, name = null), HomeChoice.parse(JSONObject("""{"home": "full", "name": null}""")))
        assertFalse(HomeChoice.parse(JSONObject("""{"home": "other", "name": null}""")).simple)
    }

    private class Picked(override var homeToSend: Boolean? = null) : HomeState

    @Test
    fun `a Home picked offline stays, and is sent before the server is asked`() = runBlocking {
        val state = Picked(homeToSend = true)
        var server = false
        assertTrue(runCatching { homeNow(state, { throw OutOfReachException() }, { HomeChoice(server) }) }.isFailure)
        assertEquals(true, state.homeToSend)
        assertEquals(HomeChoice(true), homeNow(state, { server = it }, { HomeChoice(server) }))
        assertNull(state.homeToSend)
        // Nothing waits any more, so a caregiver's change shows.
        assertEquals(HomeChoice(false), homeNow(state, { error("nothing to send") }, { HomeChoice(false) }))
    }

    @Test
    fun `a Home picked while the server answers isn't undone by that answer`() = runBlocking {
        val state = Picked()
        assertEquals(HomeChoice(true, "Rose"), homeNow(state, {}, { state.homeToSend = true; HomeChoice(false, "Rose") }))
        assertEquals(true, state.homeToSend)
    }

    @Test
    fun `no connection is said in plain words, never the technical reason`() = runBlocking {
        val failed = runCatching { CoachApi("http://localhost:1", "t").modules() }.exceptionOrNull()!!
        assertEquals("there's no connection", failed.reason())
        assertTrue(failed is OutOfReachException && failed.cause != null)
    }

    @Test
    fun `the Home page opens inside the app and leaving it closes the page`() {
        assertTrue(FeaturePages.shows("http://my-server:8765", "http://my-server:8765" + FeaturePages.FEATURES))
        assertFalse(FeaturePages.shows("http://my-server:8765", "http://my-server:8765/"))
    }
}
