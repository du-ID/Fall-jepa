package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.data.*
import com.falljepa.mobile.live.LiveVideoPanel
import com.falljepa.mobile.live.VideoSource
import com.falljepa.mobile.live.bundledDemoVideo
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape

/**
 * Alarm detail and disposition. The screen is built around one question — did this person
 * actually fall — so the two answers own the lower half of the screen at full tap size.
 * Everything else (timeline, notes, live video) is context above them.
 */
@Composable
fun AlarmDetailScreen(
    alarm: Alarm,
    resident: Resident?,
    action: AlarmAction?,
    actionError: String?,
    liveSource: VideoSource? = null,
    liveError: String? = null,
    onRetryLive: () -> Unit,
    onBack: () -> Unit,
    onAssign: () -> Unit,
    onAcknowledge: () -> Unit,
    onStartProgress: () -> Unit,
    onOpenPlayback: () -> Unit,
    onResolve: (ResolveResult, String) -> Unit,
    modifier: Modifier = Modifier,
) {
    var picked by rememberSaveable(alarm.alarmId) { mutableStateOf<ResolveResult?>(null) }
    var notes by rememberSaveable(alarm.alarmId) { mutableStateOf("") }
    var notesOpen by rememberSaveable(alarm.alarmId) { mutableStateOf(false) }
    var showLive by rememberSaveable(alarm.alarmId) { mutableStateOf(false) }
    val needsDecision = alarm.state.isOpen
    val busy = action != null
    val demo = bundledDemoVideo.takeIf { !showLive }

    Column(modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            BackButton(onClick = onBack)
            Spacer(Modifier.width(12.dp))
            Text("告警详情", modifier = Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, color = FjColors.text)
            CareStatus(alarm.state.cn(), if (needsDecision) alarm.riskLevel.color() else FjColors.safe,
                if (needsDecision) alarm.riskLevel.tint() else FjColors.safeBg)
        }
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .background(if (needsDecision) alarm.riskLevel.tint() else FjColors.surface, RoundedCornerShape(FjShape.lg))
                .padding(horizontal = 16.dp, vertical = 14.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(44.dp).background(FjColors.surface, RoundedCornerShape(FjShape.sm)), contentAlignment = Alignment.Center) {
                    Icon(FjIcons.FallAlert, null, Modifier.size(27.dp), tint = alarm.riskLevel.color())
                }
                Spacer(Modifier.width(12.dp))
                Column {
                    Text(
                        text = "疑似跌倒告警",
                        color = alarm.riskLevel.color(),
                        style = MaterialTheme.typography.labelLarge,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = listOfNotNull(resident?.room, resident?.name).joinToString(" · ").ifBlank { "被监护人" },
                        color = FjColors.text,
                        style = MaterialTheme.typography.titleLarge,
                    )
                }
            }
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Fact("AI 初判", "${(alarm.risk * 100).toInt()}%", Modifier.weight(1f))
                Fact("等级", alarm.riskLevel.label(), Modifier.weight(1f))
                Fact("已持续", alarm.elapsedLabel(), Modifier.weight(1f))
            }
        }

        // ---- body ---------------------------------------------------------------
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 18.dp),
        ) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                SectionLabel(if (demo != null) "演示录像" else "现场画面", modifier = Modifier.weight(1f))
                if (bundledDemoVideo != null && (liveSource != null || showLive)) {
                    androidx.compose.material3.TextButton(onClick = { showLive = !showLive }) {
                        Text(if (showLive) "看演示录像" else "查看现场")
                    }
                }
            }

            // Judging "real fall or false alarm" without seeing the room is guesswork, so
            // the feed sits above the decision, not behind a link.
            LiveVideoPanel(
                source = demo ?: liveSource,
                deviceName = null,
                riskLevel = alarm.riskLevel,
                riskPercent = alarm.risk,
                aspectRatio = 16f / 9f,
                cornerRadius = 20,
                recording = demo != null,
                modifier = Modifier.padding(bottom = 14.dp),
            )
            if (demo == null && liveError != null) {
                Text(liveError, color = FjColors.textSecondary)
                androidx.compose.material3.TextButton(onClick = onRetryLive) { Text("重试现场画面") }
            }
            if (alarm.eventId.isNotBlank()) {
                androidx.compose.material3.TextButton(onClick = onOpenPlayback) { Text("查看事件回放") }
            }

            SectionLabel("处置")
            if (needsDecision) alarm.handlerName?.let { Text("处理人：$it", color = FjColors.textSecondary) }

            if (!needsDecision) {
                // already resolved — show the outcome, no actions
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(FjColors.surface)
                        .padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        Modifier
                            .size(9.dp)
                            .clip(RoundedCornerShape(99.dp))
                            .background(FjColors.safe)
                    )
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text(
                            text = alarm.result?.let { "已处置 · ${resultCn(it)}" } ?: "已处置",
                            color = FjColors.text,
                            style = MaterialTheme.typography.titleMedium,
                        )
                        alarm.handlerName?.let {
                            Text(
                                text = "处理人 $it",
                                color = FjColors.textTertiary,
                                style = MaterialTheme.typography.labelSmall,
                            )
                        }
                        alarm.notes?.takeIf { it.isNotBlank() }?.let {
                            Text(it, color = FjColors.textSecondary, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            } else {
                Spacer(Modifier.height(10.dp))
                // Two answers, equal weight, full tap size. Unselected stays neutral so
                // neither option reads as the "default" answer — the caregiver decides.
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    DecisionButton(
                        label = "误报",
                        sub = "没发生跌倒",
                        tint = FjColors.safe,
                        selected = picked == ResolveResult.FALSE_ALARM,
                        modifier = Modifier.weight(1f),
                        onClick = { picked = ResolveResult.FALSE_ALARM },
                    )
                    DecisionButton(
                        label = "真实跌倒",
                        sub = "需要立即处理",
                        tint = FjColors.danger,
                        selected = picked == ResolveResult.CONFIRMED_FALL,
                        modifier = Modifier.weight(1f),
                        onClick = { picked = ResolveResult.CONFIRMED_FALL },
                    )
                }
                Spacer(Modifier.height(14.dp))
                // One sentence of consequence, then nothing else. VC Involve's decision
                // screen carries only two answers and this line — every extra control here
                // is a thing a caregiver has to read while someone is on the floor.
                Text(
                    text = "处置结果会同步给其他家属和护理人员。",
                    color = FjColors.textTertiary,
                    style = MaterialTheme.typography.labelSmall,
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth(),
                )

                Spacer(Modifier.height(18.dp))
                // Rare outcomes are demoted to a quiet row — they exist, but they must not
                // compete with the two answers above.
                Text(
                    text = "其他情况",
                    color = FjColors.textTertiary,
                    style = MaterialTheme.typography.labelSmall,
                )
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(
                        ResolveResult.NEAR_FALL,
                        ResolveResult.NO_PERSON,
                        ResolveResult.DEVICE_ERROR,
                    ).forEach { r ->
                        MinorChip(
                            label = r.label,
                            selected = picked == r,
                            modifier = Modifier.weight(1f),
                            onClick = { picked = r },
                        )
                    }
                }

                // Notes are collapsed by default. The decision screen stays two answers and
                // one sentence; a caregiver who has something to record can open this, and
                // everyone else is not made to scroll past an empty box every time.
                Spacer(Modifier.height(16.dp))
                if (!notesOpen && notes.isBlank()) {
                    Text(
                        text = "＋ 添加备注",
                        color = FjColors.accent,
                        style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { notesOpen = true }
                            .padding(horizontal = 4.dp, vertical = 6.dp),
                    )
                } else {
                    androidx.compose.material3.OutlinedTextField(
                        value = notes,
                        onValueChange = { if (it.length <= 200) notes = it },
                        modifier = Modifier.fillMaxWidth(),
                        placeholder = {
                            Text("例如：老人自己站起来了，无外伤", color = FjColors.textTertiary)
                        },
                        supportingText = {
                            Text(
                                text = "${notes.length}/200",
                                color = FjColors.textTertiary,
                                style = MaterialTheme.typography.labelSmall,
                            )
                        },
                        textStyle = MaterialTheme.typography.bodyMedium,
                        minLines = 2,
                        maxLines = 4,
                        shape = RoundedCornerShape(12.dp),
                    )
                }
            }
        }

        // ---- sticky action bar ---------------------------------------------------
        if (needsDecision) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .background(FjColors.surface)
                    .padding(horizontal = 20.dp, vertical = 12.dp),
            ) {
                actionError?.let {
                    Text(
                        text = it,
                        color = FjColors.critical,
                        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                    )
                    Spacer(Modifier.height(8.dp))
                }
                when (alarm.state) {
                    AlarmState.NEW -> {
                        SecondaryButton(
                            text = if (action == AlarmAction.ASSIGN) "正在认领…" else "我马上过去",
                            enabled = !busy,
                            onClick = onAssign,
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                    AlarmState.ASSIGNED -> {
                        SecondaryButton(
                            text = if (action == AlarmAction.ACKNOWLEDGE) "正在确认…" else "确认收到告警",
                            enabled = !busy,
                            onClick = onAcknowledge,
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                    AlarmState.ACKNOWLEDGED -> {
                        SecondaryButton(
                            text = if (action == AlarmAction.IN_PROGRESS) "正在开始…" else "开始处理",
                            enabled = !busy,
                            onClick = onStartProgress,
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                    else -> Unit
                }
                val canResolve = alarm.state == AlarmState.IN_PROGRESS
                PrimaryButton(
                    text = if (action == AlarmAction.RESOLVE) "正在提交…"
                        else if (!canResolve) "请先确认并开始处理"
                        else picked?.let { "提交：${it.label}" } ?: "请先选择处置结果",
                    enabled = canResolve && picked != null && !busy,
                    // The submit button takes the meaning of the choice: confirming a real
                    // fall must not look like a neutral "OK". Teal is for routine actions.
                    tint = when (picked) {
                        ResolveResult.CONFIRMED_FALL -> FjColors.danger
                        ResolveResult.FALSE_ALARM,
                        ResolveResult.NEAR_FALL,
                        ResolveResult.NO_PERSON -> FjColors.safe
                        else -> FjColors.accent
                    },
                    onClick = { picked?.let { onResolve(it, notes) } },
                )
            }
        }
    }
}

@Composable
private fun Fact(label: String, value: String, modifier: Modifier = Modifier) {
    Column(modifier.background(FjColors.surface, RoundedCornerShape(FjShape.sm)).padding(9.dp)) {
        Text(
            text = label,
            color = FjColors.textTertiary,
            style = MaterialTheme.typography.labelSmall,
        )
        Text(
            text = value,
            color = FjColors.text,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
        )
    }
}

/** Large binary answer. Outline only — a filled button here would out-shout the header. */
@Composable
private fun DecisionButton(
    label: String,
    sub: String,
    tint: Color,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .heightIn(min = 84.dp)
            .clip(RoundedCornerShape(18.dp))
            .background(if (selected) tint.copy(alpha = 0.12f) else FjColors.surface)
            .border(
                width = if (selected) 2.dp else 1.dp,
                color = if (selected) tint else FjColors.hairline,
                shape = RoundedCornerShape(18.dp),
            )
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp, vertical = 12.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text(
            text = label,
            // Unselected label is neutral too: colour appears only once chosen, so the
            // colour itself becomes the confirmation rather than a pre-existing bias.
            color = if (selected) tint else FjColors.textSecondary,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(4.dp))
        Text(
            text = if (selected) "已选择" else sub,
            color = if (selected) tint else FjColors.textTertiary,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
        )
    }
}

@Composable
private fun MinorChip(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(10.dp))
            .background(if (selected) FjColors.surfaceRaised else Color.Transparent)
            .border(
                1.dp,
                if (selected) FjColors.accent else FjColors.hairline,
                RoundedCornerShape(10.dp),
            )
            .clickable(onClick = onClick)
            .padding(vertical = 10.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            color = if (selected) FjColors.accent else FjColors.textSecondary,
            style = MaterialTheme.typography.labelLarge,
        )
    }
}

@Composable
private fun PrimaryButton(
    text: String,
    enabled: Boolean,
    onClick: () -> Unit,
    tint: Color = FjColors.accent,
) {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 52.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(if (enabled) tint else FjColors.surfaceRaised)
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            color = if (enabled) FjColors.accentInk else FjColors.textTertiary,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
        )
    }
}

/**
 * Secondary action — outlined, never filled. Only one filled button may exist in the
 * action bar: two equally loud CTAs leave the reader choosing which is "the" action.
 */
@Composable
private fun SecondaryButton(
    text: String,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(14.dp))
            .border(1.dp, FjColors.hairline, RoundedCornerShape(14.dp))
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            color = if (enabled) FjColors.textSecondary else FjColors.textTertiary,
            style = MaterialTheme.typography.titleMedium,
        )
    }
}
