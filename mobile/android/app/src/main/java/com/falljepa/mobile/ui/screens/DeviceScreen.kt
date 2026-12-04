package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.falljepa.mobile.data.*
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.theme.FjColors

/**
 * Device status — "is the camera actually watching?"
 *
 * This screen exists because a silent camera is the worst failure mode in a fall detector:
 * everything looks fine in the app while nobody is being monitored. So the answer to that
 * question is the page's hero, and the numbers underneath are evidence for it, not the point.
 */
@Composable
fun DeviceScreen(
    state: UiState,
    onBack: () -> Unit,
    onRetry: () -> Unit,
    onOpenEvent: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val dev = state.device
    val online = dev?.isOnline == true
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
            Text(
                text = "设备状态",
                color = FjColors.text,
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
            )
        }

        Column(Modifier.padding(horizontal = 20.dp)) {
            // ---- hero: is it watching? --------------------------------------
            Column(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(18.dp))
                    .background(if (online) FjColors.safeBg else FjColors.criticalBg)
                    .padding(20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Box(
                    Modifier
                        .size(14.dp)
                        .background(
                            if (online) FjColors.safe else FjColors.critical,
                            RoundedCornerShape(99.dp),
                        )
                )
                Spacer(Modifier.height(12.dp))
                Text(
                    text = if (online) "正在监控" else "未在监控",
                    color = if (online) FjColors.safe else FjColors.critical,
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = if (online) {
                        "画面正常上传，检测持续运行"
                    } else {
                        "摄像头离线，当前无法检测跌倒"
                    },
                    color = FjColors.textSecondary,
                    style = MaterialTheme.typography.labelSmall,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                )
            }

            // ---- live risk ---------------------------------------------------
            Spacer(Modifier.height(16.dp))
            val live = state.live
            val riskLevel = live?.riskLevel ?: RiskLevel.UNKNOWN
            Row(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(FjColors.surface)
                    .padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        text = "当前跌倒风险",
                        color = FjColors.textTertiary,
                        style = MaterialTheme.typography.labelSmall,
                    )
                    Spacer(Modifier.height(6.dp))
                    Text(
                        text = "${((live?.risk ?: 0.0) * 100).toInt()}%",
                        color = riskLevel.color(),
                        fontSize = 32.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
                StatusChip(riskLevel)
            }

            // ---- telemetry ---------------------------------------------------
            Spacer(Modifier.height(22.dp))
            SectionLabel("运行指标")
            Spacer(Modifier.height(8.dp))
            Column(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(FjColors.surface)
                    .padding(vertical = 4.dp),
            ) {
                MetricRow("视频帧率", dev?.fps?.let { "$it fps" } ?: "—")
                MetricDivider()
                MetricRow("CPU 占用", dev?.cpu?.let { "$it%" } ?: "—")
                MetricRow("GPU 占用", dev?.gpu?.let { "$it%" } ?: "—")
                MetricDivider()
                MetricRow("内存占用", dev?.memory?.let { "$it%" } ?: "—")
                MetricDivider()
                MetricRow("模型版本", dev?.modelVersion ?: "—")
                MetricDivider()
                MetricRow("摄像头", cameraLabel(dev?.cameraStatus))
            }

            // ---- identity ----------------------------------------------------
            Spacer(Modifier.height(22.dp))
            SectionLabel("设备信息")
            Spacer(Modifier.height(8.dp))
            Column(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(FjColors.surface)
                    .padding(vertical = 4.dp),
            ) {
                MetricRow("设备名称", dev?.name ?: "—")
                MetricDivider()
                MetricRow("设备 ID", dev?.deviceId?.take(18)?.plus("…") ?: "—")
                MetricDivider()
                MetricRow("所属老人", state.resident?.name ?: "—")
            }

            // ---- recent event recordings -----------------------------------
            Spacer(Modifier.height(22.dp))
            SectionLabel("最近事件录像")
            Spacer(Modifier.height(8.dp))
            val deviceEvents = state.deviceEvents
            Column(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(FjColors.surface)
                    .padding(vertical = 4.dp),
            ) {
                when {
                    state.deviceEventsLoading -> MetricRow("最近事件录像", "加载中…")
                    state.deviceEventsError != null -> MetricRow("加载失败", state.deviceEventsError)
                    deviceEvents.isEmpty() -> MetricRow("最近事件录像", "暂无记录")
                    else -> deviceEvents.forEachIndexed { index, item ->
                        if (index > 0) MetricDivider()
                        EventRow(
                            channel = eventChannelName(dev, item.cameraId),
                            timeLabel = eventTime(item.createdAt),
                            risk = item.riskLevel,
                            onClick = { onOpenEvent(item.eventId) },
                        )
                    }
                }
            }

            // ---- retry -------------------------------------------------------
            Spacer(Modifier.height(20.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(FjColors.surfaceRaised)
                    .clickable(onClick = onRetry),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "刷新状态",
                    color = FjColors.text,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                )
            }
            Spacer(Modifier.height(28.dp))
        }
    }
}

private fun cameraLabel(s: String?): String = when (s) {
    "ONLINE", "OK" -> "正常"
    "OFFLINE" -> "离线"
    "ERROR", "FAULT" -> "故障"
    null -> "—"
    else -> s
}

@Composable
private fun MetricRow(label: String, value: String) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 15.dp, vertical = 13.dp),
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
private fun MetricDivider() {
    Box(
        Modifier
            .fillMaxWidth()
            .padding(start = 15.dp)
            .height(1.dp)
            .background(FjColors.hairlineSoft),
    )
}
@Composable
private fun EventRow(
    channel: String,
    timeLabel: String,
    risk: RiskLevel,
    onClick: () -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 15.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(8.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(risk.color()),
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = risk.label(),
                color = FjColors.text,
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.SemiBold,
            )
            Spacer(Modifier.height(2.dp))
            Text(
                text = "$channel · $timeLabel · 点击回放",
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelSmall,
            )
        }
    }
}

private fun eventChannelName(dev: Device?, cameraId: String?): String {
    if (cameraId.isNullOrBlank()) return "默认通道"
    val cam = dev?.cameras?.firstOrNull { it.cameraId == cameraId }
    return cam?.name ?: cameraId
}

private fun eventTime(ts: Long): String =
    if (ts > 0) {
        java.text.SimpleDateFormat("M-d HH:mm", java.util.Locale.CHINA).format(java.util.Date(ts))
    } else {
        "—"
    }
