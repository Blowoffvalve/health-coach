package coach.app

import android.graphics.Path
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asComposePath
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import kotlin.math.roundToInt

/** A point on a photo, as fractions of its width and height, so it fits every size the photo is shown or sent at. */
data class MarkPoint(val x: Float, val y: Float) {
    /** Held inside the photo, on the grid [PhotoMarks.encode] keeps. */
    internal fun onGrid() = MarkPoint(grid(x) / GRID, grid(y) / GRID)

    internal companion object {
        const val GRID = 1000f
        fun grid(fraction: Float) = (fraction.coerceIn(0f, 1f) * GRID).roundToInt()
    }
}

/** The food the user says they ate, circled or shaded with a finger: one stroke for each time the finger went down. */
data class PhotoMarks(val strokes: List<List<MarkPoint>> = emptyList()) {
    val isEmpty get() = strokes.isEmpty()

    /** With [stroke] added, unless it is only a stray touch. */
    operator fun plus(stroke: List<MarkPoint>): PhotoMarks {
        val points = stroke.map { it.onGrid() }
        if (points.isEmpty()) return this
        val across = points.maxOf { it.x } - points.minOf { it.x }
        val down = points.maxOf { it.y } - points.minOf { it.y }
        return if (maxOf(across, down) < SMALLEST) this else PhotoMarks(strokes.plusElement(points))
    }

    /** Without the latest stroke. */
    fun undo() = PhotoMarks(strokes.dropLast(1))

    /** The marks as text, for saved screen state and disk: "x,y x,y;x,y ..." in thousandths. */
    fun encode() = strokes.joinToString(";") { stroke ->
        stroke.joinToString(" ") { "${MarkPoint.grid(it.x)},${MarkPoint.grid(it.y)}" }
    }

    companion object {
        /** Magenta, which food hardly ever is, a little see-through so shading doesn't hide what's under it. The
         * server's prompt names this colour (`openrouter.py`) and the marked eval photos use it: change them together. */
        const val COLOR = 0xC0FF00FF.toInt()

        /** Line width, as a fraction of the photo's long edge. */
        const val WIDTH = 0.012f

        private const val SMALLEST = 0.02f

        /** A stroke as a line on a photo [width] by [height]: the same one on screen and on the copy the model gets. */
        fun path(stroke: List<MarkPoint>, width: Float, height: Float) = Path().apply {
            stroke.forEachIndexed { i, p -> if (i == 0) moveTo(p.x * width, p.y * height) else lineTo(p.x * width, p.y * height) }
        }

        fun decode(text: String) = PhotoMarks(text.split(";").filter { it.isNotEmpty() }.map { stroke ->
            stroke.split(" ").map { point ->
                val (x, y) = point.split(",").map { it.toInt() / MarkPoint.GRID }
                MarkPoint(x, y)
            }
        })
    }
}

/**
 * The photo with its [marks], at most [maxHeight] high. With [onStroke], a finger on it draws a mark (and doesn't
 * scroll the screen), reported when the finger lifts.
 */
@Composable
fun MarkedPhoto(photo: ImageBitmap, marks: PhotoMarks, maxHeight: Dp, onStroke: ((List<MarkPoint>) -> Unit)? = null) {
    val drawing = remember { mutableStateListOf<MarkPoint>() }
    val report by rememberUpdatedState(onStroke)
    val touch = if (onStroke == null) Modifier else Modifier.pointerInput(photo) {
        fun at(p: Offset) = MarkPoint(p.x / size.width, p.y / size.height).onGrid()
        awaitEachGesture {
            val finger = awaitFirstDown()
            finger.consume()
            drawing.clear()
            drawing += at(finger.position)
            do {
                val change = awaitPointerEvent().changes.firstOrNull { it.id == finger.id } ?: break
                change.consume()
                at(change.position).let { if (it != drawing.last()) drawing += it }
            } while (change.pressed)
            report?.invoke(drawing.toList())
            drawing.clear()
        }
    }
    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        Image(
            photo, "Your plate",
            Modifier.heightIn(max = maxHeight).aspectRatio(photo.width.toFloat() / photo.height).then(touch).drawWithContent {
                drawContent()
                val line = Stroke(PhotoMarks.WIDTH * maxOf(size.width, size.height), cap = StrokeCap.Round, join = StrokeJoin.Round)
                (marks.strokes + listOf(drawing.toList())).filter { it.isNotEmpty() }.forEach { stroke ->
                    drawPath(PhotoMarks.path(stroke, size.width, size.height).asComposePath(), Color(PhotoMarks.COLOR), style = line)
                }
            },
        )
    }
}
