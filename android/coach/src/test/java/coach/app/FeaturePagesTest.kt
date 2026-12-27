package coach.app

import java.time.OffsetDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FeaturePagesTest {
    @Test
    fun `only the owner's pages on the paired server open inside the app`() {
        val server = "http://my-nas:8765"
        assertTrue(FeaturePages.shows(server, "http://my-nas:8765/people/2/setup/features"))
        for (other in listOf("http://my-nas:8765/", "http://my-nas:8765/admin", "http://my-nas/people/2", "https://my-nas:8765/people/2",
            "http://evil.example/people/2", "http://my-nas:8765@evil.example/people/2", "file:///people/2", "intent://people/2", "not a url")) {
            assertFalse(other, FeaturePages.shows(server, other))
        }
    }

    @Test
    fun `the sign-in cookie is out of reach of scripts, and of plain http once there is https`() {
        assertEquals("coach_phone=t; Path=/people/; HttpOnly; SameSite=Strict", FeaturePages.cookie("http://my-nas:8765", "t"))
        assertTrue(FeaturePages.cookie("https://coach.example", "t").endsWith("; Secure"))
    }

    @Test
    fun `to-dos about features open their page, others are ticked off`() {
        fun page(id: String) = Reminder(id, "", "", OffsetDateTime.parse("2026-12-08T15:00:00Z")).page
        assertEquals(FeaturePages.SET_UP, page("choose-features"))
        assertEquals(FeaturePages.FEATURES, page("glucose-sensor"))
        assertEquals(null, page("missed-meal-review"))
    }

    @Test
    fun `delays are named only for devices the person has`() {
        assertEquals(null, Labels.expectedDelays(fitbit = false, lingo = false))
        assertEquals("Expected delays: Lingo glucose ~3 h.", Labels.expectedDelays(fitbit = false, lingo = true))
        assertTrue(Labels.expectedDelays(fitbit = true, lingo = true)!!.startsWith("Expected delays: Fitbit steps"))
    }
}
