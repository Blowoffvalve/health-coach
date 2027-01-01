package coach.app

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Thursday 14 January 2027 in Lagos (UTC+1): Amlodipine at 8 pm, with the times reminders start with. */
class DosePlanTest {
    private val lagos = ZoneId.of("Africa/Lagos")
    private val due = Instant.parse("2027-01-14T19:00:00Z")
    private val id = "1-202701142000"
    private val ladder = "[[1,0],[2,10],[3,20],[4,30],[4,40],[4,60]]"

    private fun plan(steps: String = ladder, missedAfter: Int = 70, doses: String = "", after: String = "2027-01-14T12:00:00.000Z", weekdays: String = "1234567", times: String = "20:00", showName: Boolean = true) =
        DosePlan.parse(JSONObject("""{"name": "Rose", "show_name": $showName, "after": "$after", "doses": [$doses], "medicines": [{"id": 1, "name": "Amlodipine",
            "strength": "5 mg", "how_many": "1 tablet", "weekdays": "$weekdays", "times": [${times.split(",").joinToString(",") {
                """{"time": "$it", "steps": $steps, "missed_after": $missedAfter, "say": ["It’s time for your evening tablet: Amlodipine, one tablet."]}"""
            }}]}]}"""))

    private fun known(answer: String = "null", asked: Boolean = true, at: String = "null") =
        """{"id": "$id", "due": "2027-01-14T19:00:00.000Z", "answer": $answer, "answered_at": $at, "asked": $asked}"""

    private fun min(minutes: Int) = due + Duration.ofMinutes(minutes.toLong())

    /** A phone that is woken only when it asked to be. */
    private inner class Phone(var plan: DosePlan, var now: Instant, var zone: ZoneId = lagos, var records: Map<String, DoseRecord> = emptyMap()) {
        val clock get() = DoseClock(plan, records, zone)
        val heard = mutableListOf<Pair<Long, Int>>()

        fun look() {
            clock.reminding(now).filter { it.isNew }.forEach { heard += Duration.between(due, now).toMinutes() to it.step }
            records = clock.fired(now)
        }

        fun until(end: Instant): Phone {
            while (true) {
                val next = clock.next(now)?.first ?: return this
                if (next > end) { now = end; return this }
                now = next
                look()
            }
        }

        fun answer(taken: Boolean) { records = clock.answered(id, taken, now)!! }
    }

    private val all = listOf(0L to 1, 10L to 2, 20L to 3, 30L to 4, 40L to 4, 60L to 4)

    @Test
    fun `an unanswered dose goes through every step in order, without the server`() {
        val phone = Phone(plan(), min(-300)).until(min(300))
        assertEquals(all, phone.heard)
        assertEquals(emptyList<Reminding>(), phone.clock.reminding(min(70)))
        assertEquals(id, phone.clock.today(min(300)).doses.single().id)
    }

    /** 8 pm was changed to [time] from tomorrow on; 8 pm counts until [last]. */
    private fun changed(time: String, last: String, doses: String = "", after: String = "2027-01-14T12:00:00.000Z") = DosePlan.parse(JSONObject(
        """{"name": "Rose", "show_name": true, "after": "$after", "doses": [$doses], "medicines": [{"id": 1, "name": "Amlodipine",
            "strength": "5 mg", "how_many": "1 tablet", "weekdays": "1234567", "times": [
            {"time": "$time", "from": "2027-01-15", "steps": $ladder, "missed_after": 70, "say": ["New."]},
            {"time": "20:00", "until": "$last", "steps": $ladder, "missed_after": 70, "say": ["Old."]}]}]}"""))

    @Test
    fun `after a change of times, today keeps the old one and tomorrow has only the new one, without the server`() {
        val phone = Phone(changed("08:00", "2027-01-14"), min(-300)).until(min(300))
        assertEquals(all, phone.heard)
        assertEquals("1-202701150800", phone.clock.today(min(300)).next.single().id)
        phone.until(min(60 * 48))
        assertEquals(setOf(id, "1-202701150800", "1-202701160800"), phone.records.keys)
    }

    @Test
    fun `a dose already due when its time is changed goes on through its steps`() {
        val phone = Phone(plan(), min(-1)).until(min(15))
        phone.plan = changed("21:00", "2027-01-14", doses = known(), after = "2027-01-14T19:15:00.000Z")
        assertEquals(all, phone.until(min(300)).heard)
        assertEquals("1-202701152100", phone.clock.today(min(300)).next.single().id)
    }

    @Test
    fun `an answer ends them, and undo goes on with the steps that are left`() {
        val phone = Phone(plan(), min(-1)).until(min(25))
        phone.answer(true)
        assertEquals(HeldAnswer(true, min(25), Steps.SOUND), phone.records[id]!!.answer)
        assertEquals(emptyList<Reminding>(), phone.clock.reminding(min(31)))
        assertTrue(phone.clock.today(min(26)).doses.single().taken)
        phone.until(min(32))
        phone.answer(false)
        phone.look()
        assertEquals(all, phone.until(min(200)).heard.map { if (it.first == 32L) 30L to it.second else it })
    }

    @Test
    fun `an answer that came to the server another way ends them too`() {
        val phone = Phone(plan(), min(-1)).until(min(25))
        phone.plan = plan(doses = known("\"taken\"", asked = false, at = "\"2027-01-14T19:24:00.000Z\""), after = "2027-01-14T19:25:00.000Z")
        assertEquals(3, phone.until(min(200)).heard.size)
        phone.plan = plan(doses = known("\"not_taken\"", asked = false, at = "\"2027-01-14T19:24:00.000Z\""), after = "2027-01-14T19:25:00.000Z")
        assertEquals(emptyList<Dose>(), phone.clock.today(min(26)).doses)
    }

    @Test
    fun `an undo without a connection goes on reminding, though the server still thinks it was taken`() {
        val phone = Phone(plan(doses = known("\"taken\"", asked = false, at = "\"2027-01-14T19:01:00.000Z\""), after = "2027-01-14T19:01:30.000Z"), min(2),
            records = mapOf(id to DoseRecord(id, due, 1, 1, 0)))
        assertNull(phone.clock.next(min(2))?.takeIf { it.first < min(60) })
        phone.answer(false)
        assertEquals(all.drop(1), phone.until(min(100)).heard)
    }

    @Test
    fun `a sound that is moved to straight away while a dose is already due still makes itself heard, once`() {
        val phone = Phone(plan(), min(-1)).until(min(2))
        assertEquals(listOf(0L to 1), phone.heard)
        phone.plan = plan("[[1,0],[3,0],[4,10],[4,20],[4,40]]", 50)
        phone.look()
        phone.look()
        assertEquals(listOf(0L to 1, 2L to 3, 10L to 4, 20L to 4, 40L to 4), phone.until(min(200)).heard)
    }

    @Test
    fun `after a restart only the step it is at makes itself heard, and nothing starts twice`() {
        val phone = Phone(plan(), min(-1)).until(min(12))
        // Off from here.
        phone.now = min(45)
        phone.look()
        assertEquals(listOf(0L to 1, 10L to 2, 45L to 4), phone.heard)
        phone.look()
        assertEquals(3, phone.heard.size)
        assertEquals(listOf(4 to false), phone.clock.reminding(min(46)).map { it.step to it.isNew })
        assertEquals(60L to 4, phone.until(min(200)).heard.last())
    }

    @Test
    fun `a dose whose reminder couldn't begin within the hour is listed but not asked for late`() {
        val phone = Phone(plan(), min(-1))
        phone.now = min(61)
        phone.look()
        assertEquals(emptyList<Pair<Long, Int>>(), phone.heard)
        assertFalse(phone.clock.today(min(61)).doses.single().taken)
    }

    @Test
    fun `one nobody is asked about any more isn't reminded of`() {
        val phone = Phone(plan(doses = known(asked = false), after = "2027-01-14T19:01:00.000Z"), min(2)).until(min(100))
        assertEquals(emptyList<Pair<Long, Int>>(), phone.heard)
    }

    @Test
    fun `doses go on for weeks without the server, on their days only`() {
        val phone = Phone(plan(weekdays = "14", times = "08:00,20:00"), due - Duration.ofHours(6))
        val dues = generateSequence(phone.clock.today(phone.now).next.single()) { phone.clock.today(it.due.toInstant()).next.single() }.take(5).toList()
        assertEquals(listOf("2027-01-14T20:00", "2027-01-18T08:00", "2027-01-18T20:00", "2027-01-21T08:00", "2027-01-21T20:00"), dues.map { "${it.due.toLocalDateTime()}" })
        assertEquals("1-202702011200".length, id.length)
        phone.now = due + Duration.ofDays(18)
        assertEquals(1, phone.clock.reminding(phone.now + Duration.ofMinutes(1)).size)
    }

    @Test
    fun `flying west after a dose doesn't ask for it twice, and later ones follow the clock there`() {
        val phone = Phone(plan(), min(-1)).until(min(5))
        phone.answer(true)
        phone.zone = ZoneId.of("America/New_York")
        val next = phone.clock.today(min(120)).next.single()
        assertEquals("2027-01-15T20:00", "${next.due.toLocalDateTime()}")
        assertEquals(1, phone.until(due + Duration.ofHours(20)).heard.size)
    }

    @Test
    fun `flying west before a dose moves it to eight in the evening there`() {
        val phone = Phone(plan(), min(-60), ZoneId.of("America/New_York")).until(min(8 * 60))
        assertEquals(all.map { it.first + 360 to it.second }, phone.heard)
    }

    @Test
    fun `quiet reminders stop at the lock screen and end after an hour`() {
        val phone = Phone(plan("[[1,0],[2,10]]", 60), min(-1)).until(min(200))
        assertEquals(listOf(0L to 1, 10L to 2), phone.heard)
        assertEquals(1, phone.clock.reminding(min(59)).size)
        assertEquals(0, phone.clock.reminding(min(60)).size)
    }

    @Test
    fun `it can be taken up to four hours early, and then isn't reminded of`() {
        val phone = Phone(plan(), min(-300))
        assertNull(phone.clock.answered(id, true, phone.now))
        assertFalse(phone.clock.today(phone.now).next.single().canAnswer)
        phone.now = min(-200)
        assertTrue(phone.clock.today(phone.now).next.single().canAnswer)
        phone.answer(true)
        assertNull(phone.records[id]!!.answer!!.step)
        assertEquals("2027-01-15T20:00", "${phone.clock.today(phone.now).next.single().due.toLocalDateTime()}")
        assertEquals(emptyList<Pair<Long, Int>>(), phone.until(min(100)).heard)
    }

    @Test
    fun `the server hears the answers, and how far the others got once they had their time`() {
        val phone = Phone(plan(), min(-1)).until(min(71))
        // Also when a sync since the last step has told it all already: the server waits for one after the end.
        for (synced in listOf(null, min(65))) {
            assertFalse(phone.clock.hasEnded(phone.now, synced))
            assertTrue(phone.clock.hasEnded(min(72), synced))
        }
        assertFalse(phone.clock.hasEnded(min(80), min(72)))
        val report = DoseReport.json(phone.records.values, lagos)
        assertEquals("""[{"dose":"$id","step":4}]""", report.getJSONArray("reached").toString())
        assertEquals(0, report.getJSONArray("answers").length())
        phone.records = DoseReport.arrived(phone.records, phone.records, min(72))
        assertEquals(0, DoseReport.json(phone.records.values, lagos).getJSONArray("reached").length())
    }

    @Test
    fun `an answer changed while the last was on its way is still sent, and one that arrived isn't again`() {
        val phone = Phone(plan(), min(-1)).until(min(5))
        phone.answer(true)
        val sent = phone.records
        assertEquals("2027-01-14T19:05:00Z", DoseReport.json(sent.values, lagos).getJSONArray("answers").getJSONObject(0).getString("at"))
        assertNull(DoseReport.arrived(sent, sent, min(6))[id]!!.answer)
        phone.now = min(6)
        phone.answer(false)
        assertEquals(false, DoseReport.arrived(phone.records, sent, min(6))[id]!!.answer!!.taken)
        // One that couldn't be sent is kept however old it is.
        assertEquals(1, DoseReport.arrived(sent, emptyMap(), due + Duration.ofDays(10)).size)
        assertEquals(0, DoseReport.arrived(sent, sent, due + Duration.ofDays(10)).size)
    }

    @Test
    fun `records survive being stored`() {
        for (r in listOf(DoseRecord(id, due), DoseRecord(id, due, 3, 1, 20, HeldAnswer(true, min(21), 3)), DoseRecord(id, due, answer = HeldAnswer(false, due, null))))
            assertEquals(r, DoseRecord.parse(JSONObject(r.json().toString())))
    }

    @Test
    fun `the alarm fills the screen unless the server says not to`() {
        val said = { full: String -> DosePlan.parse(JSONObject("""{"name": "Rose", "show_name": true, $full "after": "2027-01-14T12:00:00.000Z", "doses": [], "medicines": []}""")).fullScreen }
        assertEquals(listOf(true, true, false), listOf("", """"full_screen": true,""", """"full_screen": false,""").map(said))
    }

    @Test
    fun `while the alarm rings, its medicine has no other notification, and one that isn't that far keeps its own`() {
        val phone = Phone(plan(times = "20:00,20:15"), min(-300)).until(min(31))  // the first at the alarm, the second with a sound or quiet
        val reminding = phone.clock.reminding(phone.now)
        assertEquals(listOf(4, 2), reminding.map { it.step })
        assertEquals(listOf(4, 2), reminding.withNotification(ringing = false).map { it.step })
        assertEquals(listOf(2), reminding.withNotification(ringing = true).map { it.step })
        // Only on the home screen yet: none at all.
        assertEquals(emptyList<Reminding>(), phone.clock.reminding(min(1)).withNotification(ringing = false))
    }

    @Test
    fun `the alarm says the owner's name, and when it asks again`() {
        assertEquals("Rose, it’s time for your tablet.", ReminderWords.spoken("Rose", "It’s time for your tablet.", "Amlodipine"))
        assertEquals("Rose, Amlodipine is due.", ReminderWords.spoken("Rose", "Amlodipine is due.", "Amlodipine"))
        assertEquals("It’s time.", ReminderWords.spoken(null, "It’s time.", "Amlodipine"))
        assertEquals(listOf<Int?>(10, 20, null), listOf(30, 40, 60).map { Phone(plan(), min(-1)).until(min(it)).clock.reminding(min(it)).single().nextRepeat })
        assertEquals("Not now: ask me in 10 minutes", ReminderWords.notNow(10))
        assertEquals("Not now", ReminderWords.notNow(null))
    }

    @Test
    fun `the home screen shows the dose due, then what was taken, then the next one, and hides names if asked`() {
        fun shown(at: Instant, records: Map<String, DoseRecord> = emptyMap(), showName: Boolean = true): ReminderWords.OnHomeScreen {
            val clock = DoseClock(plan(), records, lagos)
            return ReminderWords.homeScreen(clock.today(at), clock.reminding(at).map { it.dose.id }.toSet(), showName, LocalDate.of(2027, 1, 14))
        }
        assertEquals("8 pm: Amlodipine" to null, shown(min(-60)).let { it.title to it.dose })
        shown(min(1)).let { assertEquals(Triple("Amlodipine", "8 pm, 5 mg, 1 tablet", false), Triple(it.title, it.detail, it.dose!!.taken)) }
        assertEquals("1 thing to do", shown(min(1), showName = false).title)
        val taken = DoseClock(plan(), emptyMap(), lagos).answered(id, true, min(1))!!
        assertEquals("Amlodipine taken" to "Next: Tomorrow, 8 pm: Amlodipine", shown(min(2), taken).let { it.title to it.detail })
        assertEquals("Done" to "Next: Tomorrow, 8 pm", shown(min(2), taken, showName = false).let { it.title to it.detail })
        assertFalse("Amlodipine" in shown(min(-60), showName = false).toString().substringBefore("dose="))
    }
}
