package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.falljepa.mobile.data.*
import com.falljepa.mobile.live.LiveVideoPanel
import com.falljepa.mobile.live.VideoSource
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.theme.FjColors

/**
 * Playback of one recorded event.
 *
 * The video is the evidence, so it goes first and full width. Everything else on the page
 * answers the questions a family member asks after seeing it: when, how risky, which model,
 * and what was decided at the time. Recording window follows the contract's T-5s…T+10s.
 */
@Composable
fun PlaybackScreen(
    event: FallEvent,
    resident: Resident?,
    loading: Boolean = false,
    error: String? = null,
    onRetry: () -> Unit = {},
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val scroll = rememberScrollState()

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(scroll),
    ) {
        // ---- header ---------------------------------------------------------
        Row(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            BackButton(onBack)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    text = "事件回放",
                    color = FjColors.text,
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = fmtDateTime(event.createdAt),
                    color = FjColors.textTertiary,
                    style = MaterialTheme.typography.labelSmall,
                )
            }
            StatusChip(event.riskLevel)
        }

        // ---- the recording --------------------------------------------------
        Box(Modifier.padding(horizontal = 20.dp)) {
            if (loading || error != null || event.videoUrl.isNullOrBlank()) {
                // No recording is a legitimate outcome — Edge may have been offline. Say so
                // plainly instead of showing a player that will never start.
                Box(
                    Modifier
                        .fillMaxWidth()
                        .aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(14.dp))
                        .background(FjColors.surface),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            text = when {
                                loading -> "正在获取录像…"
                                error != null -> "暂时无法获取录像"
                                else -> "该事件没有录像"
                            },
                            color = FjColors.textSecondary,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Spacer(Modifier.height(4.dp))
                        if (error != null) {
                            Text(error, color = FjColors.textTertiary, style = MaterialTheme.typography.labelSmall)
                            androidx.compose.material3.TextButton(onClick = onRetry) { Text("重试") }
                        }
                    }
                }
            } else {
                LiveVideoPanel(
                    source = VideoSource.Progressive(
                        label = resident?.name ?: "录像",
                        url = event.videoUrl,
                    ),
                    deviceName = resident?.name,
                    riskLevel = event.riskLevel,
                    riskPercent = event.risk,
                    aspectRatio = 16f / 9f,
                    cornerRadius = 14,
                    showChrome = true,
                    recording = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }

        Column(Modifier.padding(horizontal = 20.dp)) {
            // ---- what happened ----------------------------------------------
            Spacer(Modifier.height(20.dp))
            Row(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(event.riskLevel.tint())
                    .padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        text = "跌倒风险",
                        color = FjColors.textTertiary,
                        style = MaterialTheme.typography.labelSmall,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = "${(event.risk * 100).toInt()}%",
                        color = event.riskLevel.color(),
                        fontSize = 30.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        text = event.riskLevel.label(),
                        color = event.riskLevel.color(),
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    event.result?.let {
                        Spacer(Modifier.height(3.dp))
                        Text(
                            text = resultLabel(it),
                            color = FjColors.textSecondary,
                            style = MaterialTheme.typography.labelSmall,
                        )
                    }
                }
            }

            // ---- facts -------------------------------------------------------
            Spacer(Modifier.height(22.dp))
            SectionLabel("事件详情")
            Spacer(Modifier.height(8.dp))
            Column(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(FjColors.surface)
                    .padding(vertical = 4.dp),
            ) {
                FactRow("时间", fmtDateTime(event.createdAt))
                FactDivider()
                FactRow("老人", resident?.name ?: "—")
                FactDivider()
                FactRow("房间", resident?.room ?: "—")
                FactDivider()
                FactRow("模型版本", event.modelVersion ?: "—")
                FactDivider()
                FactRow(
                    "录像",
                    when {
                        !event.videoUrl.isNullOrBlank() && event.duration != null ->
                            "已保存 · ${event.duration} 秒"
                        !event.videoUrl.isNullOrBlank() -> "已保存"
                        // No URL means nothing was written. Reporting a duration here would
                        // contradict the empty player directly above it.
                        else -> "未保存"
                    },
                )
                FactDivider()
                FactRow("事件 ID", event.eventId.take(16) + "…")
            }

            Spacer(Modifier.height(14.dp))
            Text(
                text = "录像覆盖事件前 5 秒到事件后 10 秒。",
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelSmall,
            )
            Spacer(Modifier.height(28.dp))
        }
    }
}

/** ResolveResult and event.result share the same enum vocabulary. */
private fun resultLabel(r: String): String = when (r) {
    "CONFIRMED_FALL" -> "确认跌倒"
    "FALSE_ALARM" -> "误报"
    "NEAR_FALL" -> "险跌未倒"
    "NO_PERSON" -> "无人在场"
    "DEVICE_ERROR" -> "设备故障"
    else -> r
}

@Composable
private fun FactRow(label: String, value: String) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 15.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = label,
            color = FjColors.textTertiary,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
        )
        Text(
            text = value,
            color = FjColors.text,
            style = MaterialTheme.typography.labelLarge,
        )
    }
}

@Composable
private fun FactDivider() {
    Box(
        Modifier
            .fillMaxWidth()
            .padding(start = 15.dp)
            .height(1.dp)
            .background(FjColors.hairlineSoft),
    )
}

/** "11月13日 16:00" — the year is noise for recent events. */
internal fun fmtDateTime(ts: Long): String {
    val cal = java.util.Calendar.getInstance().apply { timeInMillis = ts }
    val now = java.util.Calendar.getInstance()
    val sameYear = cal.get(java.util.Calendar.YEAR) == now.get(java.util.Calendar.YEAR)
    val md = "%d月%d日".format(
        cal.get(java.util.Calendar.MONTH) + 1,
        cal.get(java.util.Calendar.DAY_OF_MONTH),
    )
    val hm = "%02d:%02d".format(
        cal.get(java.util.Calendar.HOUR_OF_DAY),
        cal.get(java.util.Calendar.MINUTE),
    )
    return if (sameYear) "$md $hm" else "${cal.get(java.util.Calendar.YEAR)}年$md $hm"
}
