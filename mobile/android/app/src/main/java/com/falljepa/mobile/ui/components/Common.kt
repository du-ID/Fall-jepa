package com.falljepa.mobile.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.data.Alarm
import com.falljepa.mobile.data.RiskLevel
import com.falljepa.mobile.ui.icons.FjGlyphs
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape
import com.falljepa.mobile.ui.theme.FjSpace

/** Risk level → colour, the one mapping the whole app shares. */
fun RiskLevel.color(): Color = when (this) {
    RiskLevel.SAFE -> FjColors.safe
    RiskLevel.WATCH -> FjColors.watch
    RiskLevel.WARNING -> FjColors.warning
    RiskLevel.CRITICAL -> FjColors.critical
    RiskLevel.UNKNOWN -> FjColors.textTertiary
}

fun RiskLevel.tint(): Color = when (this) {
    RiskLevel.SAFE -> FjColors.safeBg
    RiskLevel.WATCH -> FjColors.watchBg
    RiskLevel.WARNING -> FjColors.warningBg
    RiskLevel.CRITICAL -> FjColors.criticalBg
    RiskLevel.UNKNOWN -> Color.Transparent
}

fun RiskLevel.label(): String = when (this) {
    RiskLevel.SAFE -> "安全"
    RiskLevel.WATCH -> "留意"
    RiskLevel.WARNING -> "警告"
    RiskLevel.CRITICAL -> "危险"
    RiskLevel.UNKNOWN -> "未知"
}

/**
 * Status chip. Colour is never the only carrier — the word sits beside the dot, because
 * a caregiver scanning at a glance should not have to remember a legend.
 */
@Composable
fun StatusChip(level: RiskLevel, modifier: Modifier = Modifier) {
    val c = level.color()
    Row(
        modifier = modifier
            .clip(RoundedCornerShape(99.dp))
            .background(level.tint())
            .padding(horizontal = 10.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Box(
            Modifier
                .size(7.dp)
                .clip(RoundedCornerShape(99.dp))
                .background(c)
        )
        Text(
            text = level.label(),
            color = c,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.SemiBold,
        )
    }
}

@Composable
fun AlertCard(
    alarm: Alarm,
    room: String?,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val bg by animateColorAsState(
        if (pressed) FjColors.surfaceRaised else FjColors.surface,
        label = "alertCardBg",
    )
    val age = alarm.elapsedLabel()
    val severity = alarm.riskLevel.color()

    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 76.dp)
            .clip(RoundedCornerShape(FjShape.md))
            .background(bg)
            .clickable(interactionSource = interaction, indication = null, onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(46.dp).background(alarm.riskLevel.tint(), RoundedCornerShape(FjShape.sm)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(FjIcons.FallAlert, null, Modifier.size(25.dp), tint = severity)
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = "疑似跌倒",
                color = FjColors.text,
                style = MaterialTheme.typography.titleMedium,
            )
            Spacer(Modifier.height(2.dp))
            Text(
                text = "${room ?: "未知房间"} · ${alarm.state.cn()}",
                color = FjColors.textSecondary,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
        Spacer(Modifier.width(8.dp))
        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(age, color = if (alarm.isStale()) FjColors.warning else FjColors.textSecondary, style = MaterialTheme.typography.labelMedium)
            StatusChip(alarm.riskLevel)
        }
        Spacer(Modifier.width(4.dp))
        Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, null, Modifier.size(18.dp), tint = FjColors.textTertiary)
    }
}

fun com.falljepa.mobile.data.AlarmState.cn(): String = when (this) {
    com.falljepa.mobile.data.AlarmState.NEW -> "待处理"
    com.falljepa.mobile.data.AlarmState.ASSIGNED -> "已接手"
    com.falljepa.mobile.data.AlarmState.ACKNOWLEDGED -> "已确认"
    com.falljepa.mobile.data.AlarmState.IN_PROGRESS -> "处理中"
    com.falljepa.mobile.data.AlarmState.RESOLVED -> "已解决"
}

/** Section header — small, quiet, carries the grouping without competing with content. */
@Composable
fun SectionLabel(text: String, trailing: String? = null, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = text,
            color = FjColors.section,
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.SemiBold,
        )
        if (trailing != null) {
            Spacer(Modifier.weight(1f))
            Text(
                text = trailing,
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelMedium,
            )
        }
    }
}

/** Empty state that teaches the screen rather than saying "nothing here". */
@Composable
fun EmptyState(
    title: String,
    hint: String,
    modifier: Modifier = Modifier,
    // Which mark to show. Drawn, not a glyph: a Unicode ✓ inherits the text face's weight
    // and sits on the baseline, so it never centres properly inside its circle.
    icon: EmptyIcon = EmptyIcon.Check,
    tint: Color = FjColors.safe,
    // Optional recovery. A state that only reports a problem leaves the reader stuck; when
    // there is something to do about it, say so and make it one tap.
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    Column(
        modifier = modifier.fillMaxWidth().padding(vertical = FjSpace.xxl, horizontal = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(
            Modifier
                .size(56.dp)
                .clip(RoundedCornerShape(FjShape.pill))
                // A tinted disc rather than a flat grey one: the state's colour should be
                // present before the reader gets to the words.
                .background(tint.copy(alpha = 0.12f)),
            contentAlignment = Alignment.Center,
        ) {
            when (icon) {
                EmptyIcon.Check -> FjGlyphs.Check(size = 26.dp, color = tint)
                EmptyIcon.Question -> FjGlyphs.Question(size = 26.dp, color = tint)
                EmptyIcon.Warning -> FjGlyphs.Warning(size = 26.dp, color = tint)
            }
        }
        Spacer(Modifier.height(FjSpace.md))
        Text(title, color = FjColors.textSecondary, style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(FjSpace.xxs))
        Text(
            hint,
            color = FjColors.textTertiary,
            style = MaterialTheme.typography.bodyMedium,
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
        if (actionLabel != null && onAction != null) {
            Spacer(Modifier.height(FjSpace.md))
            Box(
                Modifier
                    .clip(RoundedCornerShape(FjShape.pill))
                    // Solid fill rather than a 16% tint. The previous version sat at roughly
                    // 1.4:1 against the surface — present, but easy to miss on a screen whose
                    // whole message is "act now". A filled pill at the state's own colour with
                    // dark ink on top reads as the primary action it is.
                    .background(tint)
                    .clickable(onClick = onAction)
                    .padding(horizontal = FjSpace.xl, vertical = FjSpace.sm),
            ) {
                Text(
                    actionLabel,
                    color = FjColors.bg,
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        }
    }
}

/** Which drawn mark an empty state carries. */
enum class EmptyIcon { Check, Question, Warning }

/**
 * Back affordance shared by every pushed screen.
 *
 * A chevron in a soft circle rather than a system back arrow: the app has no action bar, so
 * this is the only way out of a detail page and it has to be an obvious, thumb-sized target.
 */
@Composable
fun BackButton(onClick: () -> Unit, modifier: Modifier = Modifier) {
    Box(
        modifier = modifier
            .size(48.dp)
            .clip(RoundedCornerShape(99.dp))
            .background(FjColors.surface)
            .clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(Icons.AutoMirrored.Outlined.ArrowBack, "返回", Modifier.size(21.dp), tint = FjColors.accent)
    }
}
