package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.falljepa.mobile.data.*
import com.falljepa.mobile.ui.components.*
import com.falljepa.mobile.ui.theme.FjColors

/**
 * Account — the third tab.
 *
 * Structure follows what a family member actually opens this for: confirm who is being
 * watched and by which camera, check the camera is alive, then the boring things (version,
 * sign out). Device health therefore sits *above* settings, not hidden behind a submenu —
 * "is the camera still on?" is a real daily question, not an advanced one.
 */
@Composable
fun AccountScreen(
    state: UiState,
    notificationsEnabled: Boolean,
    onNotificationSettings: () -> Unit,
    onSelectResident: (String) -> Unit,
    onOpenDevice: () -> Unit,
    onOpenEvents: () -> Unit,
    onLogout: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val scroll = rememberScrollState()
    val user = state.user
    val resident = state.resident
    val device = state.device
    var confirmLogout by rememberSaveable { mutableStateOf(false) }

    if (confirmLogout) {
        AlertDialog(
            onDismissRequest = { confirmLogout = false },
            title = { Text("退出登录？") },
            text = { Text("退出后，将停止在本设备接收此账号的告警。") },
            confirmButton = { TextButton(onClick = { confirmLogout = false; onLogout() }) { Text("退出") } },
            dismissButton = { TextButton(onClick = { confirmLogout = false }) { Text("取消") } },
        )
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(scroll)
            .padding(horizontal = 20.dp),
    ) {
        Spacer(Modifier.height(20.dp))
        CareTitle("我的")

        // ---- who is being watched -------------------------------------------
        Spacer(Modifier.height(18.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(FjColors.surface)
                .padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = FjIcons.Resident,
                contentDescription = null,
                tint = FjColors.accent,
                modifier = Modifier.size(40.dp),
            )
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    text = resident?.name ?: "—",
                    color = FjColors.text,
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    text = listOfNotNull(resident?.room, resident?.careLevel?.let { "护理等级 $it" })
                        .joinToString(" · ")
                        .ifBlank { "—" },
                    color = FjColors.textTertiary,
                    style = MaterialTheme.typography.labelSmall,
                )
            }
        }
        if (state.residents.size > 1) {
            state.residents.filterNot { it.residentId == resident?.residentId }.forEach { person ->
                TextButton(onClick = { onSelectResident(person.residentId) }) {
                    Text("切换到 ${person.name}${person.room?.let { " · $it" }.orEmpty()}")
                }
            }
        }

        // ---- 我的绑定：家属自查“我绑定了哪些住户” ------------------------------
        if (state.user?.role == "FAMILY" || state.bindings.isNotEmpty()) {
            Spacer(Modifier.height(22.dp))
            SectionLabel("我的绑定")
            Spacer(Modifier.height(8.dp))
            if (state.bindings.isEmpty()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(FjColors.surface)
                        .padding(horizontal = 15.dp, vertical = 14.dp),
                ) {
                    Text(
                        text = state.bindingsError ?: "尚未绑定住户，请联系机构管理员开通。",
                        color = FjColors.textTertiary,
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            } else {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(FjColors.surface),
                ) {
                    state.bindings.forEachIndexed { index, binding ->
                        if (index > 0) Divider()
                        val name = state.residents.firstOrNull { it.residentId == binding.residentId }?.name
                            ?: binding.residentId
                        InfoRow(
                            label = name,
                            value = listOfNotNull(
                                binding.relation,
                                if (binding.isActive) null else binding.status,
                            ).joinToString(" · ").ifBlank { "已绑定" },
                        )
                    }
                }
            }
        }

        // ---- device health: the daily question ------------------------------
        Spacer(Modifier.height(22.dp))
        SectionLabel("设备")
        Spacer(Modifier.height(8.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(FjColors.surface)
                .clickable(onClick = onOpenDevice)
                .padding(horizontal = 15.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                Modifier
                    .size(8.dp)
                    .background(
                        if (device?.isOnline == true) FjColors.safe else FjColors.critical,
                        RoundedCornerShape(99.dp),
                    )
            )
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    text = device?.name ?: "客厅摄像头",
                    color = FjColors.text,
                    style = MaterialTheme.typography.bodyMedium,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = when {
                        device == null -> "未连接"
                        device.isOnline -> "在线 · v${device.modelVersion ?: "—"}"
                        else -> "离线"
                    },
                    color = if (device?.isOnline == true) FjColors.safe else FjColors.textTertiary,
                    style = MaterialTheme.typography.labelSmall,
                )
            }
            Chevron()
        }

        // ---- history shortcut ------------------------------------------------
        Spacer(Modifier.height(22.dp))
        SectionLabel("数据")
        Spacer(Modifier.height(8.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(FjColors.surface)
                .clickable(onClick = onOpenEvents)
                .padding(horizontal = 15.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "全部事件记录",
                color = FjColors.text,
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.weight(1f),
            )
            Text(
                text = "${state.events.size} 条",
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelSmall,
            )
            Spacer(Modifier.width(8.dp))
            Chevron()
        }

        // ---- account --------------------------------------------------------
        Spacer(Modifier.height(22.dp))
        SectionLabel("账号")
        Spacer(Modifier.height(8.dp))
        Column(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(FjColors.surface),
        ) {
            InfoRow("登录账号", user?.nickname ?: user?.userId ?: "—")
            Divider()
            InfoRow("角色", roleLabel(user?.role))
            Divider()
            InfoRow("服务地址", com.falljepa.mobile.network.CloudClient.host)
            Divider()
            InfoRow("版本", com.falljepa.mobile.BuildConfig.VERSION_NAME)
        }

        TextButton(onClick = onNotificationSettings) {
            Text(if (notificationsEnabled) "系统通知设置 · 已允许" else "系统通知设置 · 未允许")
        }

        // ---- sign out -------------------------------------------------------
        Spacer(Modifier.height(20.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(FjColors.dangerBg)
                .clickable { confirmLogout = true },
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = "退出登录",
                color = FjColors.danger,
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold,
            )
        }

        Spacer(Modifier.height(28.dp))
        Text(
            text = "Fall-JEPA 跌倒监护",
            color = FjColors.textTertiary,
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.fillMaxWidth(),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
        Spacer(Modifier.height(24.dp))
    }
}

/** Roles come from Cloud as snake_case enums; the UI never shows raw enum values. */
private fun roleLabel(role: String?): String = when (role) {
    "FAMILY" -> "家属"
    "CAREGIVER" -> "护理员"
    "ADMIN" -> "管理员"
    else -> role ?: "—"
}

@Composable
private fun InfoRow(label: String, value: String) {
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
            color = FjColors.textSecondary,
            style = MaterialTheme.typography.labelLarge,
        )
    }
}

@Composable
private fun Divider() {
    Box(
        Modifier
            .fillMaxWidth()
            .padding(start = 15.dp)
            .height(1.dp)
            .background(FjColors.hairlineSoft),
    )
}

/** A quiet right-pointing chevron. Drawn, not imported — one glyph does not justify a dep. */
@Composable
private fun Chevron() {
    Text(
        text = "›",
        color = FjColors.textTertiary,
        fontSize = 20.sp,
    )
}
