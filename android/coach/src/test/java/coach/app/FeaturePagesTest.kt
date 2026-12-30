package coach.app

import java.time.OffsetDateTime
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FeaturePagesTest {
    @Test
    fun `only the owner's pages on the paired server open inside the app`() {
        val server = "http://my-server:8765"
        assertTrue(FeaturePages.shows(server, "http://my-server:8765/people/2/setup/features"))
        for (other in listOf("http://my-server:8765/", "http://my-server:8765/admin", "http://my-server/people/2", "https://my-server:8765/people/2",
            "http://evil.example/people/2", "http://my-server:8765@evil.example/people/2", "file:///people/2", "intent://people/2", "not a url")) {
            assertFalse(other, FeaturePages.shows(server, other))
        }
    }

    @Test
    fun `back from typing a reading, or from a very high one, goes to the readings, and from there out`() {
        assertEquals(FeaturePages.BLOOD_PRESSURE, FeaturePages.above(FeaturePages.TYPE_READING))
        assertEquals(FeaturePages.BLOOD_PRESSURE, FeaturePages.above(FeaturePages.VERY_HIGH))
        assertEquals(null, FeaturePages.above(FeaturePages.BLOOD_PRESSURE))
        assertEquals(null, FeaturePages.above(FeaturePages.MEDICINES))
    }

    @Test
    fun `only a file of the paired server is fetched with the phone's token`() {
        val server = "https://coach.example/"
        assertEquals("/people/mine/lab-reports/3/pages/2/download",
            FeaturePages.file(server, "https://coach.example/people/mine/lab-reports/3/pages/2/download"))
        for (other in listOf("https://evil.example/people/mine/lab-reports/3/pages/2/download", "http://coach.example/people/2",
            "https://coach.example@evil.example/people/2", "https://coach.example/admin", "blob:https://coach.example/people/2", "not a url"))
            assertEquals(other, null, FeaturePages.file(server, other))
    }

    @Test
    fun `the sign-in cookie is out of reach of scripts, and of plain http once there is https`() {
        assertEquals("coach_phone=t; Path=/people/; HttpOnly; SameSite=Strict", FeaturePages.cookie("http://my-server:8765", "t"))
        assertTrue(FeaturePages.cookie("https://coach.example", "t").endsWith("; Secure"))
    }

    @Test
    fun `to-dos about features open their page, others are ticked off`() {
        fun page(id: String) = Reminder(id, "", "", OffsetDateTime.parse("2026-12-08T15:00:00Z")).page
        assertEquals(FeaturePages.SET_UP, page("choose-features"))
        assertEquals(FeaturePages.FEATURES, page("glucose-sensor"))
        assertEquals(FeaturePages.FEATURES, page("new-blood-pressure"))
        assertEquals(FeaturePages.BLOOD_PRESSURE, page("high-pressure-20261208150000"))
        assertEquals(null, page("missed-meal-review"))
    }

    @Test
    fun `the invitation page hands its message to the share sheet, and nothing else does`() {
        assertEquals("Join me: http://my-server:8765/join/a-b_c + more",
            FeaturePages.shared("coach://share?text=Join%20me%3A%20http%3A%2F%2Fmy-server%3A8765%2Fjoin%2Fa-b_c%20%2B%20more"))
        for (other in listOf("coach://other?text=x", "coach://share", "coach://share?to=x", "http://my-server:8765/share?text=x", "not a url"))
            assertEquals(other, null, FeaturePages.shared(other))
        assertFalse(FeaturePages.shows("http://my-server:8765", "coach://share?text=x"))
    }

    @Test
    fun `a to-do about a caregiver says who, and opens their question or offers to stop`() {
        fun toDo(id: String) = Reminder.parse(JSONObject("""{"id": "$id", "title": "t", "body": "b", "due": "2026-12-08T15:00:00Z",
            "caregiver": {"id": 5, "name": "Femi"}}"""))
        assertEquals("/people/mine/who/5/allow", toDo("allow-caregiver-5-1").page)
        assertEquals(null, toDo("allow-caregiver-5-1").added)
        assertEquals(Reminder.About(5, "Femi"), toDo("new-caregiver-5-1").added)
        assertEquals(null, toDo("new-caregiver-5-1").page)
        assertEquals(null, toDo("ended-caregiver-5-1").added)
        val chore = Reminder.parse(JSONObject("""{"id": "missed-meal-review", "title": "t", "body": "b", "due": "2026-12-08T15:00:00Z"}"""))
        assertEquals(null, chore.about)
    }

    @Test
    fun `delays are named only for devices the person has`() {
        assertEquals(null, Labels.expectedDelays(emptyList()))
        assertEquals("Expected delays: Lingo glucose ~3 h.", Labels.expectedDelays(listOf("Lingo glucose ~3 h")))
        assertEquals("Expected delays: Fitbit steps within minutes; Lingo glucose ~3 h.",
            Labels.expectedDelays(listOf("Fitbit steps within minutes", "Lingo glucose ~3 h")))
    }

    @Test
    fun `only steps that came from the server say so`() {
        assertEquals("From the server at 14:05.", Labels.stepsFrom("14:05", null))
        assertEquals("From the server at 14:05. Steps reach the phone 5–20 min late.", Labels.stepsFrom("14:05", "5–20 min"))
        assertEquals("Steps reach the phone 5–20 min late.", Labels.stepsFrom(null, "5–20 min"))
        assertEquals(null, Labels.stepsFrom(null, null))
    }

    @Test
    fun `sleep that a device sends is spoken of only to someone with a watch or band`() {
        assertTrue("only arrives after you wake" in Labels.quietHours(hasWatch = true))
        assertFalse("arrives" in Labels.quietHours(hasWatch = false))
    }
}
