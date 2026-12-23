package coach.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the user circled or shaded on a photo: several areas, undone one by one, kept as text. */
class PhotoMarksTest {
    private val loop = listOf(MarkPoint(0.1f, 0.2f), MarkPoint(0.3f, 0.2f), MarkPoint(0.2f, 0.4f))
    private val scribble = listOf(MarkPoint(0.7f, 0.7f), MarkPoint(0.9f, 0.75f))

    @Test
    fun `several areas can be marked, and undone latest first`() {
        val marks = PhotoMarks() + loop + scribble
        assertEquals(listOf(loop, scribble), marks.strokes)
        assertEquals(listOf(loop), marks.undo().strokes)
        assertTrue(marks.undo().undo().isEmpty)
        assertTrue(PhotoMarks().undo().isEmpty)
    }

    @Test
    fun `a stray touch is not a mark`() {
        val tap = listOf(MarkPoint(0.5f, 0.5f), MarkPoint(0.505f, 0.5f))
        assertTrue((PhotoMarks() + tap).isEmpty)
        assertTrue((PhotoMarks() + emptyList()).isEmpty)
    }

    @Test
    fun `a finger leaving the photo marks up to its edge`() {
        val marks = PhotoMarks() + listOf(MarkPoint(0.5f, 0.5f), MarkPoint(1.2f, -0.1f))
        assertEquals(listOf(MarkPoint(0.5f, 0.5f), MarkPoint(1f, 0f)), marks.strokes.single())
    }

    @Test
    fun `marks survive as text, through a rotation or on disk`() {
        val marks = PhotoMarks() + loop + scribble
        assertEquals("100,200 300,200 200,400;700,700 900,750", marks.encode())
        assertEquals(marks, PhotoMarks.decode("100,200 300,200 200,400;700,700 900,750"))
        assertEquals(PhotoMarks(), PhotoMarks.decode(PhotoMarks().encode()))
        assertFalse(marks.isEmpty)
    }
}
