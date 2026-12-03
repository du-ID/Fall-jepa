package com.falljepa.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.TextButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.autofill.AutofillNode
import androidx.compose.ui.autofill.AutofillType
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalAutofill
import androidx.compose.ui.platform.LocalAutofillTree
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.falljepa.mobile.ui.theme.FjColors
import com.falljepa.mobile.ui.theme.FjShape
import com.falljepa.mobile.ui.components.CareBrand
import com.falljepa.mobile.ui.components.CareTitle
import com.falljepa.mobile.BuildConfig

/**
 * Sign-in.
 *
 * No logo wall, no marketing copy. The person opening this app is either on their way to a
 * room or checking on a parent — the screen's only job is to get them past itself. So: two
 * fields, one button, and the demo hint kept visible because this build is a demo.
 */
@Composable
fun LoginScreen(
    signingIn: Boolean,
    error: String?,
    onSignIn: (String, String) -> Unit,
    onRegisterByInvite: (code: String, username: String, password: String, displayName: String, email: String) -> Unit,
    onOpenDemo: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    var username by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var showPassword by remember { mutableStateOf(false) }
    var inviteMode by rememberSaveable { mutableStateOf(false) }
    var inviteCode by remember { mutableStateOf("") }
    var displayName by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }

    val ready = !signingIn && username.isNotBlank() && password.isNotBlank() &&
        (!inviteMode || inviteCode.isNotBlank())
    val submit: () -> Unit = {
        if (ready) {
            if (inviteMode) onRegisterByInvite(inviteCode, username, password, displayName, email)
            else onSignIn(username, password)
        }
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 22.dp, vertical = 20.dp),
    ) {
        CareBrand()
        Spacer(Modifier.height(26.dp))
        CareTitle("登录监护")
        Spacer(Modifier.height(6.dp))
        Text("查看监护画面和跌倒告警", color = FjColors.textSecondary, style = MaterialTheme.typography.bodyLarge)
        Spacer(Modifier.height(22.dp))
        Column(
            Modifier.fillMaxWidth().background(FjColors.surface, RoundedCornerShape(FjShape.lg))
                .border(1.dp, FjColors.hairlineSoft, RoundedCornerShape(FjShape.lg)).padding(16.dp),
        ) {
        if (inviteMode) {
            LoginField(
                value = inviteCode,
                onValueChange = { inviteCode = it },
                label = "邀请码",
                imeAction = ImeAction.Next,
            )
            Spacer(Modifier.height(12.dp))
        }
        LoginField(
            value = username,
            onValueChange = { username = it },
            label = "账号",
            imeAction = ImeAction.Next,
        )
        Spacer(Modifier.height(12.dp))
        LoginField(
            value = password,
            onValueChange = { password = it },
            label = "密码",
            isPassword = true,
            showPassword = showPassword,
            togglePassword = { showPassword = !showPassword },
            imeAction = if (inviteMode) ImeAction.Next else ImeAction.Done,
            onDone = submit,
        )
        if (inviteMode) {
            Spacer(Modifier.height(12.dp))
            LoginField(
                value = displayName,
                onValueChange = { displayName = it },
                label = "昵称（选填）",
                imeAction = ImeAction.Next,
            )
            Spacer(Modifier.height(12.dp))
            LoginField(
                value = email,
                onValueChange = { email = it },
                label = "邮箱（选填，用于接收告警）",
                imeAction = ImeAction.Done,
                onDone = submit,
            )
        }

        // Error sits directly under the fields it refers to, not in a banner at the top.
        if (error != null) {
            Spacer(Modifier.height(10.dp))
            Text(
                text = error,
                color = FjColors.critical,
                style = MaterialTheme.typography.labelSmall,
            )
        }

        Spacer(Modifier.height(20.dp))

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(50.dp)
                .clip(RoundedCornerShape(13.dp))
                .background(if (ready) FjColors.accent else FjColors.surfaceRaised)
                .clickable(enabled = ready, onClick = submit),
            contentAlignment = Alignment.Center,
        ) {
            if (signingIn) {
                CircularProgressIndicator(
                    color = FjColors.accent,
                    strokeWidth = 2.dp,
                    modifier = Modifier.size(20.dp),
                )
            } else {
                Text(
                    text = if (inviteMode) "注册并登录" else "登录",
                    color = if (ready) FjColors.accentInk else FjColors.textTertiary,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        }
        }

        TextButton(
            onClick = { inviteMode = !inviteMode },
            enabled = !signingIn,
            modifier = Modifier.fillMaxWidth(),
        ) { Text(if (inviteMode) "返回账号密码登录" else "我有邀请码，去注册") }

        Spacer(Modifier.height(12.dp))
        if (onOpenDemo != null) {
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(FjShape.md)).background(FjColors.safeBg)
                    .clickable(role = Role.Button, onClick = onOpenDemo).padding(13.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Box(Modifier.size(38.dp).background(FjColors.accent, RoundedCornerShape(FjShape.pill)), contentAlignment = Alignment.Center) {
                    Icon(Icons.Outlined.PlayArrow, null, tint = FjColors.accentInk)
                }
                Column {
                    Text("观看演示录像", color = FjColors.text, style = MaterialTheme.typography.titleMedium)
                    Text("无需登录", color = FjColors.textSecondary, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
        if (BuildConfig.DEBUG) {
            TextButton(
                onClick = { username = "family"; password = "demo1234" },
                enabled = !signingIn,
                modifier = Modifier.fillMaxWidth(),
            ) { Text("填入演示账号") }
        }
    }
}

@Composable
@OptIn(ExperimentalComposeUiApi::class)
private fun LoginField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    isPassword: Boolean = false,
    showPassword: Boolean = false,
    togglePassword: () -> Unit = {},
    imeAction: ImeAction = ImeAction.Next,
    onDone: () -> Unit = {},
) {
    val autofill = LocalAutofill.current
    val autofillTree = LocalAutofillTree.current
    val fill by rememberUpdatedState(onValueChange)
    val autofillNode = remember(isPassword) {
        AutofillNode(
            autofillTypes = listOf(if (isPassword) AutofillType.Password else AutofillType.Username),
            onFill = { fill(it) },
        )
    }
    DisposableEffect(autofillTree, autofillNode) {
        autofillTree += autofillNode
        onDispose { autofillTree.children.remove(autofillNode.id) }
    }
    TextField(
        value = value,
        onValueChange = onValueChange,
        modifier = Modifier
            .fillMaxWidth()
            .onGloballyPositioned { autofillNode.boundingBox = it.boundsInWindow() }
            .onFocusChanged {
                if (it.isFocused && autofillNode.boundingBox != null) autofill?.requestAutofillForNode(autofillNode)
                else autofill?.cancelAutofillForNode(autofillNode)
            }
            .clip(RoundedCornerShape(13.dp)),
        label = { Text(label) },
        trailingIcon = if (isPassword) {
            { TextButton(onClick = togglePassword) { Text(if (showPassword) "隐藏" else "显示") } }
        } else null,
        singleLine = true,
        visualTransformation = if (isPassword && !showPassword) PasswordVisualTransformation()
        else VisualTransformation.None,
        keyboardOptions = KeyboardOptions(
            keyboardType = if (isPassword) KeyboardType.Password else KeyboardType.Text,
            imeAction = imeAction,
        ),
        keyboardActions = KeyboardActions(onDone = { onDone() }),
        textStyle = MaterialTheme.typography.bodyLarge,
        colors = TextFieldDefaults.colors(
            focusedContainerColor = FjColors.safeBg,
            unfocusedContainerColor = FjColors.bg,
            focusedTextColor = FjColors.text,
            unfocusedTextColor = FjColors.text,
            cursorColor = FjColors.accent,
            focusedIndicatorColor = Color.Transparent,
            unfocusedIndicatorColor = Color.Transparent,
        ),
    )
}
