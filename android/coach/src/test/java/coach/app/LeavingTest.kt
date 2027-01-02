package coach.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LeavingTest {
    private val leaving = Leaving()
    private var left = 0
    private var saved = 0

    @Test
    fun `without a change the page is left and nothing is asked`() {
        leaving.back(isChanged = false) { left++ }
        assertEquals(1, left)
        assertFalse(leaving.isAsking)
    }

    @Test
    fun `with a change it asks first, and back from the question stays on the page`() {
        leaving.back(isChanged = true) { left++ }
        assertTrue(leaving.isAsking)
        leaving.stay()
        assertFalse(leaving.isAsking)
        assertEquals(0, left)
        assertFalse(leaving.hasTried)
    }

    @Test
    fun `what can't be saved goes back to the page, which then says why`() {
        leaving.back(isChanged = true) { left++ }
        leaving.save(canSave = false) { saved++ }
        assertEquals(0 to 0, saved to left)
        assertFalse(leaving.isAsking)
        assertTrue(leaving.hasTried && leaving.isToShow)
        leaving.shown()
        assertTrue(leaving.hasTried && !leaving.isToShow)
    }

    @Test
    fun `what can be saved is saved once`() {
        leaving.back(isChanged = true) { left++ }
        leaving.save(canSave = true) { saved++ }
        assertEquals(1, saved)
        assertFalse(leaving.isAsking)
    }
}
