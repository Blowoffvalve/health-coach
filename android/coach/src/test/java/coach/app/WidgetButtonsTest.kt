package coach.app

import java.time.Instant
import java.time.OffsetDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The buttons of the medicine widget, for each thing it can show. */
class WidgetButtonsTest {
    private fun dose(taken: Boolean) = ReminderWords.OnHomeScreen("Metformin 500 mg", "2 pm, 1 tablet",
        Dose("1", "Metformin 500 mg", "1 tablet", OffsetDateTime.parse("2027-01-01T14:00:00Z"), taken, canAnswer = true))

    private fun measure(state: MeasureReminder.State, button: String?, canSkip: Boolean = true) = ReminderWords.OnHomeScreen("Measure your blood pressure", "", null,
        MeasureReminder("bp", "Measure your blood pressure", "", state, button, "/me/bp/say", canSkip, 1, null, Instant.parse("2027-01-01T20:00:00Z")))

    @Test
    fun `a dose has Taken, and then only Undo`() {
        assertEquals(WidgetButtons("Taken", null), WidgetButtons.of(dose(taken = false)))
        assertEquals(WidgetButtons(null, "Undo"), WidgetButtons.of(dose(taken = true)))
    }

    @Test
    fun `a measurement has its own, with a cuff and with a watch`() {
        assertEquals(WidgetButtons("Say the reading", "Remind me later"), WidgetButtons.of(measure(MeasureReminder.State.OPEN, "Say the reading")))
        assertEquals(WidgetButtons(null, "Remind me later"), WidgetButtons.of(measure(MeasureReminder.State.OPEN, null)))
        assertEquals(WidgetButtons(null, "Undo"), WidgetButtons.of(measure(MeasureReminder.State.SKIPPED, null)))
        assertEquals(WidgetButtons(null, null), WidgetButtons.of(measure(MeasureReminder.State.DONE, null, canSkip = false)))
    }

    @Test
    fun `nothing to do has none`() = assertEquals(WidgetButtons(null, null), WidgetButtons.of(ReminderWords.OnHomeScreen("No medicines to take", "", null)))

    @Test
    fun `it needs more height for a second button, and for larger text`() {
        val one = WidgetButtons("Taken", null)
        assertTrue(WidgetButtons("Say the reading", "Remind me later").roomyFrom(1f) > one.roomyFrom(1f))
        assertTrue(one.roomyFrom(2f) > one.roomyFrom(1f))
    }
}
