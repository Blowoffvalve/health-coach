package coach.app

import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MeasuringTest {
    private val now = Instant.parse("2027-01-14T09:30:00Z")
    private val day = LocalDate.of(2027, 1, 14)

    private fun reminder(id: String = "pressure-2027-01-14T09:00", state: String = "open", page: String = "\"/people/mine/blood-pressure/readings/add\"", canSkip: Boolean = true) =
        """{"id": "$id", "title": "Measure your blood pressure", "detail": "Sit still for 5 minutes, then use your cuff.", "state": "$state",
            "button": "Type in the reading", "page": $page, "can_skip": $canSkip, "step": 2, "sound": null, "until": "2027-01-15T00:00:00.000Z"}"""

    private fun plan(vararg reminders: String) = DosePlan.parse(JSONObject(
        """{"name": null, "show_name": true, "after": "2027-01-14T09:00:00.000Z", "medicines": [], "doses": [],
            "measuring": {"on": true, "reminders": [${reminders.joinToString()}]}}""")).measuring

    private val NOTHING = MedicinesToday.NONE
    private val dose = Dose("1-202701140900", "Amlodipine", "5 mg", OffsetDateTime.parse("2027-01-14T09:00:00Z"), taken = false, canAnswer = true)

    private fun shown(medicines: MedicinesToday, vararg reminders: String, showName: Boolean = true, skips: Map<String, Boolean> = emptyMap()) =
        ReminderWords.homeScreen(medicines, emptySet(), showName, day, plan(*reminders).at(now, skips), hasMedicines = false)

    @Test
    fun `a server from before these has none`() {
        val plan = DosePlan.parse(JSONObject("""{"name": null, "show_name": true, "after": "2027-01-14T09:00:00.000Z", "medicines": [], "doses": []}"""))
        assertEquals(MeasurePlan.NONE, plan.measuring)
    }

    @Test
    fun `it goes at the end of its day, also without the server`() {
        assertEquals(1, plan(reminder()).at(now, emptyMap()).size)
        assertEquals(0, plan(reminder()).at(Instant.parse("2027-01-15T00:00:00Z"), emptyMap()).size)
    }

    @Test
    fun `putting it off counts at once, and can be taken back`() {
        val id = "pressure-2027-01-14T09:00"
        val skipped = plan(reminder()).at(now, mapOf(id to true)).single()
        assertEquals("We'll remind you later" to MeasureReminder.State.SKIPPED, skipped.title to skipped.state)
        assertNull(skipped.button)
        assertEquals(MeasureReminder.State.OPEN, plan(reminder(state = "skipped")).at(now, mapOf(id to false)).single().state)
        // One about the cuff has no such answer.
        assertEquals(MeasureReminder.State.OPEN, plan(reminder(canSkip = false)).at(now, mapOf(id to true)).single().state)
    }

    @Test
    fun `an answer changed while the last was on its way is still sent`() {
        val sent = mapOf("a" to true, "b" to true)
        assertEquals(mapOf("b" to false), Skips.arrived(mapOf("a" to true, "b" to false), sent))
        assertEquals(sent, Skips.parse(Skips.text(sent)))
        val report = DoseReport.json(emptyList(), ZoneId.of("UTC"), mapOf("a" to true))
        assertEquals("""[{"reminder":"a","skipped":true}]""", report.getJSONArray("skipped").toString())
    }

    @Test
    fun `the home screen shows a dose first, then what is to be measured, then what was done`() {
        val both = shown(MedicinesToday(listOf(dose), emptyList()), reminder())
        assertEquals("9 am: Amlodipine" to "5 mg. 1 more after this", both.title to both.detail)
        assertNull(both.measure)
        assertEquals("Measure your blood pressure", shown(NOTHING, reminder()).title)
        assertEquals("Measure your blood pressure", shown(MedicinesToday(listOf(dose.copy(taken = true)), emptyList()), reminder()).title)
        assertEquals("cuff-1", shown(NOTHING, reminder(state = "done"), reminder(id = "cuff-1")).measure?.id)
        assertEquals("Nothing to do now", shown(NOTHING).title)
    }

    @Test
    fun `with names hidden it says only how much there is to do`() {
        val hidden = shown(NOTHING, reminder(), showName = false)
        assertEquals("1 thing to do" to "", hidden.title to hidden.detail)
        assertEquals("2 things to do", shown(MedicinesToday(listOf(dose), emptyList()), reminder(), showName = false).title)
        assertEquals("Done", shown(NOTHING, reminder(state = "done"), showName = false).title)
    }

    private val silent = """{"id": "device-2027-01-14", "title": "Your watch isn't sending readings", "detail": "The last one was at 9 pm yesterday.",
        "state": "open", "button": "Open Samsung Health", "page": null, "app": "samsung_health", "can_skip": true, "later": "Remind me later",
        "if_tapped": {"title": "We'll remind you this evening", "detail": "If your watch sends readings before then, we won't."},
        "plain": true, "step": 2, "sound": null, "until": "2027-01-15T00:00:00.000Z"}"""

    @Test
    fun `a silent watch opens the app it syncs with, and is put off in the server's words`() {
        val there = plan(silent).at(now, emptyMap()).single()
        assertEquals("com.sec.android.app.shealth", there.app?.app)
        assertEquals("Remind me later", there.skipButton)
        val later = plan(silent).at(now, mapOf(there.id to true)).single()
        assertEquals("We'll remind you this evening" to "If your watch sends readings before then, we won't.", later.title to later.detail)
        assertEquals(MeasureReminder.State.SKIPPED to "Undo", later.state to later.skipButton)
        assertNull(later.button)
        assertNull(later.app)
    }

    @Test
    fun `measuring is put off in the server's words too, and the evening's reminder is another one`() {
        val morning = JSONObject(reminder()).put("later", "Remind me later").put("until", "2027-01-14T19:00:00.000Z")
            .put("if_tapped", JSONObject().put("title", "We'll remind you this evening").put("detail", "If a reading arrives before then, we won't."))
        val evening = JSONObject(reminder(id = "pressure-2027-01-14T09:00-evening")).put("later", "Remind me tomorrow")
        val skips = mapOf("pressure-2027-01-14T09:00" to true)
        assertEquals("Remind me later", plan(morning.toString()).at(now, emptyMap()).single().skipButton)
        val later = plan(morning.toString()).at(now, skips).single()
        assertEquals("We'll remind you this evening" to "Undo", later.title to later.skipButton)
        assertEquals(0, plan(morning.toString()).at(Instant.parse("2027-01-14T19:00:00Z"), skips).size)
        val back = plan(evening.toString()).at(Instant.parse("2027-01-14T19:00:00Z"), skips).single()
        assertEquals(MeasureReminder.State.OPEN to "Remind me tomorrow", back.state to back.skipButton)
    }

    @Test
    fun `undone without a connection it says again what it was about`() {
        val putOff = JSONObject(silent).put("state", "skipped").put("title", "We'll remind you this evening").put("button", JSONObject.NULL).put("app", JSONObject.NULL)
            .put("later", JSONObject.NULL).put("if_tapped", JSONObject().put("title", "Your watch isn't sending readings").put("detail", "The last one was at 9 pm yesterday.")).toString()
        val again = plan(putOff).at(now, mapOf("device-2027-01-14" to false)).single()
        assertEquals("Your watch isn't sending readings" to MeasureReminder.State.OPEN, again.title to again.state)
    }

    @Test
    fun `a silent watch is shown in full also with names hidden`() {
        assertEquals("Your watch isn't sending readings", shown(NOTHING, silent, showName = false).title)
        assertEquals("The last one was at 9 pm yesterday.", shown(NOTHING, silent, showName = false).detail)
        assertEquals("We'll remind you this evening", shown(NOTHING, silent, showName = false, skips = mapOf("device-2027-01-14" to true)).title)
        assertEquals("2 things to do", shown(MedicinesToday(listOf(dose), emptyList()), silent, showName = false).title)
    }

    @Test
    fun `an app this version doesn't know is no other screen`() {
        val unknown = plan(silent.replace("samsung_health", "ring_app")).reminders.single()
        assertNull(unknown.app)
        assertNull(unknown.button)
    }

    @Test
    fun `an older server's reminder to measure keeps its button`() {
        assertEquals("Remind me later", plan(reminder()).reminders.single().skipButton)
        assertNull(plan(reminder(canSkip = false)).reminders.single().skipButton)
    }

    @Test
    fun `it tells the server what it can show`() {
        assertEquals("""["device"]""", DoseReport.json(emptyList(), ZoneId.of("UTC")).getJSONArray("shows").toString())
    }

    @Test
    fun `it opens only the owner's own pages`() {
        assertTrue(FeaturePages.isMine("/people/mine/blood-pressure/watch"))
        for (page in listOf("@evil.example/people/mine/", "/people/3/medicines", "/people/mine/../3", "//evil.example", "/people/mine/x?y=1", ""))
            assertFalse(page, FeaturePages.isMine(page))
        assertNull(plan(reminder(page = "\"https://evil.example\"")).reminders.single().page)
    }
}
