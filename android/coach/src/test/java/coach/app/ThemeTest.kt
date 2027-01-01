package coach.app

import androidx.compose.material3.ColorScheme
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.sp
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The look of the spec (#275): its table of colours, and its sizes. */
class ThemeTest {
    private fun ColorScheme.used() = mapOf(
        "primary" to primary, "onPrimary" to onPrimary, "primaryContainer" to primaryContainer, "onPrimaryContainer" to onPrimaryContainer,
        "inversePrimary" to inversePrimary, "secondary" to secondary, "onSecondary" to onSecondary, "secondaryContainer" to secondaryContainer,
        "onSecondaryContainer" to onSecondaryContainer, "tertiary" to tertiary, "onTertiary" to onTertiary, "tertiaryContainer" to tertiaryContainer,
        "onTertiaryContainer" to onTertiaryContainer, "error" to error, "onError" to onError, "errorContainer" to errorContainer,
        "onErrorContainer" to onErrorContainer, "background" to background, "onBackground" to onBackground, "surface" to surface,
        "onSurface" to onSurface, "surfaceVariant" to surfaceVariant, "onSurfaceVariant" to onSurfaceVariant, "surfaceTint" to surfaceTint,
        "inverseSurface" to inverseSurface, "inverseOnSurface" to inverseOnSurface, "outline" to outline, "outlineVariant" to outlineVariant,
        "surfaceDim" to surfaceDim, "surfaceBright" to surfaceBright, "surfaceContainerLowest" to surfaceContainerLowest,
        "surfaceContainerLow" to surfaceContainerLow, "surfaceContainer" to surfaceContainer, "surfaceContainerHigh" to surfaceContainerHigh,
        "surfaceContainerHighest" to surfaceContainerHighest,
    )

    private fun outside(scheme: ColorScheme, vararg table: Long) = scheme.used().filterValues { it !in table.map(::Color) }.keys

    @Test
    fun `no colour is outside the table, in light or dark`() {
        assertEquals(emptySet<String>(), outside(CoachColors.light, 0xFF0B4FC4, 0xFFFFFFFF, 0xFFF0F1F3, 0xFF111111, 0xFF4D4D49, 0xFFDCDEE2, 0xFFE6E8EB, 0xFF9C1C12))
        assertEquals(emptySet<String>(), outside(CoachColors.dark, 0xFF9DC0FF, 0xFF071D49, 0xFF0F1012, 0xFF1D1E21, 0xFFF3F3EF, 0xFFB9B9B2, 0xFF36383D, 0xFF2B2D31, 0xFFFFB3A9))
    }

    @Test
    fun `each colour is where the table has it`() {
        fun ColorScheme.table() = listOf(primary, onPrimary, background, surface, onSurface, onSurfaceVariant, outlineVariant, surfaceVariant, error)
        assertEquals(listOf(0xFF0B4FC4, 0xFFFFFFFF, 0xFFF0F1F3, 0xFFFFFFFF, 0xFF111111, 0xFF4D4D49, 0xFFDCDEE2, 0xFFE6E8EB, 0xFF9C1C12).map(::Color), CoachColors.light.table())
        assertEquals(listOf(0xFF9DC0FF, 0xFF071D49, 0xFF0F1012, 0xFF1D1E21, 0xFFF3F3EF, 0xFFB9B9B2, 0xFF36383D, 0xFF2B2D31, 0xFFFFB3A9).map(::Color), CoachColors.dark.table())
    }

    @Test
    fun `the alarm is white on its own blue, in light and dark`() {
        assertEquals(emptySet<String>(), outside(CoachColors.alarmLight, 0xFF0B4FC4, 0xFFFFFFFF))
        assertEquals(emptySet<String>(), outside(CoachColors.alarmDark, 0xFF08306F, 0xFFFFFFFF))
        for ((alarm, blue) in listOf(CoachColors.alarmLight to 0xFF0B4FC4, CoachColors.alarmDark to 0xFF08306F)) alarm.run {
            assertEquals(List(3) { Color(blue) }, listOf(background, surface, onPrimary))
            assertEquals(List(4) { Color.White }, listOf(onBackground, onSurface, onSurfaceVariant, primary))
        }
    }

    @Test
    fun `the home screen widgets have the same colours`() {
        fun resources(folder: String) = Regex("""<color name="(\w+)">#(\w{6})</color>""").findAll(File("src/main/res/$folder/colors.xml").readText())
            .map { it.groupValues }.associate { (_, name, hex) -> name to Color(0xFF000000 or hex.toLong(16)) }.also { assertEquals(5, it.size) }
        fun ColorScheme.named(alarm: ColorScheme) = mapOf("card" to surface, "text" to onSurface, "accent" to primary, "on_accent" to onPrimary, "alarm" to alarm.background)
        assertEquals(CoachColors.light.named(CoachColors.alarmLight), resources("values"))
        assertEquals(CoachColors.dark.named(CoachColors.alarmDark), resources("values-night"))
    }

    @Test
    fun `text is as large as the spec says`() {
        val type = coachType(CoachColors.light)
        assertEquals(listOf(18.sp, 18.sp, 16.sp, 16.sp, 28.sp, 34.sp),
            listOf(type.bodyLarge, type.labelLarge, type.bodyMedium, type.bodySmall, type.headlineSmall, type.displaySmall).map { it.fontSize })
    }

    @Test
    fun `no part of the look has a content description, which a screen reader says in place of what a field holds`() =
        assertEquals(false, "contentDescription" in File("src/main/java/coach/app/Look.kt").readText())

    @Test
    fun `screens take their colours, buttons, cards and fields from the look`() {
        val own = setOf("Theme.kt", "Look.kt")
        val banned = Regex("""Color\(0x|Color\.(White|Black|Red|Gray)|import androidx\.compose\.material3\.(Button|OutlinedButton|TextButton|Card|OutlinedTextField|RadioButton)$|colorScheme\.error""")
        val files = File("src/main/java/coach/app").listFiles().orEmpty().filter { it.name !in own }
        assertTrue(files.isNotEmpty())
        assertEquals(emptyList<String>(), files.flatMap { file -> file.readLines().filter(banned::containsMatchIn).map { "${file.name}: ${it.trim()}" } })
    }
}
