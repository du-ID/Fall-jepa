package com.falljepa.mobile.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape

enum class FjTab(val label: String, val icon: ImageVector) {
    ALERTS("监护", FjIcons.FallAlert),
    HISTORY("记录", FjIcons.History),
    ACCOUNT("我的", FjIcons.Person),
}

@Composable
fun FjBottomBar(
    selected: FjTab,
    alertCount: Int,
    onSelect: (FjTab) -> Unit,
    modifier: Modifier = Modifier,
) {
    val view = LocalView.current
    Column(modifier.fillMaxWidth().background(FjColors.bg)) {
        HorizontalDivider(color = FjColors.hairlineSoft)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .selectableGroup()
                .padding(horizontal = 8.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            FjTab.entries.forEach { tab ->
                val active = tab == selected
                val tint = if (active) FjColors.selected else FjColors.textTertiary
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 48.dp)
                        .clip(RoundedCornerShape(12.dp))
                        .selectable(selected = active, role = Role.Tab) {
                            if (!active) {
                                view.performHapticFeedback(android.view.HapticFeedbackConstants.CLOCK_TICK)
                                onSelect(tab)
                            }
                        }
                        .padding(vertical = 5.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(Modifier.size(width = 56.dp, height = 27.dp), contentAlignment = Alignment.Center) {
                        Icon(tab.icon, null, Modifier.size(23.dp), tint = tint)
                        if (tab == FjTab.ALERTS && alertCount > 0) {
                            Text(
                                text = if (alertCount > 99) "99+" else alertCount.toString(),
                                color = FjColors.accentInk,
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier
                                    .align(Alignment.TopEnd)
                                    .offset(x = 16.dp, y = (-3).dp)
                                    .background(FjColors.critical, RoundedCornerShape(FjShape.pill))
                                    .semantics { contentDescription = "$alertCount 条未处置告警" }
                                    .padding(horizontal = 5.dp),
                            )
                        }
                    }
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = tab.label,
                        color = tint,
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                    )
                }
            }
        }
    }
}
