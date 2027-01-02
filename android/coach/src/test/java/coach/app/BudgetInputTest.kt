package coach.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class BudgetInputTest {
    @Test
    fun `settings within the server's bounds can be saved`() {
        assertEquals(BudgetSettings(0, 1000, 1.0), BudgetInput.settings("0", "1000", "1.0"))
        assertEquals(BudgetSettings(1000, 3000, 2.0), BudgetInput.settings("1000", "3000", "2"))
        assertNull(BudgetInput.problem("500", "1500", "1.2"))
    }

    @Test
    fun `anything else says which one is wrong`() {
        for ((typed, field) in listOf(Triple("1001", "1500", "1.2") to "deficit", Triple("", "1500", "1.2") to "deficit",
            Triple("500", "999", "1.2") to "floor", Triple("500", "1500", "2.1") to "activity factor", Triple("500", "1500", ".") to "activity factor")) {
            val (deficit, floor, factor) = typed
            assertEquals("$typed", true, BudgetInput.problem(deficit, floor, factor)?.startsWith("The $field "))
            assertNull(BudgetInput.settings(deficit, floor, factor))
        }
    }
}
