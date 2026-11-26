package com.falljepa.mobile.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import com.falljepa.mobile.ui.theme.FjElevation
import com.falljepa.mobile.ui.theme.FjShape

/**
 * A lifted surface.
 *
 * On near-black, a conventional drop shadow does nothing — there is no darker place for it to
 * fall. So the lift is built from two things that do work at this brightness:
 *
 *   1. the card is a step lighter than the background behind it, and
 *   2. a 1px highlight runs along the top edge, as if catching light from above.
 *
 * That second detail is the whole difference between "a rectangle painted a different colour"
 * and "a plane sitting above the page". It is subtle by design: at 8% white it is felt rather
 * than seen, which is what makes it read as material instead of as a border.
 *
 * `border` is deliberately not exposed. A 1px border under a soft shadow is the ghost-card
 * tell — declare elevation one way or not at all.
 */
@Composable
fun FjCard(
    modifier: Modifier = Modifier,
    color: Color = FjElevation.level1,
    radius: Dp = FjShape.md,
    content: @Composable BoxScope.() -> Unit,
) {
    val shape = RoundedCornerShape(radius)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .background(color)
            // The top-edge highlight, painted as a hairline gradient that fades out at both
            // ends so it does not terminate in a visible hard stop at the corners.
            .then(
                Modifier.background(
                    Brush.verticalGradient(
                        0f to FjElevation.edgeHighlight,
                        0.06f to Color.Transparent,
                    )
                )
            ),
        content = content,
    )
}

/**
 * A card that responds to touch. The press state drops the surface one step rather than
 * fading the whole card, which keeps the content legible while still feeling physical.
 */
@Composable
fun FjPressableCard(
    modifier: Modifier = Modifier,
    color: Color = FjElevation.level1,
    pressedColor: Color = FjElevation.level2,
    radius: Dp = FjShape.md,
    enabled: Boolean = true,
    onClick: () -> Unit,
    content: @Composable BoxScope.() -> Unit,
) {
    val interaction = androidx.compose.foundation.interaction.MutableInteractionSource()
    val pressed by interaction.collectIsPressedAsState()
    val shape = RoundedCornerShape(radius)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .background(if (pressed && enabled) pressedColor else color)
            .then(
                Modifier.background(
                    Brush.verticalGradient(
                        0f to FjElevation.edgeHighlight,
                        0.06f to Color.Transparent,
                    )
                )
            )
            .then(
                if (enabled) {
                    Modifier.clickable(
                        interactionSource = interaction,
                        indication = null,
                        onClick = onClick,
                    )
                } else Modifier
            ),
        content = content,
    )
}
