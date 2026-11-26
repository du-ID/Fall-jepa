package com.falljepa.mobile.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * One family carries the whole app: a tuned grotesque for headings, labels, data and body.
 * Product UI does not need a display/body pairing — the hierarchy comes from size and
 * weight, and a second family only adds noise at this density.
 */
private val FjFamily = FontFamily.SansSerif

val FjTypography = Typography(
    displayLarge = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Bold,
        fontSize = 42.sp, lineHeight = 50.sp,
    ),
    headlineMedium = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Bold,
        fontSize = 38.sp, lineHeight = 46.sp,
    ),
    titleLarge = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Bold,
        fontSize = 28.sp, lineHeight = 35.sp,
    ),
    titleMedium = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.SemiBold,
        fontSize = 23.sp, lineHeight = 29.sp,
    ),
    titleSmall = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.SemiBold,
        fontSize = 19.sp, lineHeight = 25.sp,
    ),
    bodyLarge = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Normal,
        fontSize = 20.sp, lineHeight = 28.sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Normal,
        fontSize = 18.sp, lineHeight = 25.sp,
    ),
    labelLarge = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Medium,
        fontSize = 17.sp, lineHeight = 23.sp,
    ),
    labelMedium = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Medium,
        fontSize = 16.sp, lineHeight = 22.sp,
    ),
    labelSmall = TextStyle(
        fontFamily = FjFamily, fontWeight = FontWeight.Medium,
        fontSize = 15.sp, lineHeight = 20.sp,
    ),
)

private val FjScheme = darkColorScheme(
    primary = FjColors.accent,
    onPrimary = FjColors.accentInk,
    primaryContainer = FjColors.watchBg,
    onPrimaryContainer = FjColors.accent,
    secondary = FjColors.section,
    onSecondary = FjColors.accentInk,
    secondaryContainer = FjColors.watchBg,
    onSecondaryContainer = FjColors.section,
    background = FjColors.bg,
    onBackground = FjColors.text,
    surface = FjColors.surface,
    onSurface = FjColors.text,
    surfaceVariant = FjColors.surfaceRaised,
    onSurfaceVariant = FjColors.textSecondary,
    surfaceContainer = FjColors.surface,
    surfaceContainerHigh = FjColors.surfaceRaised,
    surfaceContainerHighest = FjColors.surfaceRaised,
    error = FjColors.critical,
    onError = FjColors.accentInk,
    errorContainer = FjColors.criticalBg,
    onErrorContainer = FjColors.critical,
    outline = FjColors.hairline,
    outlineVariant = FjColors.hairlineSoft,
)

@Composable
fun FallJepaTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = FjScheme,
        typography = FjTypography,
        content = content,
    )
}
