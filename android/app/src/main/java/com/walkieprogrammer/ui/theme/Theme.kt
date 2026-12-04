package com.walkieprogrammer.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** Palette copied from walkie_programmer/ui/theme.py: the Windows app's dark terminal look. */
object Palette {
    val bg = Color(0xFF0B0F14)       // window background
    val panel = Color(0xFF111822)    // frames, toolbars
    val field = Color(0xFF0E141B)    // entries, grid
    val field2 = Color(0xFF131C26)   // alternate grid rows
    val border = Color(0xFF1F2B3A)
    val text = Color(0xFFC7D2DE)
    val dim = Color(0xFF6B7A8C)
    val accent = Color(0xFF3DFF8F)   // neon green: primary actions, selection
    val accent2 = Color(0xFF2AD4FF)  // cyan: headings, links
    val warn = Color(0xFFFFB454)
    val danger = Color(0xFFFF5C7A)
    val selFg = Color(0xFF06110B)
}

/** Monospace everywhere, like the Windows app. (JetBrains Mono can replace the system mono later.) */
val Mono: FontFamily = FontFamily.Monospace

private fun mono(size: Int, weight: FontWeight = FontWeight.Normal) =
    TextStyle(fontFamily = Mono, fontSize = size.sp, fontWeight = weight, color = Palette.text)

val WalkieTypography = Typography(
    titleLarge = mono(18, FontWeight.Bold),
    titleMedium = mono(15, FontWeight.Bold),
    bodyLarge = mono(14),
    bodyMedium = mono(13),
    bodySmall = mono(12),
    labelLarge = mono(13, FontWeight.Bold),
    labelMedium = mono(12),
    labelSmall = mono(11),
)

private val WalkieColors = darkColorScheme(
    primary = Palette.accent,
    onPrimary = Palette.selFg,
    secondary = Palette.accent2,
    onSecondary = Palette.selFg,
    tertiary = Palette.warn,
    error = Palette.danger,
    onError = Palette.selFg,
    background = Palette.bg,
    onBackground = Palette.text,
    surface = Palette.panel,
    onSurface = Palette.text,
    surfaceVariant = Palette.field,
    onSurfaceVariant = Palette.dim,
    outline = Palette.border,
    outlineVariant = Palette.border,
)

@Composable
fun WalkieTheme(content: @Composable () -> Unit) {
    isSystemInDarkTheme() // the look is dark regardless of the system setting; the call keeps the import honest
    MaterialTheme(colorScheme = WalkieColors, typography = WalkieTypography, content = content)
}
