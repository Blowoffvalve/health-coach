package coach.app

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button as MaterialButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton as MaterialOutlinedButton
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton as MaterialTextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.error
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/*
 * The parts that every screen is made of, in the look of the spec (#275). Buttons, cards and fields have their own here, some under the name
 * of Material's: that one has other sizes and colours.
 */

/** 18 inside a card and between what is on a page. */
val GAP = 18.dp
private val CARD = RoundedCornerShape(20.dp)
private val BUTTON = RoundedCornerShape(11.dp)
private val BUTTON_HEIGHT = 56.dp

/** Whether what stands side by side at normal text goes under each other. */
@Composable
fun isLargeText(): Boolean = LocalDensity.current.fontScale > 1.3f

// Icons ------------------------------------------------------------------------------

/** Thin outlines, always beside words, as the wireframes draw them. */
enum class CoachIcon(path: String) {
    BACK("M15 5l-7 7 7 7"), NEXT("M9 5l7 7-7 7"), ADD("M12 5v14M5 12h14"), CHECK("M4 13l5 5L20 6"), NO("M6 6l12 12M18 6L6 18"), MORE("M4 11h2v2H4zM11 11h2v2h-2zM18 11h2v2h-2z"),
    WARN("M12 3l10 18H2zM12 10v5M12 18h.01"), STOP("M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.7 5.7l12.6 12.6"),
    PILL("M10.5 20.5a4.95 4.95 0 0 1-7-7l10-10a4.95 4.95 0 0 1 7 7zM8.5 8.5l7 7"), BELL("M6 9a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 21h4"),
    HEART("M12 21C5 15 2 12 2 8a5 5 0 0 1 10-2 5 5 0 0 1 10 2c0 4-3 7-10 13z"), WALK("M4 20h16M6 20V10M11 20V5M16 20v-7"),
    MOON("M20 14A8 8 0 1 1 10 4a7 7 0 0 0 10 10z"), FORK("M7 3v7a2 2 0 0 0 4 0V3M9 12v9M17 21V3c-3 2-4 6-3 10h3"),
    SCALE("M4 4h16v16H4zM8 9a5 5 0 0 1 8 0zM12 9l1-2"), GEAR("M4 7h9M17 7h3M4 17h3M11 17h9M15 4v6M9 14v6"), HOUSE("M3 11l9-8 9 8M6 9v12h12V9"),
    USER("M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0"), LOCK("M5 11h14v10H5zM8 11V8a4 4 0 0 1 8 0v3"),
    PEOPLE("M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2M16 3.5a4 4 0 0 1 0 7.5M19 14.5a5 5 0 0 1 3 4.5V21"),
    PHONE("M7 2h10v20H7zM11 18h2"), SHARE("M12 15V3M8 7l4-4 4 4M5 12v9h14v-9"), DOC("M6 2h8l5 5v15H6zM9 12h7M9 16h7"),
    CAMERA("M3 7h4l2-3h6l2 3h4v13H3zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"), MIC("M9 4a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4"),
    MESSAGE("M3 4h18v13H9l-6 4z");

    val image: ImageVector by lazy {
        ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f).addPath(addPathNodes(path), stroke = SolidColor(CoachColors.ink),
            strokeLineWidth = 2f, strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round).build()
    }
}

/** [icon] beside words, which say the same: a screen reader skips it. It grows with them up to [most], from [size] at normal text. */
@Composable
fun Sign(icon: CoachIcon, color: Color = MaterialTheme.colorScheme.primary, modifier: Modifier = Modifier, most: Dp = 40.dp, size: TextUnit = 25.sp) {
    val now = with(LocalDensity.current) { size.toDp() }.coerceAtMost(most)
    Icon(icon.image, null, modifier.size(now), tint = color)
}

// Words ------------------------------------------------------------------------------

@Composable
fun PageTitle(text: String) = Text(text, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)

/** What a card is about. */
@Composable
fun CardTitle(text: String) = Text(text, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge)

/** Over a part of a page. */
@Composable
fun PartTitle(text: String) = Text(text, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)

/** Small print. */
@Composable
fun Small(text: String) = Text(text, style = MaterialTheme.typography.bodyMedium)

/** Something went wrong, or can't be right: in red, with a sign and in words, as not everyone sees the red. */
@Composable
fun Problem(text: String) {
    val red = MaterialTheme.colorScheme.error
    Row(horizontalArrangement = Arrangement.spacedBy(9.dp), verticalAlignment = Alignment.CenterVertically) {
        Sign(CoachIcon.WARN, red)
        Text(text, color = red, fontWeight = FontWeight.SemiBold)
    }
}

/** A [Problem] that a card is about, or a whole page ([isPage]). */
@Composable
fun ProblemTitle(text: String, isPage: Boolean = false) {
    val red = MaterialTheme.colorScheme.error
    Row(horizontalArrangement = Arrangement.spacedBy(9.dp), verticalAlignment = Alignment.CenterVertically) {
        Sign(CoachIcon.WARN, red)
        Text(text, Modifier.semantics { heading() }, color = red, style = MaterialTheme.typography.run { if (isPage) headlineSmall else titleLarge })
    }
}

// Buttons ----------------------------------------------------------------------------

private val INSIDE_BUTTON = PaddingValues(horizontal = 14.dp, vertical = 8.dp)

/** The main thing to do on a screen, which has one of these at most: with [isFilled] false it is an outline, for a second one. */
@Composable
fun Button(onClick: () -> Unit, modifier: Modifier = Modifier.fillMaxWidth(), enabled: Boolean = true, isFilled: Boolean = true, shape: Shape = BUTTON, content: @Composable RowScope.() -> Unit) {
    if (!isFilled) return OutlinedButton(onClick, modifier, enabled, shape, content)
    Filled(onClick, modifier, enabled, MaterialTheme.colorScheme.primary, MaterialTheme.colorScheme.onPrimary, shape, content)
}

/** Words that take more than a line are in the middle too. */
@Composable
private fun RowScope.Centred(content: @Composable RowScope.() -> Unit) = ProvideTextStyle(LocalTextStyle.current.copy(textAlign = TextAlign.Center)) { content() }

@Composable
private fun Filled(onClick: () -> Unit, modifier: Modifier, enabled: Boolean, color: Color, onColor: Color, shape: Shape = BUTTON, content: @Composable RowScope.() -> Unit) {
    val colors = MaterialTheme.colorScheme
    MaterialButton(onClick, modifier.heightIn(min = BUTTON_HEIGHT), enabled, shape, contentPadding = INSIDE_BUTTON, content = { Centred(content) },
        colors = ButtonDefaults.buttonColors(color, onColor, disabledContainerColor = colors.surfaceVariant, disabledContentColor = colors.onSurfaceVariant))
}

/** Anything else to do on a screen. */
@Composable
fun OutlinedButton(onClick: () -> Unit, modifier: Modifier = Modifier.fillMaxWidth(), enabled: Boolean = true, shape: Shape = BUTTON, content: @Composable RowScope.() -> Unit) =
    Outlined(onClick, modifier, enabled, MaterialTheme.colorScheme.primary, shape, content)

@Composable
private fun Outlined(onClick: () -> Unit, modifier: Modifier, enabled: Boolean, color: Color, shape: Shape = BUTTON, content: @Composable RowScope.() -> Unit) {
    val colors = MaterialTheme.colorScheme
    MaterialOutlinedButton(onClick, modifier.heightIn(min = BUTTON_HEIGHT), enabled, shape, contentPadding = INSIDE_BUTTON, content = { Centred(content) },
        colors = ButtonDefaults.outlinedButtonColors(contentColor = color, disabledContentColor = colors.onSurfaceVariant),
        border = BorderStroke(2.dp, if (enabled) color else colors.outlineVariant))
}

/** Deletes or stops something, in red. [isFilled]: the last one, after which it happens. */
@Composable
fun StopButton(text: String, enabled: Boolean = true, isFilled: Boolean = false, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val words: @Composable RowScope.() -> Unit = { ButtonText(text) }
    if (isFilled) Filled(onClick, Modifier.fillMaxWidth(), enabled, colors.error, colors.onError, content = words)
    else Outlined(onClick, Modifier.fillMaxWidth(), enabled, colors.error, content = words)
}

/** Words to tap, without a box around them. [isStop]: it deletes something. */
@Composable
fun TextButton(onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, isStop: Boolean = false, content: @Composable RowScope.() -> Unit) {
    val colors = MaterialTheme.colorScheme
    MaterialTextButton(onClick, modifier.heightIn(min = BUTTON_HEIGHT), enabled, BUTTON, contentPadding = PaddingValues(horizontal = 4.dp, vertical = 8.dp),
        colors = ButtonDefaults.textButtonColors(contentColor = if (isStop) colors.error else colors.primary, disabledContentColor = colors.onSurfaceVariant), content = content)
}

/** What a button says, with an [icon] before it. */
@Composable
fun RowScope.ButtonText(text: String, icon: CoachIcon? = null) {
    icon?.let { Sign(it, LocalContentColor.current, Modifier.padding(end = 9.dp)) }
    Text(text, Modifier.weight(1f, fill = false))
}

/** At the top of a page: to the one before it, which [to] names. */
@Composable
fun BackLink(to: String, onClick: () -> Unit) = TextButton(onClick) {
    Sign(CoachIcon.BACK, modifier = Modifier.padding(end = 7.dp))
    Text(to)
}

/** Buttons beside each other, equally wide, or under each other as soon as the words of one don't fit on a line. */
@Composable
fun SideBySide(content: @Composable () -> Unit) = Layout(content) { buttons, room ->
    val gap = 12.dp.roundToPx()
    val each = (room.maxWidth - gap * (buttons.size - 1)) / buttons.size.coerceAtLeast(1)
    if (buttons.all { it.maxIntrinsicWidth(Constraints.Infinity) <= each }) {
        val high = buttons.maxOfOrNull { it.minIntrinsicHeight(each) } ?: 0
        val placed = buttons.map { it.measure(Constraints(each, each, high)) }
        layout(room.maxWidth, placed.maxOfOrNull { it.height } ?: 0) { placed.forEachIndexed { i, button -> button.placeRelative(i * (each + gap), 0) } }
    } else {
        val placed = buttons.map { it.measure(Constraints.fixedWidth(room.maxWidth)) }
        layout(room.maxWidth, placed.sumOf { it.height } + gap * (placed.size - 1)) {
            var y = 0
            placed.forEach { button -> button.placeRelative(0, y); y += button.height + gap }
        }
    }
}

// Cards and rows ---------------------------------------------------------------------

/** One subject, on the grey page. */
@Composable
fun Card(modifier: Modifier = Modifier, onClickLabel: String? = null, onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) = Column(
    modifier.fillMaxWidth().clip(CARD).background(MaterialTheme.colorScheme.surface)
        .then(if (onClick == null) Modifier else Modifier.clickable(role = Role.Button, onClickLabel = onClickLabel, onClick = onClick))
        .padding(horizontal = cardSides(), vertical = GAP),
    Arrangement.spacedBy(11.dp), content = content,
)

/** Less with large text, or words in it would break across lines. */
@Composable
private fun cardSides(): Dp = if (isLargeText()) 12.dp else GAP

/** The rows of a list, in one card with thin lines between them. */
@Composable
fun Rows(content: @Composable ColumnScope.() -> Unit) =
    Column(Modifier.fillMaxWidth().clip(CARD).background(MaterialTheme.colorScheme.surface), content = content)

/** A row of [Rows]. The line is at its top, just outside it, so the card cuts off the first one's. */
@Composable
fun ListRow(modifier: Modifier = Modifier, content: @Composable RowScope.() -> Unit) {
    val line = MaterialTheme.colorScheme.outlineVariant
    val sides = cardSides()
    Row(
        Modifier.drawBehind {
            val wide = 1.dp.toPx()
            drawLine(line, Offset(sides.toPx(), -wide / 2), Offset(size.width - sides.toPx(), -wide / 2), wide)
        }.then(modifier).fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = sides, vertical = 12.dp),
        Arrangement.spacedBy(if (isLargeText()) 10.dp else 14.dp), Alignment.CenterVertically, content,
    )
}

/** In a [ListRow]: [words] with [rest] beside them, or under them with large text. */
@Composable
fun RowScope.BesideOrUnder(words: @Composable () -> Unit, rest: @Composable RowScope.() -> Unit) {
    if (!isLargeText()) {
        Box(Modifier.weight(1f)) { words() }
        rest()
    } else Column(Modifier.weight(1f)) {
        words()
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically, content = rest)
    }
}

/** A line to tap, large enough for unsteady hands; without [onClick], one to read. */
@Composable
fun BigRow(title: String, detail: String? = null, icon: CoachIcon? = null, onClick: (() -> Unit)? = null) =
    ListRow(if (onClick == null) Modifier else Modifier.clickable(role = Role.Button, onClick = onClick)) {
        icon?.let { Sign(it, most = 28.dp) }
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            detail?.let { Small(it) }
        }
        if (onClick != null) Sign(CoachIcon.NEXT, MaterialTheme.colorScheme.onSurfaceVariant, most = 28.dp)
    }

// Choosing and typing ------------------------------------------------------------------

/** One of a few [options], beside each other as far as they fit. */
@Composable
fun <T> OneOf(options: List<Pair<T, String>>, chosen: T?, onChoose: (T) -> Unit) =
    FlowRow(Modifier.fillMaxWidth().selectableGroup(), Arrangement.spacedBy(20.dp)) {
        for ((value, label) in options) Option(value == chosen, { onChoose(value) }) { Text(label) }
    }

@Composable
fun Option(isChosen: Boolean, onChoose: () -> Unit, modifier: Modifier = Modifier, words: @Composable () -> Unit) =
    Row(modifier.heightIn(min = BUTTON_HEIGHT).selectable(isChosen, role = Role.RadioButton, onClick = onChoose).padding(vertical = 8.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
        RadioButton(isChosen, onClick = null)
        words()
    }

/**
 * Something to type, with what it is above it: in the box, a long [label] would be cut off. [help]: small print under it.
 *
 * The label is part of the field, as Material's own is, so a screen reader says it with what the field holds. Not as its content description:
 * that is read in place of what was typed.
 */
@Composable
fun Field(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier.fillMaxWidth(),
    label: String,
    enabled: Boolean = true,
    placeholder: String? = null,
    help: String? = null,
    isError: Boolean = false,
    singleLine: Boolean = false,
    minHeight: Dp = BUTTON_HEIGHT,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
) = Column(modifier, Arrangement.spacedBy(6.dp)) {
    val scheme = MaterialTheme.colorScheme
    val colors = OutlinedTextFieldDefaults.colors(focusedContainerColor = scheme.surface, unfocusedContainerColor = scheme.surface,
        errorContainerColor = scheme.surface, disabledContainerColor = scheme.surfaceVariant, disabledBorderColor = scheme.outlineVariant,
        disabledPlaceholderColor = scheme.onSurfaceVariant)
    val touches = remember { MutableInteractionSource() }
    BasicTextField(value, onValueChange, Modifier.fillMaxWidth().semantics(mergeDescendants = true) { if (isError) error("That can’t be right") }, enabled,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) scheme.onSurface else scheme.onSurfaceVariant),
        keyboardOptions = keyboardOptions, singleLine = singleLine, interactionSource = touches,
        cursorBrush = SolidColor(if (isError) scheme.error else scheme.primary)) { typing ->
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(label, fontWeight = FontWeight.SemiBold)
            Box(Modifier.fillMaxWidth().heightIn(min = minHeight), propagateMinConstraints = true) {
                OutlinedTextFieldDefaults.DecorationBox(value, typing, enabled, singleLine, VisualTransformation.None, touches, isError,
                    placeholder = placeholder?.let { { Text(it) } }, colors = colors,
                    container = { OutlinedTextFieldDefaults.Container(enabled, isError, touches, colors = colors, shape = BUTTON) })
            }
        }
    }
    help?.let { Small(it) }
}
