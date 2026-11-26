package com.falljepa.mobile.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.HealthAndSafety
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape

@Composable
fun CareBrand(modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Box(
            Modifier.size(34.dp).background(FjColors.accent, RoundedCornerShape(FjShape.sm)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Outlined.HealthAndSafety, null, Modifier.size(21.dp), tint = FjColors.accentInk)
        }
        Text("Fall-JEPA", color = FjColors.text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
    }
}

@Composable
fun CareTitle(title: String, modifier: Modifier = Modifier) {
    Text(
        text = title,
        modifier = modifier.semantics { heading() },
        color = FjColors.text,
        style = MaterialTheme.typography.headlineMedium,
    )
}

@Composable
fun CareStatus(label: String, ink: Color, fill: Color, modifier: Modifier = Modifier) {
    Row(
        modifier.background(fill, RoundedCornerShape(FjShape.pill)).padding(horizontal = 10.dp, vertical = 5.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(6.dp).background(ink, RoundedCornerShape(FjShape.pill)))
        Text(label, color = ink, style = MaterialTheme.typography.labelSmall)
    }
}
