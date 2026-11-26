package com.falljepa.mobile.ui.components

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.unit.dp

/**
 * Hand-authored icons. Drawn here rather than borrowed so the fall mark — the app's
 * primary symbol — carries the same stroke weight and round caps as every other glyph.
 * A stock running icon reads as "sport", not "someone fell".
 */
object FjIcons {

    /** Person falling, with impact lines — the product's own mark. */
    val FallAlert: ImageVector by lazy {
        ImageVector.Builder(
            name = "FallAlert", defaultWidth = 44.dp, defaultHeight = 44.dp,
            viewportWidth = 44f, viewportHeight = 44f,
        ).apply {
            // head
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(28.5f, 9.5f)
                arcToRelative(3.2f, 3.2f, 0f, true, true, 0.1f, 0f)
            }
            // torso, angled as if mid-fall
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round,
                strokeLineJoin = androidx.compose.ui.graphics.StrokeJoin.Round) {
                moveTo(27f, 16.5f)
                lineTo(21f, 21f)
                lineTo(17f, 27f)
            }
            // leading arm
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(21f, 21f)
                lineTo(27.5f, 24.5f)
            }
            // trailing arm
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(21f, 21f)
                lineTo(14.5f, 19f)
            }
            // legs
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(17f, 27f)
                lineTo(24f, 31.5f)
                moveTo(17f, 27f)
                lineTo(10.5f, 29f)
            }
            // impact lines under the body
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 3.35f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(7f, 34.5f); lineTo(13f, 34.5f)
                moveTo(15.5f, 38f); lineTo(21.5f, 38f)
                moveTo(24f, 34.5f); lineTo(30f, 34.5f)
            }
        }.build()
    }

    /** History — clock with a counter-clockwise return arrow. */
    val History: ImageVector by lazy {
        ImageVector.Builder(
            name = "History", defaultWidth = 28.dp, defaultHeight = 28.dp,
            viewportWidth = 28f, viewportHeight = 28f,
        ).apply {
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round,
                strokeLineJoin = androidx.compose.ui.graphics.StrokeJoin.Round) {
                moveTo(4.5f, 14f)
                arcToRelative(9.5f, 9.5f, 0f, true, false, 2.8f, -6.7f)
                moveTo(4f, 4.5f); lineTo(4f, 9.5f); lineTo(9f, 9.5f)
            }
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(14f, 9f); lineTo(14f, 14.5f); lineTo(18.5f, 17f)
            }
        }.build()
    }

    /** Person with a status ring — the "current status" tab. */
    val Resident: ImageVector by lazy {
        ImageVector.Builder(
            name = "Resident", defaultWidth = 28.dp, defaultHeight = 28.dp,
            viewportWidth = 28f, viewportHeight = 28f,
        ).apply {
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(14f, 11f)
                arcToRelative(4f, 4f, 0f, true, true, 0.1f, 0f)
            }
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round,
                strokeLineJoin = androidx.compose.ui.graphics.StrokeJoin.Round) {
                moveTo(6.5f, 23f)
                curveTo(7.5f, 18.5f, 10.5f, 16.5f, 14f, 16.5f)
                curveTo(17.5f, 16.5f, 20.5f, 18.5f, 21.5f, 23f)
            }
        }.build()
    }

    /** Plain person — the "my account" tab. Distinct from Resident by having no status ring. */
    val Person: ImageVector by lazy {
        ImageVector.Builder(
            name = "Person", defaultWidth = 28.dp, defaultHeight = 28.dp,
            viewportWidth = 28f, viewportHeight = 28f,
        ).apply {
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round) {
                moveTo(14f, 11f)
                arcToRelative(4f, 4f, 0f, true, true, 0.1f, 0f)
            }
            path(fill = SolidColor(Color.Transparent), stroke = SolidColor(Color.White),
                strokeLineWidth = 2.5f, strokeLineCap = androidx.compose.ui.graphics.StrokeCap.Round,
                strokeLineJoin = androidx.compose.ui.graphics.StrokeJoin.Round) {
                moveTo(6.5f, 23f)
                curveTo(7.5f, 18.5f, 10.5f, 16.5f, 14f, 16.5f)
                curveTo(17.5f, 16.5f, 20.5f, 18.5f, 21.5f, 23f)
            }
        }.build()
    }
}
