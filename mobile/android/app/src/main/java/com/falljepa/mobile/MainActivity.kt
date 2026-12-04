package com.falljepa.mobile

import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.core.app.NotificationManagerCompat
import com.falljepa.mobile.ui.icons.FjGlyphs
import com.falljepa.mobile.ui.theme.FjSpace
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.falljepa.mobile.data.MainViewModel
import com.falljepa.mobile.data.AppInstallReporter
import com.falljepa.mobile.data.AlarmState
import com.falljepa.mobile.data.RiskLevel
import com.falljepa.mobile.push.AlarmNotifier
import com.falljepa.mobile.push.BackgroundPush
import com.falljepa.mobile.live.LiveVideoPanel
import com.falljepa.mobile.live.VideoSource
import com.falljepa.mobile.live.bundledCameraDemo
import com.falljepa.mobile.live.bundledDemoVideo
import com.falljepa.mobile.network.LocalDemoApi
import com.falljepa.mobile.network.AppUpdateCheckDto
import com.falljepa.mobile.ui.components.BackButton
import com.falljepa.mobile.ui.components.CareStatus
import com.falljepa.mobile.ui.components.CareTitle
import com.falljepa.mobile.ui.components.FjBottomBar
import com.falljepa.mobile.ui.components.FjTab
import com.falljepa.mobile.ui.screens.AccountScreen
import com.falljepa.mobile.ui.screens.AlarmDetailScreen
import com.falljepa.mobile.ui.screens.AlertsScreen
import com.falljepa.mobile.ui.screens.DeviceScreen
import com.falljepa.mobile.ui.screens.HistoryScreen
import com.falljepa.mobile.ui.screens.LoginScreen
import com.falljepa.mobile.ui.screens.PlaybackScreen
import com.falljepa.mobile.ui.theme.FallJepaTheme
import com.falljepa.mobile.ui.theme.FjColors

class MainActivity : ComponentActivity() {

    companion object {
        /** Alarm id the notification should open, read on cold start and on new intent. */
        const val EXTRA_ALARM_ID = "com.falljepa.mobile.extra.ALARM_ID"

        /** Set when the alarm should be shown full-screen (a critical fall, not a warning). */
        const val EXTRA_FULLSCREEN_ALARM = "com.falljepa.mobile.extra.FULLSCREEN_ALARM"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val transparent = android.graphics.Color.TRANSPARENT
        enableEdgeToEdge(SystemBarStyle.dark(transparent), SystemBarStyle.dark(transparent))
        applyAlarmWindowMode(intent)
        // A tap on an alarm notification must land on that alarm, not just the app.
        openAlarmRequest.value = intent?.getStringExtra(EXTRA_ALARM_ID)
        setContent {
            FallJepaTheme {
                Surface(color = FjColors.bg, modifier = Modifier.fillMaxSize()) {
                    val requestedAlarmId by openAlarmRequest.collectAsStateWithLifecycle()
                    FallJepaApp(
                        requestedAlarmId = requestedAlarmId,
                        onAlarmRequestConsumed = { id -> openAlarmRequest.compareAndSet(id, null) },
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        applyAlarmWindowMode(intent)
        // Only matters when the app was already open; a cold start goes through onCreate.
        intent.getStringExtra(EXTRA_ALARM_ID)?.let { id ->
            openAlarmRequest.value = id
        }
    }

    /** Notification taps that arrive while the app is running. */
    private val openAlarmRequest = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)

    private fun applyAlarmWindowMode(intent: Intent?) {
        if (android.os.Build.VERSION.SDK_INT >= 27) {
            val showOnLock = intent?.getBooleanExtra(EXTRA_FULLSCREEN_ALARM, false) == true
            setTurnScreenOn(showOnLock)
        }
    }
}

@Composable
private fun FallJepaApp(
    requestedAlarmId: String?,
    onAlarmRequestConsumed: (String) -> Unit,
    vm: MainViewModel = viewModel(),
) {
    val state by vm.state.collectAsStateWithLifecycle()
    val context = androidx.compose.ui.platform.LocalContext.current
    var tab by rememberSaveable { mutableStateOf(FjTab.ALERTS) }
    var openAlarmId by rememberSaveable { mutableStateOf<String?>(null) }
    var openEventId by rememberSaveable { mutableStateOf<String?>(null) }
    var showDevice by rememberSaveable { mutableStateOf(false) }
    var fullscreen by rememberSaveable { mutableStateOf(false) }
    var showDemoVideo by rememberSaveable { mutableStateOf(false) }
    var showLiveCameras by rememberSaveable { mutableStateOf(false) }
    fun openAlarm(id: String) {
        tab = FjTab.ALERTS
        openEventId = null
        showDevice = false
        fullscreen = false
        openAlarmId = id
    }

    // The ViewModel has no Context; hand it the cache once so boot() can hydrate.
    remember {
        // Restore any stored session before the first network call, so a killed app comes
        // back signed in instead of showing the login form.
        com.falljepa.mobile.network.TokenStore.init(context)
        if (BuildConfig.OFFLINE_DEMO) LocalDemoApi.init(context)
        vm.cache = com.falljepa.mobile.data.SnapshotStore(context)
        vm.start()
        true
    }

    // A notification tap decides the first screen; consume it so a recomposition does not
    // yank the user back to the alarm after they navigate away.
    LaunchedEffect(requestedAlarmId, state.booting, state.signedOut) {
        if (requestedAlarmId != null && !state.booting && !state.signedOut) {
            openAlarm(requestedAlarmId)
            onAlarmRequestConsumed(requestedAlarmId)
        }
    }
    LaunchedEffect(state.signedOut) {
        if (state.signedOut) {
            openAlarmId = null
            openEventId = null
            showDevice = false
            fullscreen = false
        }
    }
    LaunchedEffect(openAlarmId, state.signedOut) {
        val id = openAlarmId
        if (id != null && !state.signedOut) vm.loadAlarm(id)
    }
    LaunchedEffect(openEventId, state.signedOut) {
        val id = openEventId
        if (id != null && !state.signedOut) vm.loadEvent(id)
    }
    LaunchedEffect(showDevice, state.device?.deviceId, state.signedOut) {
        if (showDevice && !state.signedOut) vm.loadDeviceEvents(state.device?.deviceId)
    }

    // Notifications are the whole point of a fall detector: wire the socket's alarm event to
    // the notifier once, and create the channels up front so the first real alarm is not the
    // first time Android hears about them (channel creation is silent and cheap).
    DisposableEffect(context, vm) {
        AlarmNotifier.ensureChannels(context)
        vm.onAlarmArrived = { alarm ->
            val resident = vm.state.value.residents.firstOrNull { it.residentId == alarm.residentId }
            AlarmNotifier.showAlarm(
                context = context.applicationContext,
                alarm = alarm,
                residentName = resident?.name,
                room = resident?.room,
            )
        }
        onDispose { vm.onAlarmArrived = null }
    }

    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var notificationsEnabled by remember { mutableStateOf(NotificationManagerCompat.from(context).areNotificationsEnabled()) }
    val notificationPrefs = remember(context) { context.getSharedPreferences("notification_options", android.content.Context.MODE_PRIVATE) }
    var showNotificationPrompt by rememberSaveable { mutableStateOf(false) }
    var updateCheck by remember { mutableStateOf<AppUpdateCheckDto?>(null) }
    val requestPermission = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission(),
    ) { notificationsEnabled = NotificationManagerCompat.from(context).areNotificationsEnabled() }
    fun openNotificationSettings() {
        context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
    }
    DisposableEffect(lifecycle, context) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                notificationsEnabled = NotificationManagerCompat.from(context).areNotificationsEnabled()
            }
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(state.booting, state.signedOut) {
        if (!BuildConfig.OFFLINE_DEMO && !state.booting && !state.signedOut && !notificationsEnabled &&
            !notificationPrefs.getBoolean("prompt_seen", false) && requestedAlarmId == null
        ) {
            showNotificationPrompt = true
        }
    }
    LaunchedEffect(state.booting, state.signedOut, notificationsEnabled, state.socketConnected) {
        if (!BuildConfig.OFFLINE_DEMO && !state.booting && !state.signedOut && notificationsEnabled) BackgroundPush.register(context)
    }
    LaunchedEffect(state.booting, state.signedOut, state.user?.userId) {
        if (!BuildConfig.OFFLINE_DEMO && !state.booting && !state.signedOut && state.user != null) {
            AppInstallReporter.report(context)
        }
    }
    LaunchedEffect(Unit) {
        if (!BuildConfig.OFFLINE_DEMO) {
            AppInstallReporter.check(context) { result ->
                if (result != null && result.updateAvailable) {
                    android.os.Handler(android.os.Looper.getMainLooper()).post { updateCheck = result }
                }
            }
        }
    }
    if (showNotificationPrompt && !state.signedOut) {
        fun dismissPrompt() {
            notificationPrefs.edit().putBoolean("prompt_seen", true).apply()
            showNotificationPrompt = false
        }
        AlertDialog(
            onDismissRequest = ::dismissPrompt,
            title = { Text("接收跌倒告警") },
            text = { Text("允许系统通知后，手机可以显示跌倒告警。你也可以在「我的」中调整通知设置。") },
            confirmButton = {
                TextButton(onClick = {
                    dismissPrompt()
                    if (android.os.Build.VERSION.SDK_INT >= 33 && !notificationPrefs.getBoolean("system_requested", false)) {
                        notificationPrefs.edit().putBoolean("system_requested", true).apply()
                        requestPermission.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                    } else openNotificationSettings()
                }) { Text("开启通知") }
            },
            dismissButton = { TextButton(onClick = ::dismissPrompt) { Text("暂不开启") } },
        )
    }

    updateCheck?.let { info ->
        val latest = info.latest
        AlertDialog(
            onDismissRequest = { if (!info.force) updateCheck = null },
            title = { Text("发现新版本 ${latest?.version ?: ""}") },
            text = { Text(latest?.releaseNotes ?: "建议更新到最新版本以获得更好体验。") },
            confirmButton = {
                TextButton(onClick = {
                    latest?.artifactUrl?.takeIf { it.isNotBlank() }?.let { url ->
                        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url))) }
                    }
                    if (!info.force) updateCheck = null
                }) { Text("去下载") }
            },
            dismissButton = if (info.force) null else ({ TextButton(onClick = { updateCheck = null }) { Text("稍后") } }),
        )
    }

    val openedAlarm = openAlarmId?.let { id -> state.alarms.firstOrNull { it.alarmId == id } }
    val openedEvent = openEventId?.let { id -> state.events.firstOrNull { it.eventId == id } }
    val cameraDemo = bundledCameraDemo(state.device?.name)
    val demoPreview = cameraDemo.takeUnless { showLiveCameras }
    val previewDeviceId = when {
        BuildConfig.OFFLINE_DEMO || openEventId != null -> null
        openAlarmId != null -> openedAlarm?.deviceId
        else -> state.device?.deviceId.takeIf { demoPreview == null }
    }
    var selectedCameraId by remember { mutableStateOf<String?>(null) }
    val previewCameraId = if (openAlarmId != null) openedAlarm?.cameraId else selectedCameraId
    LaunchedEffect(previewDeviceId, previewCameraId, state.signedOut) {
        if (!state.signedOut) vm.prepareLiveSession(previewDeviceId, previewCameraId)
    }
    val currentSource = state.liveSource.takeIf {
        previewDeviceId != null && previewDeviceId == state.liveSourceDeviceId
    }
    if (openedAlarm?.state == AlarmState.RESOLVED) {
        LaunchedEffect(openedAlarm.alarmId) { AlarmNotifier.cancel(context, openedAlarm.alarmId) }
    }

    BackHandler(showDemoVideo || (!state.signedOut && (fullscreen || openAlarmId != null || openEventId != null || showDevice || tab != FjTab.ALERTS))) {
        when {
            showDemoVideo -> showDemoVideo = false
            fullscreen -> fullscreen = false
            openEventId != null -> openEventId = null
            openAlarmId != null -> openAlarmId = null
            showDevice -> showDevice = false
            else -> tab = FjTab.ALERTS
        }
    }

    Box(Modifier.fillMaxSize().systemBarsPadding()) {
        when {
            state.booting -> BootScreen()

            showDemoVideo && bundledDemoVideo != null -> {
                Column(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 12.dp)) {
                    BackButton(onClick = { showDemoVideo = false })
                    Spacer(Modifier.height(16.dp))
                    CareTitle("演示录像")
                    Spacer(Modifier.height(14.dp))
                    LiveVideoPanel(source = bundledDemoVideo, recording = true, cornerRadius = 20)
                }
            }

            state.signedOut -> LoginScreen(
                signingIn = state.signingIn,
                error = state.loginError,
                onSignIn = vm::signIn,
                onRegisterByInvite = vm::registerByInvite,
                onOpenDemo = if (bundledDemoVideo != null) ({ showDemoVideo = true }) else null,
            )

            fullscreen -> FullscreenLive(
                source = demoPreview ?: currentSource,
                deviceName = state.device?.name,
                riskLevel = state.live?.riskLevel ?: RiskLevel.UNKNOWN,
                riskPercent = state.live?.risk,
                recording = demoPreview != null,
                onClose = { fullscreen = false },
            )

            openedAlarm != null && openEventId == null -> AlarmDetailScreen(
                alarm = openedAlarm,
                resident = state.residents.firstOrNull { it.residentId == openedAlarm.residentId },
                action = state.alarmAction,
                actionError = state.alarmActionError,
                liveSource = currentSource,
                liveError = state.liveError.takeIf { previewDeviceId == state.liveSourceDeviceId },
                onRetryLive = { vm.prepareLiveSession(previewDeviceId, previewCameraId) },
                onBack = { openAlarmId = null },
                onAssign = { vm.onMyWay(openedAlarm.alarmId) },
                onAcknowledge = { vm.acknowledge(openedAlarm.alarmId) },
                onStartProgress = { vm.startProgress(openedAlarm.alarmId) },
                onOpenPlayback = { openEventId = openedAlarm.eventId },
                onResolve = { result, notes ->
                    vm.resolve(openedAlarm.alarmId, result, notes)
                },
            )

            openAlarmId != null && openEventId == null -> {
                val id = checkNotNull(openAlarmId)
                val lookupError = state.alarmLookupError?.takeIf { it.first == id }?.second
                Column(Modifier.fillMaxSize().padding(20.dp)) {
                    TextButton(onClick = { openAlarmId = null }) { Text("返回告警") }
                    if (lookupError == null) {
                        CircularProgressIndicator()
                        Text("正在加载告警…")
                    } else {
                        Text(lookupError)
                        TextButton(onClick = { vm.loadAlarm(id) }) { Text("重试") }
                    }
                }
            }

            openedEvent != null -> PlaybackScreen(
                event = openedEvent,
                resident = state.residents.firstOrNull { it.residentId == openedEvent.residentId },
                loading = state.loadingEventId == openedEvent.eventId,
                error = state.eventLookupError?.takeIf { it.first == openedEvent.eventId }?.second,
                onRetry = { vm.loadEvent(openedEvent.eventId) },
                onBack = { openEventId = null },
            )

            openEventId != null -> {
                val id = checkNotNull(openEventId)
                val error = state.eventLookupError?.takeIf { it.first == id }?.second
                Column(Modifier.fillMaxSize().padding(20.dp)) {
                    TextButton(onClick = { openEventId = null }) { Text("返回") }
                    if (error == null) {
                        CircularProgressIndicator()
                        Text("正在加载事件…")
                    } else {
                        Text(error)
                        TextButton(onClick = { vm.loadEvent(id) }) { Text("重试") }
                    }
                }
            }

            showDevice -> DeviceScreen(
                state = state,
                onBack = { showDevice = false },
                onRetry = { vm.refreshAll() },
                onOpenEvent = { openEventId = it },
            )

            else -> Column(Modifier.fillMaxSize()) {
                if (tab != FjTab.ALERTS && (!state.socketConnected || state.offline)) {
                    CareStatus(
                        state.cacheAgeMs?.let { "离线 · ${cacheAgeLabel(it)}前的数据" } ?: "连接中断",
                        FjColors.warning, FjColors.warningBg,
                        Modifier.padding(start = 20.dp, top = 8.dp),
                    )
                }
                Box(Modifier.weight(1f)) {
                    when (tab) {
                        FjTab.ALERTS -> AlertsScreen(
                            state = state,
                            liveSource = currentSource,
                            demoSource = demoPreview,
                            onTogglePreview = if (cameraDemo != null && !BuildConfig.OFFLINE_DEMO) {
                                { showLiveCameras = !showLiveCameras }
                            } else null,
                            onOpenAlarm = ::openAlarm,
                            onTapFullscreen = { fullscreen = true },
                            onSelectDevice = { selectedCameraId = null; vm.selectDevice(it) },
                            onRetry = { vm.retry() },
                            onRetryLive = { vm.prepareLiveSession(previewDeviceId, previewCameraId) },
                            selectedCameraId = selectedCameraId,
                            onSelectCamera = { selectedCameraId = it },
                        )
                        FjTab.HISTORY -> HistoryScreen(
                            state = state,
                            onOpenEvent = { openEventId = it },
                            onRetry = vm::retry,
                        )
                        FjTab.ACCOUNT -> AccountScreen(
                            state = state,
                            notificationsEnabled = notificationsEnabled,
                            onNotificationSettings = { openNotificationSettings() },
                            onSelectResident = vm::selectResident,
                            onOpenDevice = { showDevice = true },
                            onOpenEvents = { tab = FjTab.HISTORY },
                            onLogout = {
                                NotificationManagerCompat.from(context).cancelAll()
                                vm.signOut { BackgroundPush.unregister(context.applicationContext) }
                            },
                        )
                    }
                }
                FjBottomBar(
                    selected = tab,
                    alertCount = state.openAlarms.size,
                    onSelect = { tab = it },
                )
            }
        }

        state.error?.let { msg ->
            ErrorBanner(
                message = msg,
                onRetry = { vm.retry(); vm.clearError() },
                onDismiss = vm::clearError,
            )
        }
    }
}

/**
 * Full-bleed live view. Chrome is stripped back to one close control so the picture fills
 * the frame — a monitoring screen should disappear behind its subject.
 */
@Composable
private fun FullscreenLive(
    source: VideoSource?,
    deviceName: String?,
    riskLevel: RiskLevel,
    riskPercent: Double?,
    recording: Boolean,
    onClose: () -> Unit,
) {
    Box(
        Modifier
            .fillMaxSize()
            .background(androidx.compose.ui.graphics.Color.Black),
    ) {
        LiveVideoPanel(
            source = source,
            deviceName = deviceName,
            riskLevel = riskLevel,
            riskPercent = riskPercent,
            aspectRatio = 16f / 9f,
            cornerRadius = 0,
            showChrome = true,
            recording = recording,
            modifier = Modifier.align(Alignment.Center),
        )
        if (recording) {
            Text(
                text = listOfNotNull("演示监控", deviceName).joinToString(" · "),
                color = Color.White,
                style = MaterialTheme.typography.labelLarge,
                modifier = Modifier.align(Alignment.TopStart).padding(20.dp),
            )
        }
        Text(
            text = "关闭",
            color = androidx.compose.ui.graphics.Color.White,
            style = MaterialTheme.typography.labelLarge,
            modifier = Modifier
                .align(Alignment.TopEnd)
                .padding(16.dp)
                .background(
                    androidx.compose.ui.graphics.Color(0x99000000),
                    RoundedCornerShape(99.dp),
                )
                .clickable(onClick = onClose)
                .padding(horizontal = 16.dp, vertical = 8.dp),
        )
    }
}

/** "3分钟" / "2小时" — how stale the cached snapshot is, in the same voice as the alarm ages. */
private fun cacheAgeLabel(ms: Long): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return when {
        s < 60 -> "不到1分钟"
        s < 3600 -> "${s / 60}分钟"
        s < 86400 -> "${s / 3600}小时"
        else -> "${s / 86400}天"
    }
}

@Composable
private fun BootScreen() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator(
                color = FjColors.accent,
                strokeWidth = 2.5.dp,
                modifier = Modifier.size(30.dp),
            )
            Spacer(Modifier.height(16.dp))
            Text(
                text = "正在连接云端…",
                color = FjColors.textSecondary,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
}

@Composable
private fun BoxScope.ErrorBanner(
    message: String,
    onRetry: () -> Unit,
    onDismiss: () -> Unit,
) {
    Column(
        Modifier
            .align(Alignment.BottomCenter)
            .fillMaxWidth()
            .padding(16.dp)
            .background(FjColors.surface, RoundedCornerShape(14.dp))
            .padding(16.dp),
    ) {
        Text(
            text = message,
            color = FjColors.text,
            style = MaterialTheme.typography.bodyMedium,
        )
        Spacer(Modifier.height(10.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(
                text = "重试",
                color = FjColors.accent,
                style = MaterialTheme.typography.labelLarge,
                modifier = Modifier
                    .background(FjColors.surfaceRaised, RoundedCornerShape(8.dp))
                    .clickable(onClick = onRetry)
                    .padding(horizontal = 14.dp, vertical = 7.dp),
            )
            Text(
                text = "关闭",
                color = FjColors.textTertiary,
                style = MaterialTheme.typography.labelLarge,
                modifier = Modifier
                    .clickable(onClick = onDismiss)
                    .padding(horizontal = 14.dp, vertical = 7.dp),
            )
        }
    }
}
