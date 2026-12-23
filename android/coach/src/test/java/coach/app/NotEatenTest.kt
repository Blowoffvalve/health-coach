package coach.app

import java.time.OffsetDateTime
import org.junit.Assert.assertEquals
import org.junit.Test

/** "Didn't eat this": an item moves off the meal, and back when undone. */
class NotEatenTest {
    private val rice = MealItem("jollof rice", 600)
    private val chicken = MealItem("chicken", 300)
    private val meal = Meal("m", OffsetDateTime.parse("2026-12-08T12:10:00-06:00"), null, listOf(rice, chicken, rice), 1500)

    @Test
    fun `only the tapped item comes off, even with another of the same name`() {
        val without = meal.takeOff(0)
        assertEquals(listOf(chicken, rice), without.items)
        assertEquals(listOf(rice), without.notEaten)
    }

    @Test
    fun `undo puts it back`() {
        val back = meal.takeOff(1).takeOff(0).putBack(0)
        assertEquals(listOf(rice, chicken), back.items)
        assertEquals(listOf(rice), back.notEaten)
    }
}
