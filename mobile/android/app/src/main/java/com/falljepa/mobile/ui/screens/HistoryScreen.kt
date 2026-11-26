package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.data.FallEvent
import com.falljepa.mobile.data.RiskLevel
import com.falljepa.mobile.data.UiState
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.theme.FjColors
import java.text.SimpleDateFormat
import java.util.*

/**
 * Fall history. Grouped by day so the list answers "what happened this week" without the
 * reader parsing timestamps, and each row leads with the outcome — the thing a family
 * member or a supervisor actually came to check.
 */
@Composable
fun HistoryScreen(
    state: UiState,
    onOpenEvent: (String) -> Unit = {},
    onRetry: () -> Unit = {},
    modifier: Modifier = Modifier,
) {
    var residentFilter by rememberSaveable { mutableStateOf<String?>(null) }
    var recordingsOnly by rememberSaveable { mutableStateOf(false) }
    var showFilters by remember { mutableStateOf(false) }
    val filterResident = state.residents.firstOrNull { it.residentId == residentFilter }
    val hasFilters = filterResident != null || recordingsOnly
    val events = state.events.filter {
        (filterResident == null || it.residentId == filterResident.residentId) &&
            (!recordingsOnly || !it.videoUrl.isNullOrBlank())
    }.sortedByDescending { it.createdAt }
    val grouped = events.groupBy { dayKey(it.createdAt) }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 20.dp, top = 12.dp, end = 20.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Column(Modifier.padding(top = 8.dp, bottom = 6.dp)) {
                CareTitle("事件记录")
                Spacer(Modifier.height(4.dp))
                Text(
                    text = "${events.size} 条历史事件",
                    color = FjColors.textSecondary,
                    style = MaterialTheme.typography.bodyMedium,
                )
                if (state.eventsLoaded || state.events.isNotEmpty()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box {
                            TextButton(onClick = { showFilters = true }) { Text("筛选") }
                            DropdownMenu(expanded = showFilters, onDismissRequest = { showFilters = false }) {
                                DropdownMenuItem(
                                    text = { Text("全部监护对象") },
                                    onClick = { residentFilter = null; showFilters = false },
                                )
                                state.residents.forEach { resident ->
                                    DropdownMenuItem(
                                        text = { Text(resident.name) },
                                        onClick = { residentFilter = resident.residentId; showFilters = false },
                                    )
                                }
                                DropdownMenuItem(
                                    text = { Text(if (recordingsOnly) "显示全部录像状态" else "只看有录像的事件") },
                                    onClick = { recordingsOnly = !recordingsOnly; showFilters = false },
                                )
                            }
                        }
                        if (hasFilters) {
                            TextButton(onClick = { residentFilter = null; recordingsOnly = false }) { Text("清除筛选") }
                        }
                    }
                    if (hasFilters) {
                        Text(listOfNotNull(filterResident?.name, "有录像".takeIf { recordingsOnly }).joinToString(" · "))
                    }
                }
            }
        }

        if (events.isEmpty()) {
            item {
                val error = state.eventsError
                when {
                    error != null || state.offline -> EmptyState(
                        "暂时无法获取事件记录", error ?: "连接中断，请重试。",
                        actionLabel = "重试", onAction = onRetry,
                    )
                    !state.eventsLoaded -> CircularProgressIndicator(Modifier.size(28.dp))
                    hasFilters -> EmptyState("没有符合条件的事件", "清除筛选后可以查看全部记录。",
                        actionLabel = "清除筛选", onAction = { residentFilter = null; recordingsOnly = false })
                    else -> EmptyState("暂无事件记录", "设备上报的跌倒风险事件会显示在这里。")
                }
            }
        }

        grouped.forEach { (day, list) ->
            item { SectionLabel(day, "${list.size} 条") }
            items(list, key = { it.eventId }) { e ->
                EventRow(e, state.residents.firstOrNull { it.residentId == e.residentId }?.name,
                    onClick = { onOpenEvent(e.eventId) })
            }
        }
    }
}

@Composable
private fun EventRow(e: FallEvent, residentName: String?, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(FjColors.surface)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        // outcome dot: shape AND colour, so it survives a colour-blind read
        Box(
            Modifier
                .size(10.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(e.riskLevel.color())
        )
        Spacer(Modifier.width(13.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = e.result?.let { resultCn(it) } ?: e.riskLevel.label(),
                color = FjColors.text,
                style = MaterialTheme.typography.bodyLarge,
            )
            Spacer(Modifier.height(1.dp))
            Text(
                text = buildString {
                    append(timeOf(e.createdAt))
                    residentName?.let { append(" · ").append(it) }
                    append(" · AI 初判 ").append((e.risk * 100).toInt()).append("%")
                    e.videoUrl?.let { append(" · 有录像") }
                },
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelSmall,
            )
        }
        // The chip is the *model's* verdict, the row title is the *human's*. Showing both at
        // once reads as a contradiction ("误报" beside "危险"), so the model's level is only
        // surfaced while an event still has no human result attached.
        if (e.result == null && e.riskLevel == RiskLevel.CRITICAL) {
            StatusChip(RiskLevel.CRITICAL)
        }
    }
}

private val timeFmt = SimpleDateFormat("HH:mm", Locale.CHINA)
private val dayFmt = SimpleDateFormat("M月d日 EEEE", Locale.CHINA)

private fun timeOf(ts: Long) = timeFmt.format(Date(ts))

private fun dayKey(ts: Long): String {
    val cal = Calendar.getInstance().apply { timeInMillis = ts }
    val today = Calendar.getInstance()
    val yesterday = Calendar.getInstance().apply { add(Calendar.DAY_OF_YEAR, -1) }
    fun sameDay(a: Calendar, b: Calendar) =
        a.get(Calendar.YEAR) == b.get(Calendar.YEAR) &&
            a.get(Calendar.DAY_OF_YEAR) == b.get(Calendar.DAY_OF_YEAR)
    return when {
        sameDay(cal, today) -> "今天"
        sameDay(cal, yesterday) -> "昨天"
        else -> dayFmt.format(Date(ts))
    }
}
