package coach.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProfileInputTest {
    @Test
    fun `a weight left as it was shown is the stored one, not its rounded pounds`() {
        assertEquals("176", ProfileInput.pounds(80.0))
        assertEquals(80.0, ProfileInput.kg("176", stored = 80.0)!!, 0.0)
        assertEquals(170 * 0.45359237, ProfileInput.kg("170", stored = 80.0)!!, 1e-9)
        assertEquals(170 * 0.45359237, ProfileInput.kg("170", stored = null)!!, 1e-9)
        assertNull(ProfileInput.kg("20", stored = null))
    }

    @Test
    fun `a birth year is one the server takes`() {
        assertEquals(1991, ProfileInput.birthYear("1991", thisYear = 2026))
        assertEquals(2008, ProfileInput.birthYear("2008", thisYear = 2026))
        listOf("2009", "1915", "35", "").forEach { assertNull(it, ProfileInput.birthYear(it, thisYear = 2026)) }
    }

    @Test
    fun `what is missing or can't be right is named, the first of it`() {
        assertNull(ProfileInput.problem("female", 1951, 64, 71.2))
        for ((problem, word) in listOf(ProfileInput.problem(null, null, null, null) to "female", ProfileInput.problem("male", null, 64, 71.2) to "birth year",
            ProfileInput.problem("male", 1951, 47, 71.2) to "height", ProfileInput.problem("male", 1951, null, 71.2) to "height",
            ProfileInput.problem("male", 1951, 64, null) to "weight")) assertEquals("$problem", true, problem?.contains(word))
    }
}
