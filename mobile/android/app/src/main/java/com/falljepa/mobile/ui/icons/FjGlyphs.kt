package com.falljepa.mobile.ui.icons

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * The app's icon set, drawn as geometry rather than borrowed glyphs.
 *
 * Why hand-drawn: the previous build used Unicode characters (✓ ⚠ ▾ ⛶) as icons. A glyph
 * is not an icon — it inherits the text face's weight and metrics, its stroke thickness
 * changes with the font, and it sits on the baseline instead of optical centre. On a dark
 * surface at 16dp that reads as unfinished, and it was the single most visible reason the
 * UI looked like a prototype.
 *
 * One geometry, one stroke weight (1.75dp on a 24dp box), round caps and joins — so every
 * icon on screen belongs to the same family. Sizes are passed in; the drawing scales from
 * the 24dp viewport it was authored on.
 */
object FjGlyphs {

    /** Shared stroke weight. Every icon uses it, which is what makes the set cohere. */
    private const val STROKE = 1.75f

    @Composable
    fun Check(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val p = Path().apply {
                moveTo(s * 0.22f, s * 0.52f)
                lineTo(s * 0.42f, s * 0.72f)
                lineTo(s * 0.79f, s * 0.30f)
            }
            drawPath(
                p, color,
                style = Stroke(s / 24f * strokeWidth, cap = StrokeCap.Round, join = StrokeJoin.Round)
            )
        }
    }

    @Composable
    fun Question(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = 2.4f) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            // Deliberately heavier and more geometric than a text "?". At 2.4dp on a 24dp box
            // it reads as a drawn mark; at 1.75dp the proportions matched a font glyph closely
            // enough that the two were indistinguishable at display size.
            val arc = Path().apply {
                moveTo(s * 0.32f, s * 0.34f)
                cubicTo(s * 0.32f, s * 0.12f, s * 0.70f, s * 0.12f, s * 0.70f, s * 0.36f)
                cubicTo(s * 0.70f, s * 0.54f, s * 0.50f, s * 0.54f, s * 0.50f, s * 0.66f)
            }
            drawPath(arc, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawCircle(color, radius = w * 0.70f, center = Offset(s * 0.50f, s * 0.84f))
        }
    }

    @Composable
    fun Warning(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            // Rounded triangle, then the bang.
            val tri = Path().apply {
                moveTo(s * 0.50f, s * 0.16f)
                lineTo(s * 0.91f, s * 0.82f)
                lineTo(s * 0.09f, s * 0.82f)
                close()
            }
            drawPath(
                tri, color,
                style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round)
            )
            drawLine(
                color,
                Offset(s * 0.50f, s * 0.40f), Offset(s * 0.50f, s * 0.58f),
                strokeWidth = w, cap = StrokeCap.Round,
            )
            drawCircle(color, radius = w * 0.60f, center = Offset(s * 0.50f, s * 0.69f))
        }
    }

    @Composable
    fun ChevronDown(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val p = Path().apply {
                moveTo(s * 0.30f, s * 0.42f)
                lineTo(s * 0.50f, s * 0.62f)
                lineTo(s * 0.70f, s * 0.42f)
            }
            drawPath(
                p, color,
                style = Stroke(s / 24f * strokeWidth, cap = StrokeCap.Round, join = StrokeJoin.Round)
            )
        }
    }

    @Composable
    fun Expand(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            val inset = s * 0.20f
            val arm = s * 0.20f
            // Four corner brackets.
            listOf(
                Triple(inset, inset, 1f to 1f),
                Triple(s - inset, inset, -1f to 1f),
                Triple(inset, s - inset, 1f to -1f),
                Triple(s - inset, s - inset, -1f to -1f),
            ).forEach { (x, y, dir) ->
                val (dx, dy) = dir
                drawLine(color, Offset(x, y), Offset(x + arm * dx, y), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(x, y), Offset(x, y + arm * dy), strokeWidth = w, cap = StrokeCap.Round)
            }
        }
    }

    @Composable
    fun Volume(size: Dp = 24.dp, color: Color = Color.White, muted: Boolean = false) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * STROKE
            // Speaker body.
            val body = Path().apply {
                moveTo(s * 0.18f, s * 0.40f)
                lineTo(s * 0.32f, s * 0.40f)
                lineTo(s * 0.46f, s * 0.26f)
                lineTo(s * 0.46f, s * 0.74f)
                lineTo(s * 0.32f, s * 0.60f)
                lineTo(s * 0.18f, s * 0.60f)
                close()
            }
            drawPath(body, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))

            if (muted) {
                // Slash through it, which is the readable "off" signal at this size.
                drawLine(
                    color,
                    Offset(s * 0.62f, s * 0.38f), Offset(s * 0.84f, s * 0.62f),
                    strokeWidth = w, cap = StrokeCap.Round,
                )
                drawLine(
                    color,
                    Offset(s * 0.84f, s * 0.38f), Offset(s * 0.62f, s * 0.62f),
                    strokeWidth = w, cap = StrokeCap.Round,
                )
            } else {
                // Two arcs standing in for sound leaving the speaker.
                drawArc(
                    color, startAngle = -55f, sweepAngle = 110f, useCenter = false,
                    topLeft = Offset(s * 0.44f, s * 0.26f),
                    size = Size(s * 0.30f, s * 0.48f),
                    style = Stroke(w, cap = StrokeCap.Round),
                )
                drawArc(
                    color, startAngle = -55f, sweepAngle = 110f, useCenter = false,
                    topLeft = Offset(s * 0.44f, s * 0.14f),
                    size = Size(s * 0.44f, s * 0.72f),
                    style = Stroke(w, cap = StrokeCap.Round),
                )
            }
        }
    }

    @Composable
    fun Alert(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            // A falling figure: head, torso angled down, and a ground line.
            drawCircle(color, radius = s * 0.10f, center = Offset(s * 0.66f, s * 0.30f))
            val body = Path().apply {
                moveTo(s * 0.58f, s * 0.40f)
                lineTo(s * 0.40f, s * 0.56f)
                lineTo(s * 0.24f, s * 0.52f)
            }
            drawPath(body, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))
            val legs = Path().apply {
                moveTo(s * 0.40f, s * 0.56f)
                lineTo(s * 0.52f, s * 0.70f)
                moveTo(s * 0.40f, s * 0.56f)
                lineTo(s * 0.28f, s * 0.72f)
            }
            drawPath(legs, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawLine(
                color, Offset(s * 0.16f, s * 0.84f), Offset(s * 0.84f, s * 0.84f),
                strokeWidth = w, cap = StrokeCap.Round,
            )
        }
    }

    @Composable
    fun History(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            drawCircle(
                color, radius = s * 0.34f, center = Offset(s * 0.5f, s * 0.52f),
                style = Stroke(w),
            )
            // Hands: back along 12, out along 3.
            drawLine(
                color, Offset(s * 0.5f, s * 0.52f), Offset(s * 0.5f, s * 0.32f),
                strokeWidth = w, cap = StrokeCap.Round,
            )
            drawLine(
                color, Offset(s * 0.5f, s * 0.52f), Offset(s * 0.66f, s * 0.60f),
                strokeWidth = w, cap = StrokeCap.Round,
            )
        }
    }

    @Composable
    fun Person(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            drawCircle(color, radius = s * 0.13f, center = Offset(s * 0.5f, s * 0.30f), style = Stroke(w))
            val shoulders = Path().apply {
                moveTo(s * 0.22f, s * 0.82f)
                cubicTo(s * 0.22f, s * 0.58f, s * 0.78f, s * 0.58f, s * 0.78f, s * 0.82f)
            }
            drawPath(shoulders, color, style = Stroke(w, cap = StrokeCap.Round))
        }
    }

    @Composable
    fun Camera(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            // Body with a lens; the notch on top is what makes it read as a camera.
            val body = Path().apply {
                moveTo(s * 0.12f, s * 0.34f)
                lineTo(s * 0.32f, s * 0.34f)
                lineTo(s * 0.38f, s * 0.24f)
                lineTo(s * 0.62f, s * 0.24f)
                lineTo(s * 0.68f, s * 0.34f)
                lineTo(s * 0.88f, s * 0.34f)
                lineTo(s * 0.88f, s * 0.78f)
                lineTo(s * 0.12f, s * 0.78f)
                close()
            }
            drawPath(body, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawCircle(color, radius = s * 0.13f, center = Offset(s * 0.5f, s * 0.56f), style = Stroke(w))
        }
    }

    @Composable
    fun Back(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            val p = Path().apply {
                moveTo(s * 0.58f, s * 0.26f)
                lineTo(s * 0.34f, s * 0.50f)
                lineTo(s * 0.58f, s * 0.74f)
            }
            drawPath(p, color, style = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    }

    @Composable
    fun Plus(size: Dp = 24.dp, color: Color = Color.White, strokeWidth: Float = STROKE) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val w = s / 24f * strokeWidth
            drawLine(color, Offset(s * 0.5f, s * 0.28f), Offset(s * 0.5f, s * 0.72f), strokeWidth = w, cap = StrokeCap.Round)
            drawLine(color, Offset(s * 0.28f, s * 0.5f), Offset(s * 0.72f, s * 0.5f), strokeWidth = w, cap = StrokeCap.Round)
        }
    }

    @Composable
    fun Play(size: Dp = 24.dp, color: Color = Color.White) {
        Canvas(Modifier.size(size)) {
            val s = this.size.minDimension
            val p = Path().apply {
                moveTo(s * 0.36f, s * 0.24f)
                lineTo(s * 0.80f, s * 0.50f)
                lineTo(s * 0.36f, s * 0.76f)
                close()
            }
            drawPath(p, color)
        }
    }
}
