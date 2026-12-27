package coach.app

import java.time.LocalDate
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MedicinesTest {
    private val today = LocalDate.of(2027, 1, 14) // a Thursday

    private fun dose(due: String, answer: String = "null", strength: String = "5 mg") = MedicinesToday.parse(JSONObject("""{"medicines": [], "next": [],
        "doses": [{"id": "1-202701142000", "name": "Amlodipine", "strength": "$strength", "how_many": "1 tablet", "answer": $answer, "can_answer": true, "due": "$due"}]}""")).doses.single()

    @Test
    fun `a dose says when it is due on the owner's clock, and the day if it isn't today`() {
        assertEquals("8 pm: Amlodipine", dose("2027-01-14T20:00:00+01:00").title(today))
        assertEquals("Tomorrow, 8:30 am: Amlodipine", dose("2027-01-15T08:30:00+01:00").title(today))
        assertEquals("Yesterday, 8 pm: Amlodipine", dose("2027-01-13T20:00:00+01:00").title(today))
        assertEquals("Monday, 12 am: Amlodipine", dose("2027-01-18T00:00:00+01:00").title(today))
    }

    @Test
    fun `a dose waiting for an answer is told from one that was taken`() {
        assertFalse(dose("2027-01-14T20:00:00+01:00").taken)
        assertTrue(dose("2027-01-14T20:00:00+01:00", answer = "\"taken\"").taken)
        assertEquals("1 tablet", dose("2027-01-14T20:00:00+01:00", strength = "").detail)
    }

    @Test
    fun `an alert says who is checking, if anyone`() {
        fun alert(checking: String) = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "Ruth hasn't answered 2 reminders",
            "doses": ["Atorvastatin 20 mg: Tuesday 8 pm"], "count": 2, "checking": $checking}"""))
        assertNull(alert("null").checking)
        val amara = alert("""{"you": false, "name": "Amara", "since": "2027-01-14T13:45:00.000Z"}""").checking!!
        assertEquals("Amara" to false, amara.name to amara.you)
    }

    private fun reminder(id: Long, dose: String) =
        CoachMessage.parse(StreamEvent(id, """{"kind": "medicine", "title": "Time for Amlodipine", "body": "5 mg", "screen": "home", "dose": "$dose"}"""))

    @Test
    fun `a dose's next reminder replaces it, and another dose's doesn't`() {
        assertEquals(ShadeRules.slot(reminder(1, "1-202701142000")), ShadeRules.slot(reminder(2, "1-202701142000")))
        assertNotEquals(ShadeRules.slot(reminder(1, "1-202701142000")), ShadeRules.slot(reminder(2, "2-202701142000")))
        assertEquals(ShadeRules.dose("1-202701142000"), ShadeRules.slot(reminder(1, "1-202701142000")))
        assertNull(CoachMessage.parse(StreamEvent(3, """{"kind": "walk", "title": "", "body": "", "screen": "home"}""")).dose)
    }

    @Test
    fun `a medicine running out opens its page, and can be put away`() {
        fun toDo(id: String) = Reminder.parse(JSONObject("""{"id": "$id", "title": "", "body": "", "due": "2027-01-14T08:00:00+01:00"}"""))
        assertEquals("/people/mine/medicines/12", toDo("refill-12-7-1799900000").page)
        assertTrue(toDo("refill-12-7-1799900000").canDismiss)
        assertEquals(FeaturePages.FEATURES, toDo("new-medication").page)
        assertFalse(toDo("choose-features").canDismiss)
        assertTrue(toDo("missed-meal-review").canDismiss)
        assertTrue(FeaturePages.shows("https://coach.example", "https://coach.example" + FeaturePages.medicine(12)))
    }
}
