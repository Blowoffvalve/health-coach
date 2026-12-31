package coach.app

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.RowScope
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton as MaterialOutlinedButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

/**
 * The colours of the server's pages (`coach/web.py`), which the app shows between its own screens. Every colour the screens use is here:
 * one left out would be Material's own, a shade of purple.
 */
object CoachColors {
    private val white = Color(0xFFFFFFFF)
    private val ink = Color(0xFF111111)
    private val soft = Color(0xFF4D4D49)
    private val line = Color(0xFF8A8A84)
    private val hair = Color(0xFFD2D2CC)
    private val fill = Color(0xFFEEEEEA)
    private val blue = Color(0xFF0B4FC4)
    private val paleBlue = Color(0xFFDCE7FC)
    private val darkBlue = Color(0xFF071D49)
    private val red = Color(0xFF9C1C12)

    val scheme = lightColorScheme(
        primary = blue, onPrimary = white, primaryContainer = paleBlue, onPrimaryContainer = darkBlue, inversePrimary = Color(0xFF9DC0FF),
        secondary = blue, onSecondary = white, secondaryContainer = paleBlue, onSecondaryContainer = darkBlue,
        tertiary = blue, onTertiary = white, tertiaryContainer = paleBlue, onTertiaryContainer = darkBlue,
        error = red, onError = white,
        background = white, onBackground = ink, surface = white, onSurface = ink, surfaceVariant = fill, onSurfaceVariant = soft, surfaceTint = blue,
        inverseSurface = Color(0xFF1D1D1B), inverseOnSurface = Color(0xFFF3F3EF), outline = line, outlineVariant = hair,
        surfaceBright = white, surfaceDim = hair, surfaceContainerLowest = white, surfaceContainerLow = Color(0xFFF7F7F4),
        surfaceContainer = Color(0xFFF3F3EF), surfaceContainerHigh = Color(0xFFF3F3EF), surfaceContainerHighest = fill,
    )

    private val panel = Color(0xFF1D1D1B)
    private val lightInk = Color(0xFFF3F3EF)
    private val lightSoft = Color(0xFFB9B9B2)
    private val darkFill = Color(0xFF2A2A27)
    private val lightBlue = Color(0xFF9DC0FF)
    private val deepBlue = Color(0xFF1B3A70)

    /** The same pages' colours in the dark. */
    val darkScheme = darkColorScheme(
        primary = lightBlue, onPrimary = darkBlue, primaryContainer = deepBlue, onPrimaryContainer = paleBlue, inversePrimary = blue,
        secondary = lightBlue, onSecondary = darkBlue, secondaryContainer = deepBlue, onSecondaryContainer = paleBlue,
        tertiary = lightBlue, onTertiary = darkBlue, tertiaryContainer = deepBlue, onTertiaryContainer = paleBlue,
        error = Color(0xFFFFB3A9), onError = Color(0xFF4A0A04),
        background = panel, onBackground = lightInk, surface = panel, onSurface = lightInk, surfaceVariant = darkFill, onSurfaceVariant = lightSoft,
        surfaceTint = lightBlue, inverseSurface = lightInk, inverseOnSurface = ink, outline = Color(0xFF74746D), outlineVariant = Color(0xFF3A3A36),
        surfaceBright = Color(0xFF3A3A36), surfaceDim = Color(0xFF10100F), surfaceContainerLowest = Color(0xFF10100F), surfaceContainerLow = Color(0xFF232321),
        surfaceContainer = Color(0xFF262624), surfaceContainerHigh = darkFill, surfaceContainerHighest = Color(0xFF32322F),
    )
}

/** What every screen of the app is in. [isDark]: as the phone is, unless a screen is always light. */
@Composable
fun CoachTheme(isDark: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = if (isDark) CoachColors.darkScheme else CoachColors.scheme, content = content)

/** The second choice on a screen, blue as on the server's pages: Material's is grey. Use it instead of that one. */
@Composable
fun OutlinedButton(onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, content: @Composable RowScope.() -> Unit) {
    val colors = MaterialTheme.colorScheme
    MaterialOutlinedButton(onClick, modifier, enabled, colors = ButtonDefaults.outlinedButtonColors(contentColor = colors.primary),
        border = BorderStroke(1.dp, if (enabled) colors.primary else colors.outlineVariant), content = content)
}
