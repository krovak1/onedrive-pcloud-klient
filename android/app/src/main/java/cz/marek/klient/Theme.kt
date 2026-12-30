package cz.marek.klient

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance

/** Motivy jako NewsForge a AudioForge. Tmavý a světlý mají barvu cloudu: OneDrive modrou, pCloud oranžovou, stejně jako na počítači. */
class Pal(
    val key: String, val label: String, val dark: Boolean,
    val bg: Color, val side: Color, val surface: Color, val surface2: Color, val hover: Color, val border: Color,
    val text: Color, val muted: Color, val accent: Color, val accent2: Color, val ok: Color, val bad: Color, val sel: Color,
) {
    /** Písmo na barvě motivu: na světlých odstínech tmavé, ať se dá přečíst. */
    val on: Color get() = if (accent.luminance() > .26f) Color(0xFF11151A) else Color.White
}

private val pc = BuildConfig.CLOUD == "pc"
/** Barva značky pro ikony, oznámení a widgety. */
val BRAND: Long = if (pc) 0xFFFF8A2B else 0xFF4C8DFF

private fun c(h: Long) = Color(0xFF000000 or h)

val PALETTES = listOf(
    Pal("dark", "Tmavý", true, c(0x0D1014), c(0x11151A), c(0x161B21), c(0x1C222A), c(0x232A33), c(0x262D36),
        c(0xE8EBF0), c(0x8A94A3), if (pc) c(0xFF8A2B) else c(0x4C8DFF), if (pc) c(0xD9680F) else c(0x2459C2), c(0x22C55E), c(0xEF4444), if (pc) c(0x3F2A17) else c(0x1B2E52)),
    Pal("light", "Světlý", false, c(0xF3F5F8), c(0xFFFFFF), c(0xFFFFFF), c(0xF0F3F6), c(0xE8EDF2), c(0xDDE3EA),
        c(0x141A22), c(0x5F6B7A), if (pc) c(0xBF5406) else c(0x2A63D4), if (pc) c(0xE07A12) else c(0x4C8DFF), c(0x16A34A), c(0xDC2626), if (pc) c(0xFBE4CF) else c(0xDCE8FD)),
    Pal("mussel", "Mušle", false, c(0xF4F2F8), c(0xECE9F4), c(0xFFFFFF), c(0xF4F1F9), c(0xE8E3F2), c(0xDDD7E8),
        c(0x1C1E35), c(0x6A6782), c(0x3D4A8F), c(0x7B5AA6), c(0x17876A), c(0xC0334F), c(0xE1DDF3)),
    Pal("retro", "Retro", true, c(0x1D1D2B), c(0x232334), c(0x29293D), c(0x323249), c(0x3B3B56), c(0x45455F), c(0xE6E6EF), c(0x9C9CB6), c(0x2EE62E), c(0xC9A63A), c(0x2EE62E), c(0xEF4444), c(0x1F4A2B)),
    Pal("amber", "Jantar", true, c(0x12100C), c(0x17140F), c(0x1F1B14), c(0x28231A), c(0x332C20), c(0x3A3224), c(0xF3EAD9), c(0xA89A80), c(0xF59E0B), c(0xEA580C), c(0x84CC16), c(0xEF4444), c(0x46320E)),
    Pal("neon", "Neon", true, c(0x0E0A18), c(0x130D21), c(0x1A122C), c(0x221839), c(0x2D2049), c(0x33254F), c(0xF1EBFF), c(0x9D8FC0), c(0xEC4899), c(0x8B5CF6), c(0x22D3EE), c(0xF43F5E), c(0x471E49)),
)

private var pal by mutableStateOf(PALETTES[0])

val Ok: Color get() = pal.ok
val Bad: Color get() = pal.bad
val Pal0: Pal get() = pal
val Border: Color get() = pal.border
val Sel: Color get() = pal.sel
val Accent2: Color get() = pal.accent2

/** Tlumená barva textu. */
val Dim: Color
    @Composable @ReadOnlyComposable get() = MaterialTheme.colorScheme.onSurfaceVariant

/** Druhá plocha (karty, zástupné plakáty). */
val Surface2: Color
    @Composable @ReadOnlyComposable get() = MaterialTheme.colorScheme.surfaceVariant

val Accent: Color
    @Composable @ReadOnlyComposable get() = MaterialTheme.colorScheme.primary

/** Přechod tlačítek a zvýraznění jako v ostatních aplikacích. */
fun accentBrush() = Brush.linearGradient(listOf(pal.accent, pal.accent2))

/** Pozadí: u Mušle jemný perleťový přechod, jinak plná barva. */
fun bgBrush(): Brush = if (pal.key == "mussel")
    Brush.linearGradient(listOf(c(0xF6F3FA), c(0xF2F4F9), c(0xF6F1F6)))
else Brush.linearGradient(listOf(pal.bg, pal.bg))

@Composable
fun resolvePal(mode: String): Pal = when (mode) {
    "system" -> if (isSystemInDarkTheme()) PALETTES[0] else PALETTES[1]
    else -> PALETTES.firstOrNull { it.key == mode } ?: PALETTES[0]
}

@Composable
fun isDark(mode: String): Boolean = resolvePal(mode).dark

@Composable
fun ForgeTheme(mode: String, content: @Composable () -> Unit) {
    val p = resolvePal(mode)
    if (pal !== p) pal = p
    val scheme = if (p.dark) darkColorScheme(
        primary = p.accent, onPrimary = p.on, background = p.bg, onBackground = p.text,
        surface = p.surface, onSurface = p.text, surfaceVariant = p.surface2, onSurfaceVariant = p.muted,
        secondaryContainer = p.sel, onSecondaryContainer = p.text, error = p.bad,
        outline = p.border, outlineVariant = p.border,
        surfaceContainerLowest = p.surface, surfaceContainerLow = p.surface, surfaceContainer = p.surface2,
        surfaceContainerHigh = p.surface, surfaceContainerHighest = p.surface2,
    ) else lightColorScheme(
        primary = p.accent, onPrimary = p.on, background = p.bg, onBackground = p.text,
        surface = p.surface, onSurface = p.text, surfaceVariant = p.surface2, onSurfaceVariant = p.muted,
        secondaryContainer = p.sel, onSecondaryContainer = p.text, error = p.bad,
        outline = p.border, outlineVariant = p.border,
        surfaceContainerLowest = p.surface, surfaceContainerLow = p.surface, surfaceContainer = p.surface2,
        surfaceContainerHigh = p.surface, surfaceContainerHighest = p.surface2,
    )
    MaterialTheme(colorScheme = scheme) {
        CompositionLocalProvider(LocalContentColor provides p.text, content = content)
    }
}
