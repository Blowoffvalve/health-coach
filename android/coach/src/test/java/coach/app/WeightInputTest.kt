package coach.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WeightInputTest {
    @Test
    fun `pounds as typed become kilograms`() {
        assertEquals(90.0, WeightInput.kg("198.416")!!, 0.001)
        assertEquals(96.343, WeightInput.kg(" 212.4 ")!!, 0.001)
        // Phones set to a comma-decimal locale offer a comma on the number pad.
        assertEquals(96.343, WeightInput.kg("212,4")!!, 0.001)
    }

    @Test
    fun `nothing a scale could show is refused`() {
        listOf("", "abc", "212.4.1", "79", "661", "-200").forEach { assertNull(it, WeightInput.kg(it)) }
    }

    @Test
    fun `a stored weight reads in pounds to a tenth`() {
        assertEquals("212.4 lb", WeightInput.pounds(96.343))
        assertEquals("198.4 lb", WeightInput.pounds(90.0))
    }
}
