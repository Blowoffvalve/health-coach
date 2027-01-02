package coach.app

import java.time.OffsetDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Which "Taken" an open alarm has at the bottom of its screen, while medicines come and go: a tap there must never be for another one. */
class AskedForTest {
    private fun medicine(name: String) = Reminding(Dose(name, name, "1 tablet", OffsetDateTime.parse("2027-01-01T14:00:00Z"), taken = false, canAnswer = true),
        PlannedMedicine(1, name, "", "1 tablet", "1234567", emptyList()), Steps.SPOKEN, emptyList(), isNew = true, nextRepeat = 10)

    private val first = medicine("Metformin")
    private val second = medicine("Amlodipine")
    private val third = medicine("Lisinopril")

    private fun AskedFor.names() = asked.map { it.dose.id }

    @Test
    fun `when a second medicine joins, the first one's button stays the one at the bottom`() {
        val one = AskedFor().with(listOf(first))
        assertEquals("Metformin", one.alone)
        // The plan may list the new one first.
        val two = one.with(listOf(second, first))
        assertEquals("Metformin", two.alone)
        assertEquals(listOf("Metformin", "Amlodipine"), two.names())
        assertEquals("Metformin", two.with(listOf(third, second, first)).alone)
    }

    @Test
    fun `it also stays there once the first is taken and only the second is due`() {
        val two = AskedFor().with(listOf(first)).with(listOf(first, second)).with(listOf(second))
        assertEquals("Metformin", two.alone)
        assertEquals(listOf("Metformin", "Amlodipine"), two.names())
    }

    @Test
    fun `an alarm that opens for two has none at the bottom, also when one is left`() {
        val two = AskedFor().with(listOf(first, second))
        assertEquals(null, two.alone)
        assertEquals(null, two.with(listOf(second)).alone)
        assertEquals(listOf("Metformin", "Amlodipine", "Lisinopril"), two.with(listOf(third, first, second)).names())
    }

    @Test
    fun `a new alarm starts again, and nothing due changes nothing`() {
        val one = AskedFor().with(listOf(first))
        assertFalse(one.isOver(emptyList()))
        assertEquals(one, one.with(emptyList()))
        assertTrue(one.isOver(listOf(second)))
        assertEquals(AskedFor(listOf(second), "Amlodipine"), one.with(listOf(second)))
    }
}
