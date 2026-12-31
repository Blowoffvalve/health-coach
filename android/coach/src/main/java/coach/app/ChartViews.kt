package coach.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant

/** The app's colours, light or dark as the phone is. */
@Composable
fun CoachTheme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme(), content = content)

/** The wireframes' colours for a chart: [main] draws what was measured, [rule] the dashed lines and grey parts, [soft] small print. */
class ChartColors(val main: Color, val onMain: Color, val rule: Color, val soft: Color, val hair: Color, val fill: Color) {
    companion object {
        private val LIGHT = ChartColors(Color(0xFF0B4FC4), Color.White, Color(0xFF8A8A84), Color(0xFF4D4D49), Color(0xFFD2D2CC), Color(0xFFEEEEEA))
        private val DARK = ChartColors(Color(0xFF9DC0FF), Color(0xFF071D49), Color(0xFF74746D), Color(0xFFB9B9B2), Color(0xFF3A3A36), Color(0xFF2A2A27))

        @Composable
        fun now() = if (isSystemInDarkTheme()) DARK else LIGHT
    }
}

/** A chart on Home: its number, the chart under it, and at most a line of words. All of it is one button to the large one. */
@Composable
fun ChartTile(title: String, value: String?, small: String?, onOpen: () -> Unit, big: Boolean = false, chart: @Composable ColumnScope.() -> Unit) {
    val colors = ChartColors.now()
    val shape = RoundedCornerShape(13.dp)
    Column(
        Modifier.fillMaxWidth().clip(shape).then(if (big) Modifier.background(colors.fill) else Modifier.border(1.dp, colors.hair, shape))
            .clickable(role = Role.Button, onClickLabel = "open a larger chart", onClick = onOpen).padding(13.dp),
        Arrangement.spacedBy(5.dp),
    ) {
        FlowRow(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(title, fontWeight = FontWeight.Bold)
            if (!big && value != null) Text(value, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        }
        if (big && value != null) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(value, Modifier.alignByBaseline(), fontSize = 44.sp, lineHeight = 48.sp, fontWeight = FontWeight.Bold)
            small?.let { Text(it, Modifier.alignByBaseline()) }
        } else small?.let { Small(it) }
        chart()
    }
}

/** Small print about a chart. */
@Composable
fun Small(text: String) = Text(text, style = MaterialTheme.typography.bodyMedium, color = ChartColors.now().soft)

/** Taller with larger text, so that the words in it leave the line its room. */
@Composable
private fun Dp.withText(): Dp = this + 40.dp * (LocalDensity.current.fontScale - 1).coerceAtLeast(0f)

private val LABEL = TextStyle(fontSize = 12.sp)

/** The edges of the chart, so that a dot at one isn't cut in half. */
private val EDGE = 5.dp

private fun DrawScope.dashes() = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 5.dp.toPx()))

/** How to write [words] so that the widest fits in [width]: all alike, and smaller where it has to be. */
private fun TextMeasurer.fitting(words: List<String>, color: Color, width: Float): TextStyle {
    val style = LABEL.copy(color = color)
    val widest = words.maxOfOrNull { measure(it, style, maxLines = 1, softWrap = false).size.width } ?: 0
    return if (widest <= width) style else style.copy(fontSize = style.fontSize * (width / widest * 0.97f))
}

/** Draws [words] centred at their x, each only if it doesn't run into the one before. [y]: their top. */
private fun DrawScope.row(measurer: TextMeasurer, words: List<Pair<Float, String>>, y: Float, style: TextStyle) {
    var taken = Float.NEGATIVE_INFINITY
    for ((x, word) in words) {
        val text = measurer.measure(word, style, maxLines = 1, softWrap = false)
        val left = (x - text.size.width / 2).coerceIn(0f, maxOf(0f, size.width - text.size.width))
        if (left < taken) continue
        drawText(text, topLeft = Offset(left, y))
        taken = left + text.size.width + 4.dp.toPx()
    }
}

/**
 * [words]: the chart for someone who can't see it. [isSmall]: on Home, where the ranges have no numbers. [marker]: how far along the marker is,
 * with [onMove] when it's dragged.
 */
@Composable
fun LineChartView(chart: LineChart, words: String, height: Dp, isSmall: Boolean = false, marker: Float? = null, onMove: ((Float) -> Unit)? = null) {
    val colors = ChartColors.now()
    val ink = LocalContentColor.current
    val ground = MaterialTheme.colorScheme.surface
    val measurer = rememberTextMeasurer()
    val move by rememberUpdatedState(onMove)
    val touch = if (onMove == null) Modifier else Modifier
        .pointerInput(Unit) { detectTapGestures { move?.invoke(along(it.x, size.width.toFloat(), EDGE.toPx())) } }
        // Sideways only, so the screen still scrolls.
        .pointerInput(Unit) {
            detectHorizontalDragGestures(onDragStart = { move?.invoke(along(it.x, size.width.toFloat(), EDGE.toPx())) }) { change, _ ->
                change.consume()
                move?.invoke(along(change.position.x, size.width.toFloat(), EDGE.toPx()))
            }
        }
    Canvas(Modifier.fillMaxWidth().height(height.withText()).then(touch).semantics { contentDescription = words; role = Role.Image }) {
        val line = measurer.measure("0", LABEL).size.height
        val top = if (chart.marks.isEmpty()) 12.dp.toPx() else line + 10.dp.toPx()
        val bottom = size.height - if (chart.ticks.isEmpty()) 6.dp.toPx() else line + 7.dp.toPx()
        val edge = EDGE.toPx()
        fun x(at: Instant) = edge + chart.along(at) * (size.width - 2 * edge)
        fun y(value: Double) = (bottom - (value - chart.low) / (chart.high - chart.low) * (bottom - top)).toFloat()
        fun path(readings: List<Reading>) = Path().apply { readings.forEachIndexed { i, r -> if (i == 0) moveTo(x(r.at), y(r.value)) else lineTo(x(r.at), y(r.value)) } }
        fun across(value: Double) = drawLine(colors.rule, Offset(0f, y(value)), Offset(size.width, y(value)), 1.dp.toPx(), pathEffect = dashes())
        fun atRight(text: String, y: (TextLayoutResult) -> Float) = measurer.measure(text, LABEL.copy(color = ink)).let { drawText(it, topLeft = Offset(size.width - it.size.width - 2.dp.toPx(), y(it))) }

        for (gap in chart.gaps) {
            val from = if (gap.from == chart.from) 0f else x(gap.from)
            val to = if (gap.to == chart.to) size.width else x(gap.to)
            drawRect(colors.rule, Offset(from, top), Size(to - from, bottom - top), alpha = .22f)
            val text = measurer.measure(chart.said(gap), LABEL.copy(color = ink), maxLines = 1, softWrap = false)
            if (text.size.width + 8.dp.toPx() < to - from) drawText(text, topLeft = Offset((from + to - text.size.width) / 2, (top + bottom - text.size.height) / 2))
        }
        chart.band?.let { band ->
            val tall = maxOf(y(band.start) - y(band.endInclusive), 3.dp.toPx())
            drawRect(colors.main, Offset(0f, y(band.endInclusive)), Size(size.width, tall), alpha = .13f)
            if (!isSmall) {
                across(band.start)
                across(band.endInclusive)
                atRight(Math.round(band.endInclusive).toString()) { y(band.endInclusive) - it.size.height - 1.dp.toPx() }
                atRight(Math.round(band.start).toString()) { y(band.start) + 1.dp.toPx() }
            }
        }
        chart.level?.let(::across)
        val marks = chart.marks.filter { it.at > chart.from && it.at < chart.to }
        marks.forEach { drawLine(colors.rule, Offset(x(it.at), line + 2.dp.toPx()), Offset(x(it.at), bottom), 1.dp.toPx()) }
        row(measurer, marks.map { x(it.at) to it.word }, 0f, LABEL.copy(color = ink))
        clipRect {
            if (chart.usual.isNotEmpty()) drawPath(path(chart.usual), ink, style = Stroke(2.dp.toPx(), pathEffect = dashes()))
            for (piece in chart.pieces) {
                drawPath(path(piece), colors.main, style = Stroke(3.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
                // One by itself is no line.
                if (piece.size == 1 && !chart.dots) drawCircle(colors.main, 2.5.dp.toPx(), Offset(x(piece[0].at), y(piece[0].value)))
            }
            if (chart.dots) chart.readings.forEach { drawCircle(colors.main, 4.dp.toPx(), Offset(x(it.at), y(it.value))) }
            else if (marker == null) chart.inside.lastOrNull()?.let { drawCircle(colors.main, 5.dp.toPx(), Offset(x(it.at), y(it.value))) }
        }
        chart.ticks.forEach { drawLine(colors.rule, Offset(x(it.at), bottom), Offset(x(it.at), bottom + 5.dp.toPx()), 1.dp.toPx()) }
        // Days all have to be there; hours can be left out.
        val room = if (chart.dots && chart.ticks.size == Charts.WEEK) size.width / Charts.WEEK - 5.dp.toPx() else Float.MAX_VALUE
        row(measurer, chart.ticks.map { x(it.at) to it.word }, bottom + 6.dp.toPx(), measurer.fitting(chart.ticks.map { it.word }, ink, room))
        if (marker != null) {
            val at = chart.timeAt(marker)
            val reading = chart.read(at)
            val here = x(reading?.at ?: at)
            drawLine(ink, Offset(here, top), Offset(here, bottom), 2.dp.toPx())
            if (reading != null) {
                drawCircle(ground, 9.dp.toPx(), Offset(here, y(reading.value)))
                drawCircle(colors.main, 7.dp.toPx(), Offset(here, y(reading.value)))
            }
        }
    }
}

private fun along(x: Float, width: Float, edge: Float) = ((x - edge) / (width - 2 * edge)).coerceIn(0f, 1f)

/** [words], [isSmall]: as for a line; there the bars have no numbers. */
@Composable
fun BarChartView(chart: BarChart, words: String, height: Dp, isSmall: Boolean = false) {
    val colors = ChartColors.now()
    val ink = LocalContentColor.current
    val measurer = rememberTextMeasurer()
    Canvas(Modifier.fillMaxWidth().height(height.withText()).semantics { contentDescription = words; role = Role.Image }) {
        val line = measurer.measure("0", LABEL).size.height
        val top = if (isSmall) 8.dp.toPx() else line + 4.dp.toPx()
        val bottom = size.height - line - 4.dp.toPx()
        val slot = size.width / chart.bars.size
        fun y(value: Double) = (bottom - (value - chart.low) / (chart.high - chart.low) * (bottom - top)).toFloat()
        chart.lines.forEach { drawLine(colors.rule, Offset(0f, y(it)), Offset(size.width, y(it)), 1.dp.toPx(), pathEffect = dashes()) }
        val tops = measurer.fitting(chart.bars.mapNotNull { it.top }, ink, slot - 2.dp.toPx())
        val labels = measurer.fitting(chart.bars.map { it.label }, ink, slot - 4.dp.toPx())
        chart.bars.forEachIndexed { i, bar ->
            val left = i * slot
            fun centred(text: TextLayoutResult, y: Float) = drawText(text, topLeft = Offset(left + (slot - text.size.width) / 2, y))
            if (bar.pieces.isEmpty()) {
                drawRect(colors.rule, Offset(left + slot * .09f, top), Size(slot * .82f, bottom - top), alpha = .22f)
                measurer.measure("?", LABEL.copy(color = ink)).let { centred(it, (top + bottom - it.size.height) / 2) }
            }
            for (piece in bar.pieces) {
                val tall = maxOf(y(piece.start) - y(piece.endInclusive), 2.dp.toPx())
                drawRoundRect(colors.main, Offset(left + slot * .2f, y(piece.start) - tall), Size(slot * .6f, tall), CornerRadius(3.dp.toPx()))
            }
            bar.usual?.let { drawLine(ink, Offset(left + slot * .07f, y(it)), Offset(left + slot * .93f, y(it)), 2.5.dp.toPx()) }
            if (!isSmall && bar.top != null && bar.pieces.isNotEmpty()) {
                val text = measurer.measure(bar.top, tops, maxLines = 1, softWrap = false)
                val over = y(bar.pieces.maxOf { it.endInclusive })
                // Over the line of what is usual, if that would run through it.
                val line = bar.usual?.let(::y)?.takeIf { it < over && it > over - text.size.height - 4.dp.toPx() }
                centred(text, (line ?: over) - text.size.height - 2.dp.toPx())
            }
            centred(measurer.measure(bar.label, labels, maxLines = 1, softWrap = false), bottom + 3.dp.toPx())
        }
    }
}

/**
 * A large chart with a marker to drag, on it or with the slider under it, and what it reads there. [read]: the value, and when. [none]: what to
 * say of a time without a reading.
 */
@Composable
fun MovableChart(chart: LineChart, words: String, read: (Reading) -> Pair<String, String>, none: (Instant) -> String) {
    // Null until it's moved: then it stays at the newest reading.
    var moved by remember(chart.from, chart.to) { mutableStateOf<Float?>(null) }
    val marker = moved ?: chart.inside.lastOrNull()?.let { chart.along(it.at) } ?: 1f
    val at = chart.timeAt(marker)
    val reading = if (moved == null) chart.inside.lastOrNull() else chart.read(at)
    val said = reading?.let(read) ?: (none(at) to "")
    LineChartView(chart, words, 210.dp, marker = marker, onMove = { moved = it })
    Column(Modifier.fillMaxWidth()) {
        Text(said.first, Modifier.fillMaxWidth(), textAlign = TextAlign.Center, fontSize = if (reading == null) 16.sp else 21.sp, lineHeight = 26.sp,
            fontWeight = if (reading == null) null else FontWeight.Bold)
        if (said.second.isNotEmpty()) Text(said.second, Modifier.fillMaxWidth(), textAlign = TextAlign.Center)
    }
    Column {
        Text("Move along the chart", Modifier.clearAndSetSemantics {}, fontWeight = FontWeight.SemiBold)
        val colors = ChartColors.now()
        Slider(marker, { moved = it }, Modifier.fillMaxWidth().semantics {
            contentDescription = "Move along the chart"
            stateDescription = "${said.first} ${said.second}".trim()
        }, colors = SliderDefaults.colors(thumbColor = colors.main, activeTrackColor = colors.main, inactiveTrackColor = colors.hair))
    }
}
