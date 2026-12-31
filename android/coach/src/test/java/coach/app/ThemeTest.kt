package coach.app

import androidx.compose.material3.ColorScheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color
import org.junit.Assert.assertEquals
import org.junit.Test

class ThemeTest {
    private fun ColorScheme.used() = mapOf(
        "primary" to primary, "primaryContainer" to primaryContainer, "onPrimaryContainer" to onPrimaryContainer, "inversePrimary" to inversePrimary,
        "secondary" to secondary, "secondaryContainer" to secondaryContainer, "onSecondaryContainer" to onSecondaryContainer,
        "tertiary" to tertiary, "tertiaryContainer" to tertiaryContainer, "onTertiaryContainer" to onTertiaryContainer,
        "background" to background, "onBackground" to onBackground, "surface" to surface, "onSurface" to onSurface, "surfaceVariant" to surfaceVariant,
        "onSurfaceVariant" to onSurfaceVariant, "surfaceTint" to surfaceTint, "outline" to outline, "outlineVariant" to outlineVariant,
        "surfaceDim" to surfaceDim, "surfaceBright" to surfaceBright, "surfaceContainerLow" to surfaceContainerLow, "surfaceContainer" to surfaceContainer,
        "surfaceContainerHigh" to surfaceContainerHigh, "surfaceContainerHighest" to surfaceContainerHighest,
    )

    @Test
    fun `buttons are the blue of the server's pages, and nothing is left in Material's purple`() {
        assertEquals(Color(0xFF0B4FC4), CoachColors.scheme.primary)
        val material = lightColorScheme().used()
        assertEquals(emptyList<String>(), CoachColors.scheme.used().filter { (name, color) -> color == material[name] }.keys.toList())
    }

    @Test
    fun `in the dark it is the light blue of the pages, and nothing is left in Material's purple either`() {
        assertEquals(Color(0xFF9DC0FF), CoachColors.darkScheme.primary)
        val material = darkColorScheme().used()
        assertEquals(emptyList<String>(), CoachColors.darkScheme.used().filter { (name, color) -> color == material[name] }.keys.toList())
    }
}
