package coach.app

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * The colours of the look (#275), and no others: one accent, red only for problems and for deleting or stopping. Every colour a Material
 * part may use is set, as one left out would be Material's own, a shade of purple. What is drawn with them is in `Look.kt`.
 */
object CoachColors {
    private val white = Color(0xFFFFFFFF)

    /** Also the square that a new phone scans, which stays dark on [paper] in the dark: cameras need that. */
    val ink = Color(0xFF111111)
    val paper = white

    val light = lightColorScheme().with(accent = Color(0xFF0B4FC4), onAccent = white, page = Color(0xFFF0F1F3), card = white, text = ink,
        small = Color(0xFF4D4D49), line = Color(0xFFDCDEE2), fill = Color(0xFFE6E8EB), red = Color(0xFF9C1C12))

    val dark = darkColorScheme().with(accent = Color(0xFF9DC0FF), onAccent = Color(0xFF071D49), page = Color(0xFF0F1012), card = Color(0xFF1D1E21),
        text = Color(0xFFF3F3EF), small = Color(0xFFB9B9B2), line = Color(0xFF36383D), fill = Color(0xFF2B2D31), red = Color(0xFFFFB3A9))

    /** The medicine alarm's own: everything is white on a blue that fills the screen, and the main button is the other way round. */
    val alarmLight = onBlue(Color(0xFF0B4FC4))
    val alarmDark = onBlue(Color(0xFF08306F))

    private fun onBlue(blue: Color) = darkColorScheme().with(accent = white, onAccent = blue, page = blue, card = blue, text = white,
        small = white, line = white, fill = blue, red = white)

    /** [fill]: behind a switch such as 6 h, 12 h, 24 h, and behind what is off or missing. [line]: inside a card. */
    private fun ColorScheme.with(accent: Color, onAccent: Color, page: Color, card: Color, text: Color, small: Color, line: Color, fill: Color, red: Color) = copy(
        primary = accent, onPrimary = onAccent, primaryContainer = fill, onPrimaryContainer = text, inversePrimary = accent,
        secondary = accent, onSecondary = onAccent, secondaryContainer = fill, onSecondaryContainer = text,
        tertiary = accent, onTertiary = onAccent, tertiaryContainer = fill, onTertiaryContainer = text,
        error = red, onError = onAccent, errorContainer = card, onErrorContainer = red,
        background = page, onBackground = text, surface = card, onSurface = text, surfaceVariant = fill, onSurfaceVariant = small, surfaceTint = card,
        inverseSurface = text, inverseOnSurface = card, outline = small, outlineVariant = line,
        surfaceBright = card, surfaceDim = page, surfaceContainerLowest = card, surfaceContainerLow = card, surfaceContainer = card,
        surfaceContainerHigh = card, surfaceContainerHighest = fill,
    )
}

/** The sizes of the look at normal text; all grow with the phone's. Titles are bold, and small text has its own colour. */
fun coachType(colors: ColorScheme): Typography {
    fun TextStyle.sized(size: Int, line: Int, weight: FontWeight = FontWeight.Normal, color: Color = Color.Unspecified) =
        copy(fontSize = size.sp, lineHeight = line.sp, fontWeight = weight, letterSpacing = 0.sp, color = color)
    return Typography().run {
        copy(
            // Large numbers.
            displayLarge = displayLarge.sized(34, 40, FontWeight.Bold), displayMedium = displayMedium.sized(34, 40, FontWeight.Bold),
            displaySmall = displaySmall.sized(34, 40, FontWeight.Bold),
            // Titles: of a page, a card, and a part of a page.
            headlineLarge = headlineLarge.sized(28, 33, FontWeight.Bold), headlineMedium = headlineMedium.sized(28, 33, FontWeight.Bold),
            headlineSmall = headlineSmall.sized(28, 33, FontWeight.Bold),
            titleLarge = titleLarge.sized(25, 29, FontWeight.Bold), titleMedium = titleMedium.sized(20, 25, FontWeight.Bold),
            titleSmall = titleSmall.sized(18, 25, FontWeight.Bold),
            bodyLarge = bodyLarge.sized(18, 25),
            bodyMedium = bodyMedium.sized(16, 22, color = colors.onSurfaceVariant), bodySmall = bodySmall.sized(16, 22, color = colors.onSurfaceVariant),
            labelLarge = labelLarge.sized(18, 25, FontWeight.SemiBold), labelMedium = labelMedium.sized(16, 22), labelSmall = labelSmall.sized(16, 22),
        )
    }
}

/** What every screen of the app is in, light or dark as the phone is. */
@Composable
fun CoachTheme(content: @Composable () -> Unit) = Look(if (isSystemInDarkTheme()) CoachColors.dark else CoachColors.light, content)

/** What the medicine alarm is in. */
@Composable
fun AlarmTheme(content: @Composable () -> Unit) = Look(if (isSystemInDarkTheme()) CoachColors.alarmDark else CoachColors.alarmLight, content)

@Composable
private fun Look(colors: ColorScheme, content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = colors, typography = coachType(colors), content = content)
}
