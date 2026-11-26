package com.falljepa.mobile.ui.theme

import androidx.compose.ui.unit.dp

/**
 * Shape, spacing and elevation, declared once.
 *
 * What was wrong before: radii were written inline at eight different values (2, 6, 8, 10,
 * 12, 14, 18, 99dp) and spacing was ad-hoc. Nothing was *wrong* per component, but the set
 * had no system — a video panel at 18dp next to a card at 12dp next to a strip at 10dp reads
 * as three people's work. This file is the one place those decisions live.
 *
 * Radii are a three-step ladder plus a pill. Three steps is enough for a product UI: a
 * container, a card, and a control. Anything that needs a fourth value is usually a card
 * that should not exist.
 */
object FjShape {
    /** Inline chips, dots, badges — things too small to carry a real radius. */
    val xs = 6.dp
    /** Controls: buttons, inputs, small tiles. */
    val sm = 10.dp
    /** Cards and list rows — the workhorse. */
    val md = 14.dp
    /** Large containers: the video panel, sheets, the login card. */
    val lg = 20.dp
    /** Fully round: pills, status chips, avatars, circular controls. */
    val pill = 99.dp
}

/**
 * An 8pt-adjacent spacing scale. Not literally 8/16/24 — a 4dp base with a 6 and a 10 in it
 * lets a dense list breathe without forcing every gap to a multiple of eight, which at this
 * text size produces either cramped rows or wasted ones.
 *
 * The rule that matters more than the numbers: space above a heading is larger than space
 * below it, so a heading belongs to the content it introduces.
 */
object FjSpace {
    val xxs = 4.dp
    val xs = 6.dp
    val sm = 10.dp
    val md = 14.dp
    val lg = 20.dp
    val xl = 28.dp
    val xxl = 40.dp

    /** Screen gutter. One value, used by every screen. */
    val gutter = 16.dp
}

/**
 * Elevation as a system, not a per-component shadow.
 *
 * On a near-black surface a drop shadow is nearly invisible — the surface has nowhere darker
 * to fall. So depth here is built from a *raised surface plus a light top edge*, which is how
 * dark interfaces actually signal layering: the card is lighter than the background, and a
 * 1px highlight on its top edge catches the implied overhead light.
 *
 * This is why the app's cards previously read flat: they changed background colour but had no
 * edge, so the eye saw a painted rectangle rather than a lifted plane.
 */
object FjElevation {
    /** Backgrounds one step apart. Deeper = further back. */
    val level0 = FjColors.bg
    val level1 = FjColors.surface
    val level2 = FjColors.surfaceRaised

    /** The top-edge highlight. Low alpha — it should be felt, not seen. */
    val edgeHighlight = androidx.compose.ui.graphics.Color(0x14FFFFFF)
    /** The bottom shadow line, darker than any surface. */
    val edgeShadow = androidx.compose.ui.graphics.Color(0x33000000)
}
