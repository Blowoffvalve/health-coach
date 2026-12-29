package coach.app

import java.time.Duration
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNull
import org.junit.Test

class NotificationStreamTest {
    private fun read(vararg lines: String): List<CoachMessage> {
        val reader = EventReader()
        return lines.mapNotNull { reader.line(it) }.map { CoachMessage.parse(it) }
    }

    @Test
    fun `events become messages and comments are skipped`() {
        val messages = read(
            ": ready", "",
            "id: 7", """data: {"kind": "meal_prompt", "title": "Lunch time?", "body": "Send a photo.", "screen": "camera", "time": "x", "expires": "2026-12-08T13:00:00.000Z"}""", "",
            ": keepalive", "",
            "id: 8", """data: {"kind": "test", "title": "Test", "body": "Hi", "screen": "home", "time": "x"}""", "",
        )
        assertEquals(
            listOf(
                CoachMessage(7, "meal_prompt", "Lunch time?", "Send a photo.", OpenScreen.CAMERA, Instant.parse("2026-12-08T13:00:00Z")),
                // From a server before expiry was sent: it stays until dismissed.
                CoachMessage(8, "test", "Test", "Hi", OpenScreen.HOME, expires = null),
            ),
            messages,
        )
    }

    @Test
    fun `a screen this version doesn't know opens home`() {
        val messages = read("id: 1", """data: {"kind": "summary", "title": "t", "body": "b", "screen": "chat"}""", "")
        assertEquals(OpenScreen.HOME, messages.single().screen)
    }

    @Test
    fun `an event without an id is ignored, since it can't be confirmed`() {
        val reader = EventReader()
        assertNull(listOf("data: {}", "").firstNotNullOfOrNull { reader.line(it) })
    }

    @Test
    fun `backoff doubles to a cap and starts over after a good connection`() {
        val backoff = Backoff(initial = Duration.ofSeconds(1), max = Duration.ofMinutes(5))
        val waits = (1..10).map { backoff.next().seconds }
        assertEquals(listOf(1L, 2, 4, 8, 16, 32, 64, 128, 256, 300), waits)
        backoff.reset()
        assertEquals(1L, backoff.next().seconds)
    }

    private fun message(id: Long, kind: String, expires: Instant? = null) = CoachMessage(id, kind, "t", "b", OpenScreen.HOME, expires)

    @Test
    fun `a newer message about the same thing replaces the older one`() {
        assertEquals(ShadeRules.slot(message(3, "summary")), ShadeRules.slot(message(9, "summary")))
        assertEquals(ShadeRules.slot(message(3, "missed_meal")), ShadeRules.slot(message(9, "missed_meal")))
        assertNotEquals(ShadeRules.slot(message(3, "summary")), ShadeRules.slot(message(9, "weekly")))
        // Each reminder is about its own thing, so they sit side by side.
        assertNotEquals(ShadeRules.slot(message(3, "reminder")), ShadeRules.slot(message(9, "reminder")))
    }

    @Test
    fun `sleep that stopped arriving is told without a sound, in one place, and opens Google Health`() {
        val told = read("id: 4", """data: {"kind": "missing_sleep", "title": "t", "body": "b", "screen": "google_health"}""", "").single()
        assertTrue(ShadeRules.isSilent(told))
        assertEquals("com.fitbit.FitbitMobile", told.screen.app)
        assertEquals(ShadeRules.slot(told), ShadeRules.slot(told.copy(id = 9)))
        assertFalse(ShadeRules.isSilent(message(3, "reminder")))
    }

    @Test
    fun `a message comes down at its expiry`() {
        val now = Instant.parse("2026-12-08T12:10:00Z")
        assertEquals(Duration.ofMinutes(50), ShadeRules.showFor(message(1, "meal_prompt", Instant.parse("2026-12-08T13:00:00Z")), now))
        assertEquals(Duration.ZERO, ShadeRules.showFor(message(1, "walk", Instant.parse("2026-12-08T12:00:00Z")), now))
        assertNull(ShadeRules.showFor(message(1, "test"), now))
    }

    @Test
    fun `logging a meal takes down the prompt it answers`() {
        val asked = Instant.parse("2026-12-08T12:30:00Z")
        assertTrue(ShadeRules.answersMealPrompt(asked, eaten = Instant.parse("2026-12-08T12:45:00Z")))
        assertTrue(ShadeRules.answersMealPrompt(asked, eaten = Instant.parse("2026-12-08T11:50:00Z")))
        // Breakfast logged late isn't lunch.
        assertFalse(ShadeRules.answersMealPrompt(asked, eaten = Instant.parse("2026-12-08T08:00:00Z")))
    }
}
