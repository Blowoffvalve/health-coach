package coach.app

import java.time.Duration
import org.junit.Assert.assertEquals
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
            "id: 7", """data: {"kind": "meal_prompt", "title": "Lunch time?", "body": "Send a photo.", "screen": "camera", "time": "x"}""", "",
            ": keepalive", "",
            "id: 8", """data: {"kind": "test", "title": "Test", "body": "Hi", "screen": "home", "time": "x"}""", "",
        )
        assertEquals(
            listOf(
                CoachMessage(7, "meal_prompt", "Lunch time?", "Send a photo.", OpenScreen.CAMERA),
                CoachMessage(8, "test", "Test", "Hi", OpenScreen.HOME),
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
}
