package coach.app

import org.junit.Assert.assertEquals
import org.junit.Test

class UnsentTest {
    private fun said(meals: Int, weights: Int, changes: Int = 0) = Unsent(meals, weights, changes).warning("It will be deleted.", "They will be deleted.")

    @Test
    fun `the warning counts meals and weights`() {
        assertEquals(null, said(0, 0))
        assertEquals("1 meal hasn't been sent yet. It will be deleted.", said(1, 0))
        assertEquals("1 weight hasn't been sent yet. It will be deleted.", said(0, 1))
        assertEquals("2 weights haven't been sent yet. They will be deleted.", said(0, 2))
        assertEquals("1 meal and 1 weight haven't been sent yet. They will be deleted.", said(1, 1))
        assertEquals("3 meals and 2 weights haven't been sent yet. They will be deleted.", said(3, 2))
    }

    @Test
    fun `it counts changes to meals too`() {
        assertEquals("1 change to a meal hasn't been sent yet. It will be deleted.", said(0, 0, 1))
        assertEquals("2 changes to meals haven't been sent yet. They will be deleted.", said(0, 0, 2))
        assertEquals("2 meals, 1 change to a meal and 1 weight haven't been sent yet. They will be deleted.", said(2, 1, 1))
    }
}
