package coach.app

import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MedicinesTest {
    private val today = LocalDate.of(2027, 1, 14) // a Thursday

    private fun dose(due: String) = Dose("1-202701142000", "Amlodipine", "5 mg, 1 tablet", OffsetDateTime.parse(due), taken = false, canAnswer = true)

    @Test
    fun `a dose says when it is due on the owner's clock, and the day if it isn't today`() {
        assertEquals("8 pm: Amlodipine", dose("2027-01-14T20:00:00+01:00").title(today))
        assertEquals("Tomorrow, 8:30 am: Amlodipine", dose("2027-01-15T08:30:00+01:00").title(today))
        assertEquals("Yesterday, 8 pm: Amlodipine", dose("2027-01-13T20:00:00+01:00").title(today))
        assertEquals("Monday, 12 am: Amlodipine", dose("2027-01-18T00:00:00+01:00").title(today))
    }

    @Test
    fun `an alert says who is checking, if anyone`() {
        fun alert(checking: String) = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "Ruth hasn't answered 2 reminders",
            "doses": ["Atorvastatin 20 mg: Tuesday 8 pm"], "count": 2, "checking": $checking}"""))
        assertNull(alert("null").checking)
        val amara = alert("""{"you": false, "name": "Amara", "since": "2027-01-14T13:45:00.000Z"}""").checking!!
        assertEquals("Amara" to false, amara.name to amara.you)
    }

    @Test
    fun `since when someone is checking is said in the time of whom the alert is about`() {
        fun alert(checking: String, lines: String = "") = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "", "doses": [], "count": 1,
            "about": ["The time below is yours."]$lines, "checking": {"you": false, "name": "Amara", "since": "2027-01-14T21:10:00.000Z"$checking}}"""))
        val newYork = ZoneId.of("America/New_York")
        val now = alert(""", "since_said": "10:10 pm where Ruth is"""", """, "lines": ["Days and times are where Ruth is."]""")
        assertEquals("Amara is checking, since 10:10 pm where Ruth is. You'll be told how it went.", now.checking!!.said(newYork))
        assertEquals(listOf("Days and times are where Ruth is."), now.about)
        // From a server older than this app: the phone's own clock, and the line that says so.
        val before = alert("")
        assertEquals("Amara is checking, since 4:10 pm. You'll be told how it went.", before.checking!!.said(newYork))
        assertEquals(listOf("The time below is yours."), before.about)
    }

    @Test
    fun `an alert says when an answer may be waiting on the owner's phone`() {
        fun alert(silent: String) = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "", "doses": [], "count": 1, "checking": null$silent}"""))
        assertEquals("Not since 8 pm.", alert(""", "silent": "Not since 8 pm."""").silent)
        assertNull(alert(""", "silent": null""").silent)
        assertNull(alert("").silent)
    }

    @Test
    fun `an alert about a very high blood pressure is never answered as a medicine`() {
        val alert = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "", "doses": [], "count": 0, "checking": null, "kind": "high_pressure"}"""))
        assertEquals(listOf(CareAnswer.FINE to "Ruth is all right"), alert.outcomes)
    }

    private fun phone(kind: String, checking: String = "null") = JSONObject("""{"id": 7, "circle": 2, "who": "Ruth", "title": "", "doses": [], "count": 0,
        "checking": $checking, "kind": "$kind", "lines": ["It may be switched off."]}""")

    @Test
    fun `an offline phone is about reaching out, never about a medicine`() {
        val alert = CareAlert.parse(phone("phone_offline", """{"you": false, "name": "Amara", "since": "2027-01-14T21:10:00Z", "since_said": "10:10 pm"}"""))
        assertEquals(CareAlert.OFFLINE, alert.phone)
        assertEquals(listOf(CareAnswer.FINE to "Ruth is all right"), alert.outcomes)
        assertEquals("Amara is reaching out to Ruth, since 10:10 pm. You'll be told how it went.",
            alert.checking!!.said(ZoneId.of("America/New_York"), "is reaching out to Ruth"))
        assertEquals(CareAlert.BACK, CareAlert.parse(phone("phone_back")).phone)
        assertNull(CareAlert.parse(phone("missed_dose")).phone)
    }

    @Test
    fun `an answered alert stays answered until the server says more`() {
        val saved = { JSONObject().put("alerts", org.json.JSONArray(listOf(phone("phone_offline"), phone("not_up").put("id", 8)))) }
        val alert = CareAlert.parse(phone("phone_offline"))
        fun after(answer: CareAnswer) = CareAlert.answered(saved(), alert, answer, java.time.Instant.parse("2027-01-14T21:10:00Z")).list("alerts", CareAlert::parse)
        assertTrue(after(CareAnswer.CHECK).first().checking!!.you)
        assertNull(after(CareAnswer.CANT).first().checking)
        for (done in listOf(CareAnswer.FINE, CareAnswer.SEEN)) assertEquals(listOf(8L), after(done).map { it.id })
    }

    @Test
    fun `an alert that someone isn't up yet is never answered as a medicine`() {
        fun alert(kind: String) = CareAlert.parse(JSONObject("""{"id": 1, "circle": 2, "who": "Ruth", "title": "", "doses": [], "count": 0,
            "checking": null$kind}"""))
        val notUp = alert(""", "kind": "not_up", "about": ["It's 9 am for Ruth."]""")
        assertEquals(listOf(CareAnswer.UP to "Ruth is up now"), notUp.outcomes)
        assertEquals(listOf("It's 9 am for Ruth."), notUp.about)
        for (missed in listOf(alert(""", "kind": "missed_dose""""), alert(""))) {
            assertEquals(listOf(CareAnswer.TAKEN, CareAnswer.NOT_TAKEN), missed.outcomes.map { it.first })
        }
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
