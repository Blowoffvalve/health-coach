package coach.app

import org.junit.Assert.assertEquals
import org.junit.Test

/** Which words of a chart are drawn: all at the phone's text size, and fewer of them when they don't fit (#275). */
class ChartWordsTest {
    private val week = (0 until 7).map { 20f + it * 40f }

    private fun shown(wide: Float, isDays: Boolean) = wordsThatFit(week.map { it to wide }, width = 280f, apart = 4f, isDays)

    @Test
    fun `words that fit are all there`() = assertEquals((0..6).toList(), shown(36f, isDays = true).map { it.first })

    @Test
    fun `with larger text every other day is left out, and the newest stays`() = assertEquals(listOf(0, 2, 4, 6), shown(60f, isDays = true).map { it.first })

    @Test
    fun `days are left out evenly, also where the last is pushed in from the edge`() = assertEquals(listOf(0, 3, 6), shown(82f, isDays = true).map { it.first })

    @Test
    fun `hours are kept from the first`() = assertEquals(listOf(0, 2, 4, 6), shown(60f, isDays = false).map { it.first })

    @Test
    fun `none runs off the edge or into the next`() {
        for (wide in listOf(36f, 60f, 90f, 130f, 400f)) {
            val all = shown(wide, isDays = true).map { it.second }
            all.forEach { left -> assertEquals(left, left.coerceIn(0f, maxOf(0f, 280f - wide)), 0f) }
            all.zipWithNext().forEach { (a, b) -> assert(b >= a + wide + 4f) { "$wide: $a and $b" } }
        }
    }
}
