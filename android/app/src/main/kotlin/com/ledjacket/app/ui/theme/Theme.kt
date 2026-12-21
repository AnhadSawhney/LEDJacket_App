package com.ledjacket.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

object LjColors {
  val Bg = Color(0xFF090B10)
  val Surface = Color(0xFF11151E)
  val SurfaceElevated = Color(0xFF171D2B)
  val SurfaceBright = Color(0xFF1F2738)
  val Border = Color(0xFF232C3E)
  val Cyan = Color(0xFF00E5FF)
  val Magenta = Color(0xFFFF2D78)
  val Amber = Color(0xFFFFB300)
  val Green = Color(0xFF00E676)
  val Violet = Color(0xFF8B5CF6)
  val Red = Color(0xFFFF5252)
  val TextPrimary = Color(0xFFEAF0FA)
  val TextSecondary = Color(0xFF8E9BB2)
  val TextMuted = Color(0xFF5B677D)
}

private val DarkScheme = darkColorScheme(
  primary = LjColors.Cyan,
  onPrimary = Color(0xFF001419),
  secondary = LjColors.Magenta,
  onSecondary = Color(0xFFFFFFFF),
  tertiary = LjColors.Amber,
  onTertiary = Color(0xFF1B1100),
  background = LjColors.Bg,
  onBackground = LjColors.TextPrimary,
  surface = LjColors.Surface,
  onSurface = LjColors.TextPrimary,
  surfaceVariant = LjColors.SurfaceElevated,
  onSurfaceVariant = LjColors.TextSecondary,
  outline = LjColors.Border,
  error = LjColors.Red,
)

private val AppTypography = Typography(
  titleLarge = TextStyle(
    fontFamily = FontFamily.SansSerif,
    fontWeight = FontWeight.Bold,
    fontSize = 20.sp,
    letterSpacing = (-0.2).sp,
    color = LjColors.TextPrimary,
  ),
  titleMedium = TextStyle(
    fontFamily = FontFamily.SansSerif,
    fontWeight = FontWeight.SemiBold,
    fontSize = 15.sp,
    letterSpacing = 0.1.sp,
    color = LjColors.TextPrimary,
  ),
  titleSmall = TextStyle(
    fontFamily = FontFamily.SansSerif,
    fontWeight = FontWeight.SemiBold,
    fontSize = 12.sp,
    letterSpacing = 0.6.sp,
    color = LjColors.TextSecondary,
  ),
  bodyMedium = TextStyle(
    fontFamily = FontFamily.SansSerif,
    fontWeight = FontWeight.Normal,
    fontSize = 13.sp,
    color = LjColors.TextPrimary,
  ),
  bodySmall = TextStyle(
    fontFamily = FontFamily.SansSerif,
    fontWeight = FontWeight.Normal,
    fontSize = 11.sp,
    color = LjColors.TextSecondary,
  ),
  labelSmall = TextStyle(
    fontFamily = FontFamily.Monospace,
    fontWeight = FontWeight.Medium,
    fontSize = 10.sp,
    letterSpacing = 0.4.sp,
    color = LjColors.TextSecondary,
  ),
)

@Composable
fun LEDJacketTheme(content: @Composable () -> Unit) {
  MaterialTheme(
    colorScheme = DarkScheme,
    typography = AppTypography,
    content = content,
  )
}
