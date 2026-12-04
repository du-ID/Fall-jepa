package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.TextButton
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.BuildConfig
import com.falljepa.mobile.data.*
import com.falljepa.mobile.live.LiveVideoPanel
import com.falljepa.mobile.live.VideoSource
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.icons.FjGlyphs
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape
import com.falljepa.mobile.ui.theme.FjSpace

/**
 * Active alerts — the app's home. Structure follows the flow a caregiver actually runs:
 * see what is unresolved, pick one, act. Handled alarms are demoted to a quiet list below
 * rather than removed, so a shift change can still see what just happened.
 *
 * The live feed sits directly above the alert list: in a monitoring app the picture is
 * context for the alerts, not a separate destination.
 */
@Composable
fun AlertsScreen(
    state: UiState,
    liveSource: VideoSource?,
    demoSource: VideoSource?,
    onTogglePreview: (() -> Unit)?,
    onOpenAlarm: (String) -> Unit,
    onTapFullscreen: () -> Unit = {},
    onSelectDevice: (String) -> Unit = {},
    onRetry: () -> Unit = {},
    onRetryLive: () -> Unit,
    selectedCameraId: String? = null,
    onSelectCamera: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val open = state.openAlarms
    val recent = state.recentAlarms
    val disconnected = state.offline || !state.socketConnected || state.alarmsError != null
    val gutter = Modifier.padding(horizontal = FjSpace.gutter)

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(top = 8.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(9.dp),
    ) {
        item {
            HeaderBlock(disconnected, gutter)
        }
        if (state.device != null) {
            item {
                CameraPreviewCard(
                    state = state,
                    liveSource = liveSource,
                    demoSource = demoSource,
                    onTogglePreview = onTogglePreview,
                    onSelectDevice = onSelectDevice,
                    onTapFullscreen = onTapFullscreen,
                    onRetryLive = onRetryLive,
                    selectedCameraId = selectedCameraId,
                    onSelectCamera = onSelectCamera,
                    modifier = gutter,
                )
            }
        }

        if (open.isEmpty()) {
            item {
                if (!state.alarmsLoaded && !disconnected) {
                    androidx.compose.material3.CircularProgressIndicator(gutter.size(25.dp))
                } else ConnectionSummary(disconnected, onRetry, gutter)
            }
        } else {
            if (disconnected) item { ConnectionSummary(true, onRetry, gutter) }
            item { SectionLabel("待处理", "${open.size} 条", gutter) }
            items(open, key = { it.alarmId }) { alarm ->
                AlertCard(
                    alarm = alarm,
                    room = alarm.room
                        ?: state.residents.firstOrNull { it.residentId == alarm.residentId }?.room
                        ?: state.devices.firstOrNull { it.deviceId == alarm.deviceId }?.room,
                    onClick = { onOpenAlarm(alarm.alarmId) },
                    modifier = gutter,
                )
            }
        }

        if (recent.isNotEmpty()) {
            item { SectionLabel("已处理", "${recent.size} 条", gutter) }
            items(recent, key = { it.alarmId }) { alarm ->
                ResolvedRow(alarm = alarm, onClick = { onOpenAlarm(alarm.alarmId) }, modifier = gutter)
            }
        }
    }
}

@Composable
private fun HeaderBlock(disconnected: Boolean, gutter: Modifier) {
    Column {
        Row(gutter.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            CareBrand(Modifier.weight(1f))
            if (BuildConfig.OFFLINE_DEMO) CareStatus("本机演示", FjColors.watch, FjColors.watchBg)
            else if (disconnected) CareStatus("连接中断", FjColors.warning, FjColors.warningBg)
            else CareStatus("已连接", FjColors.safe, FjColors.safeBg)
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 74.dp)
                .drawBehind {
                    val width = size.width
                    val height = size.height
                    val bands = listOf(
                        Brush.horizontalGradient(listOf(Color(0xFF8D2C67), Color(0xFF5B337D))),
                        Brush.horizontalGradient(listOf(Color(0xFFF18A43), Color(0xFFC93472), Color(0xFF8C2D74))),
                        Brush.horizontalGradient(listOf(Color(0xFF6A4140), Color(0xFF542746))),
                    )
                    bands.forEachIndexed { index, brush ->
                        val crest = height * (0.20f + index * 0.23f)
                        val ribbon = Path().apply {
                            moveTo(0f, crest)
                            cubicTo(width * 0.18f, crest - height * 0.35f, width * 0.31f, crest + height * 0.48f, width * 0.55f, crest + height * 0.12f)
                            cubicTo(width * 0.77f, crest - height * 0.25f, width * 0.86f, crest + height * 0.45f, width, crest)
                            lineTo(width, height)
                            lineTo(0f, height)
                            close()
                        }
                        drawPath(ribbon, brush)
                    }
                    drawRect(
                        Brush.horizontalGradient(
                            0f to FjColors.bg,
                            0.28f to FjColors.bg.copy(alpha = 0.83f),
                            0.68f to Color.Transparent,
                        ),
                    )
                },
            contentAlignment = Alignment.CenterStart,
        ) {
            CareTitle("监护", gutter.padding(vertical = 8.dp))
        }
    }
}

@Composable
private fun CameraPreviewCard(
    state: UiState,
    liveSource: VideoSource?,
    demoSource: VideoSource?,
    onTogglePreview: (() -> Unit)?,
    onSelectDevice: (String) -> Unit,
    onTapFullscreen: () -> Unit,
    onRetryLive: () -> Unit,
    selectedCameraId: String?,
    onSelectCamera: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val device = state.device ?: return
    val preview = demoSource ?: liveSource
    val liveError = state.liveError.takeIf { state.liveSourceDeviceId == device.deviceId }

    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(FjShape.lg))
            .background(Brush.horizontalGradient(listOf(FjColors.cameraCard, FjColors.cameraCardEnd)))
            .drawBehind { drawRect(FjColors.safe, size = Size(size.width, 2.dp.toPx())) },
    ) {
        DeviceStrip(state, onSelectDevice)
        Column(Modifier.padding(start = 12.dp, end = 12.dp, bottom = 12.dp)) {
            Row(
                Modifier.fillMaxWidth().padding(start = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                SectionLabel(if (demoSource != null) "演示监控" else "实时监控", modifier = Modifier.weight(1f))
                if (device.cameras.size > 1) {
                    CameraChannelMenu(device.cameras, selectedCameraId, onSelectCamera)
                }
                if (onTogglePreview != null) {
                    TextButton(onClick = onTogglePreview) {
                        Text(if (demoSource != null) "查看实时监控" else "查看演示监控")
                    }
                }
            }
            key(device.deviceId) {
                LiveVideoPanel(
                    source = preview,
                    deviceName = device.name,
                    riskLevel = state.live?.riskLevel ?: device.riskLevel,
                    riskPercent = state.live?.risk ?: device.risk,
                    recording = demoSource != null,
                    onTapFullscreen = onTapFullscreen.takeIf { preview != null },
                    sourcePending = liveSource == null && liveError == null && !state.offline,
                    sourceError = liveError,
                    onRetrySource = onRetryLive,
                )
            }
        }
    }
}

/** 多摄像头设备：在"实时/演示监控"标题旁选择通道，选中即切换预览流。 */
@Composable
private fun CameraChannelMenu(
    cameras: List<Camera>,
    selectedCameraId: String?,
    onSelectCamera: (String) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    val current = cameras.firstOrNull { it.cameraId == selectedCameraId } ?: cameras.first()
    Box {
        Row(
            modifier = Modifier
                .clickable(role = Role.Button) { open = true }
                .padding(horizontal = 6.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                current.name,
                color = FjColors.accent,
                style = MaterialTheme.typography.labelLarge,
                maxLines = 1,
            )
            Spacer(Modifier.width(4.dp))
            FjGlyphs.ChevronDown(size = 14.dp, color = FjColors.accent)
        }
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            modifier = Modifier.background(FjColors.surfaceRaised),
        ) {
            cameras.forEach { cam ->
                val on = cam.cameraId == current.cameraId
                DropdownMenuItem(
                    text = {
                        Text(
                            cam.name,
                            color = if (on) FjColors.accent else FjColors.textSecondary,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    },
                    onClick = {
                        open = false
                        if (!on) onSelectCamera(cam.cameraId)
                    },
                )
            }
        }
    }
}

@Composable
private fun ConnectionSummary(disconnected: Boolean, onRetry: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier.fillMaxWidth().background(
            if (disconnected) FjColors.warningBg else FjColors.safeBg, RoundedCornerShape(FjShape.md)
        ).padding(start = 14.dp, top = 4.dp, bottom = 4.dp, end = 6.dp).heightIn(min = 46.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            if (disconnected) "告警状态未知" else "当前没有待处理告警",
            modifier = Modifier.weight(1f),
            color = if (disconnected) FjColors.warning else FjColors.safe,
            style = MaterialTheme.typography.labelLarge,
        )
        if (disconnected) TextButton(onClick = onRetry) { Text("重新连接") }
    }
}

/**
 * One-line device truth: online, model, live risk. Kept terse — it is context, not content.
 *
 * When the account has more than one camera this row is also the switcher: tapping it opens
 * a menu. That replaced a separate chip row, which showed the same device names twice and
 * left the reader choosing between two controls that did the same thing.
 */
@Composable
private fun DeviceStrip(state: UiState, onSelectDevice: (String) -> Unit = {}) {
    val dev = state.device ?: return
    val multi = state.devices.size > 1
    var menuOpen by remember { mutableStateOf(false) }

    Box {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                // A one-camera account gets a plain readout, not a control that opens a menu
                // with a single entry.
                .then(
                    if (multi) Modifier.clickable(role = Role.Button) { menuOpen = true } else Modifier
                )
                .padding(horizontal = 14.dp, vertical = 13.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(44.dp).background(FjColors.cameraIconBg, RoundedCornerShape(FjShape.sm)), contentAlignment = Alignment.Center) {
                Icon(Icons.Outlined.Videocam, null, Modifier.size(22.dp), tint = FjColors.accent)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(state.resident?.name ?: dev.name, color = FjColors.text, style = MaterialTheme.typography.titleLarge)
                Text(
                    listOfNotNull(state.resident?.room, dev.name.takeIf { state.resident != null }).joinToString(" · ")
                        .ifBlank { "监护设备" },
                    color = FjColors.textSecondary, style = MaterialTheme.typography.labelSmall,
                )
            }
            // Single source of truth: the live /status value wins over the one-shot REST snapshot,
            // because the overlay on the video panel reads the same field. Two different numbers on
            // one screen is the kind of detail that makes an operator distrust the whole readout.
            val risk = state.live?.risk ?: dev.risk
            // Colour follows the same field as the number, or the strip and the badge can disagree.
            val riskLevel = state.live?.riskLevel?.takeIf { it != RiskLevel.UNKNOWN }
                ?: dev.riskLevel
            if (risk != null && state.socketConnected && !state.offline) {
                Spacer(Modifier.width(8.dp))
                Column(horizontalAlignment = Alignment.End) {
                    Text("AI 风险", color = FjColors.textSecondary, style = MaterialTheme.typography.labelSmall)
                    Text(
                        text = "${(risk * 100).toInt()}%",
                        color = riskLevel.color(),
                        style = MaterialTheme.typography.titleMedium,
                    )
                }
            }
            if (multi) {
                Spacer(Modifier.width(FjSpace.xs))
                FjGlyphs.ChevronDown(size = 16.dp, color = FjColors.accent)
            }
        }

        if (multi) {
            DropdownMenu(
                expanded = menuOpen,
                onDismissRequest = { menuOpen = false },
                modifier = Modifier.background(FjColors.surfaceRaised),
            ) {
                state.devices.forEach { d ->
                    val on = d.deviceId == dev.deviceId
                    DropdownMenuItem(
                        text = {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Box(
                                    Modifier
                                        .size(6.dp)
                                        .background(
                                            if (d.isOnline) FjColors.safe else FjColors.textTertiary,
                                            androidx.compose.foundation.shape.RoundedCornerShape(99.dp),
                                        )
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    d.name,
                                    color = if (on) FjColors.accent else FjColors.textSecondary,
                                    style = androidx.compose.material3.MaterialTheme.typography.bodyMedium,
                                )
                            }
                        },
                        onClick = {
                            menuOpen = false
                            if (!on) onSelectDevice(d.deviceId)
                        },
                    )
                }
            }
        }
    }
}

/** Handled alarm — flat row, no fill. Demoted on purpose: the eye should skip it. */
@Composable
private fun ResolvedRow(alarm: Alarm, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(FjShape.md))
            .background(FjColors.surface)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(10.dp)
                // Rounded rather than a hard 2dp square: at this size a square corner reads as
                // a rendering artefact, and the pill matches every other small mark in the app.
                .background(FjColors.textTertiary, RoundedCornerShape(FjShape.pill))
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = alarm.result?.let { resultCn(it) } ?: "已处置",
                color = FjColors.textSecondary,
                style = androidx.compose.material3.MaterialTheme.typography.bodyLarge,
            )
            Text(
                // "AI 初判 91%" rather than "风险 91%". On a card already labelled 误报, a bare
                // "风险 91%" reads as a contradiction — the reader wonders why a 91%-risk event
                // was dismissed. Naming it as the model's initial score resolves that: the
                // percentage is what the detector thought before a human looked.
                text = "AI 初判 ${(alarm.risk * 100).toInt()}% · ${alarm.elapsedLabel()}",
                color = FjColors.textTertiary,
                style = androidx.compose.material3.MaterialTheme.typography.labelSmall,
            )
        }
    }
}

fun resultCn(raw: String): String = when (raw) {
    "CONFIRMED_FALL" -> "确认跌倒"
    "NEAR_FALL" -> "险跌未倒"
    "FALSE_ALARM" -> "误报"
    "NO_PERSON" -> "无人在场"
    "DEVICE_ERROR" -> "设备故障"
    else -> "无法判断"
}
