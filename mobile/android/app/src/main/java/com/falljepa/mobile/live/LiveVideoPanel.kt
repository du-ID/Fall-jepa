package com.falljepa.mobile.live

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.falljepa.mobile.ui.icons.FjGlyphs
import com.falljepa.mobile.ui.theme.FjShape
import com.falljepa.mobile.ui.theme.FjSpace
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import com.falljepa.mobile.R
import org.webrtc.SurfaceViewRenderer
import com.falljepa.mobile.data.RiskLevel
import com.falljepa.mobile.ui.components.color
import com.falljepa.mobile.ui.components.label
import com.falljepa.mobile.ui.theme.FjColors

/**
 * Live monitor surface.
 *
 * This is the module to drop anywhere you need a camera feed. It owns no navigation and
 * asks nothing of the caller beyond a [VideoSource]:
 *
 *   LiveVideoPanel(
 *       source = VideoSource.Rtsp("客厅摄像头", "rtsp://192.168.1.20:8554/live"),
 *       riskLevel = RiskLevel.WARNING,
 *       riskPercent = 0.68,
 *   )
 *
 * Everything else — player lifecycle, buffering, retry, mute, aspect fit, the risk
 * overlay — is handled here.
 */
@Composable
fun LiveVideoPanel(
    source: VideoSource?,
    modifier: Modifier = Modifier,
    riskLevel: RiskLevel = RiskLevel.UNKNOWN,
    riskPercent: Double? = null,
    deviceName: String? = null,
    /** 16:9 by default; portrait cameras pass 3f/4f. */
    aspectRatio: Float = 16f / 9f,
    cornerRadius: Int = 16,
    showChrome: Boolean = true,
    recording: Boolean = false,
    onTapFullscreen: (() -> Unit)? = null,
    sourcePending: Boolean = false,
    sourceError: String? = null,
    onRetrySource: (() -> Unit)? = null,
) {
    val context = LocalContext.current
    val controller = remember(source, recording) { LivePlayerController(context, recording) }
    val webrtc = remember(source) { WebRtcClient(context) }
    val mjpeg = remember(source) { MjpegPlayerController(context) }
    val status by controller.status.collectAsStateWithLifecycle()
    val rtcStatus by webrtc.status.collectAsStateWithLifecycle()
    val mjpegStatus by mjpeg.status.collectAsStateWithLifecycle()
    var muted by remember(source) { mutableStateOf(true) }

    val isWebRtc = source is VideoSource.WebRtc
    val isMjpeg = source is VideoSource.Mjpeg
    // The active state depends on which transport is in play.
    val activeState = when {
        isWebRtc -> rtcStatus.state
        isMjpeg -> mjpegStatus.state
        else -> status.state
    }
    val activeMessage = when {
        isWebRtc -> rtcStatus.message
        isMjpeg -> mjpegStatus.message
        else -> status.message
    }

    // Stop the stream when the screen leaves; restart when it returns.
    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, controller, webrtc, mjpeg) {
        val obs = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_STOP -> {
                    controller.pause()
                    webrtc.closeConnection()
                    mjpeg.stop()
                }
                Lifecycle.Event.ON_START -> {
                    if (source is VideoSource.WebRtc && webrtc.signaling != null) webrtc.connect(source)
                    if (source is VideoSource.Mjpeg) mjpeg.play(source)
                    if (!recording || (source as? VideoSource.Progressive)?.loop == true) controller.resume()
                }
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(obs)
            controller.release()
            webrtc.release()
            mjpeg.release()
        }
    }

    LaunchedEffect(source) {
        when (source) {
            null -> Unit
            is VideoSource.WebRtc -> {
                // Route through the Edge when the source names one; otherwise Cloud relays.
                // The mode has to come from the source — hardcoding CloudRelay here is why
                // a direct-Edge deployment could never connect.
                webrtc.signaling = CloudSignaling(
                    token = source.token,
                    mode = if (source.useDirectEdge) CloudSignaling.Mode.DirectEdge
                    else CloudSignaling.Mode.CloudRelay,
                    signalingUrl = source.signalingUrl,
                ).apply {
                    edgeSignalingBase = source.edgeSignalingBase
                }
                webrtc.connect(source)
            }
            is VideoSource.Mjpeg -> mjpeg.play(source)
            else -> controller.play(source)
        }
    }

    Box(
        modifier = modifier
            .fillMaxWidth()
            .aspectRatio(aspectRatio)
            .clip(RoundedCornerShape(cornerRadius.dp))
            .background(FjColors.monitor),
    ) {
        // ---- the surface ---------------------------------------------------
        if (isWebRtc) key(source) {
            // WebRTC paints into a SurfaceViewRenderer, not a Media3 PlayerView.
            AndroidView<SurfaceViewRenderer>(
                factory = { ctx ->
                    SurfaceViewRenderer(ctx).also { view ->
                        webrtc.attachRenderer(view)
                    }
                },
                update = { view -> webrtc.attachRenderer(view) },
                modifier = Modifier.fillMaxSize(),
            )
        } else if (isMjpeg && source != null) key(source) {
            // MJPEG 帧由 MjpegPlayerController 解码成 Bitmap，直接以 Image 绘制。
            val bitmap = mjpeg.frame
            if (bitmap != null) {
                Image(
                    bitmap = bitmap.asImageBitmap(),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            }
        } else if (source != null) key(source) {
            AndroidView<PlayerView>(
                factory = { ctx ->
                    (android.view.LayoutInflater.from(ctx).inflate(R.layout.fj_media_player, null) as PlayerView).apply {
                        useController = recording
                        resizeMode = if (recording) AspectRatioFrameLayout.RESIZE_MODE_FIT
                            else AspectRatioFrameLayout.RESIZE_MODE_ZOOM
                        setShutterBackgroundColor(android.graphics.Color.TRANSPARENT)
                        player = controller.player
                    }
                },
                update = { view ->
                    view.player = controller.player
                },
                modifier = Modifier.fillMaxSize(),
            )
        }

        // ---- state overlay --------------------------------------------------
        when (activeState) {
            LiveState.CONNECTING, LiveState.BUFFERING -> LoadingOverlay(
                text = if (activeState == LiveState.CONNECTING) "正在连接画面…" else "缓冲中…",
            )
            LiveState.RECONNECTING, LiveState.ERROR, LiveState.UNAUTHORIZED -> ErrorOverlay(
                message = activeMessage ?: "画面不可用",
                canRetry = activeState != LiveState.UNAUTHORIZED,
                onRetry = {
                    when {
                        isWebRtc -> (source as? VideoSource.WebRtc)?.let { webrtc.connect(it) }
                        isMjpeg -> mjpeg.retry()
                        else -> controller.retry()
                    }
                },
            )
            else -> Unit
        }

        if (source == null && sourcePending) {
            LoadingOverlay("正在连接画面…")
        } else if (source == null) {
            ErrorOverlay(
                message = sourceError ?: "画面暂时不可用",
                canRetry = onRetrySource != null,
                onRetry = { onRetrySource?.invoke() },
            )
        }

        // ---- chrome: label + risk + controls --------------------------------
        // No picture means no chrome. A timestamp over a black rectangle reads as "this is
        // live and simply dark", and a mute/fullscreen button for a stream that does not
        // exist is a control that does nothing when tapped. Both mislead; hide them.
        if (showChrome && source != null && !recording) {
            Row(
                modifier = Modifier
                    .align(Alignment.TopStart)
                    .padding(12.dp)
                    .clip(RoundedCornerShape(99.dp))
                    .background(Color(0x99000000))
                    .padding(horizontal = 11.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                if (activeState == LiveState.PLAYING) {
                    Box(
                        Modifier
                            .size(7.dp)
                            .clip(RoundedCornerShape(99.dp))
                            .background(FjColors.critical)
                    )
                    Text(
                        text = "LIVE",
                        color = Color.White,
                        fontSize = 10.5.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.5.sp,
                    )
                }
                Text(
                    text = deviceName ?: source?.label ?: "监控画面",
                    color = Color.White,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.Medium,
                )
            }

            // Wall-clock under the label. A monitor frame without a timestamp is not
            // evidence — the viewer has to know when "now" is.
            Row(
                modifier = Modifier
                    .align(Alignment.BottomStart)
                    .padding(12.dp)
                    .clip(RoundedCornerShape(6.dp))
                    .background(Color(0x99000000))
                    .padding(horizontal = 8.dp, vertical = 3.dp),
            ) {
                Text(
                    text = clockNow(),
                    color = Color(0xE6FFFFFF),
                    fontSize = 10.5.sp,
                    fontWeight = FontWeight.Medium,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                )
            }

            // risk badge — the same semantic colour as the rest of the app
            if (riskLevel != RiskLevel.UNKNOWN) {
                Row(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(12.dp)
                        .clip(RoundedCornerShape(99.dp))
                        .background(Color(0x99000000))
                        .padding(horizontal = 11.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Box(
                        Modifier
                            .size(7.dp)
                            .clip(RoundedCornerShape(99.dp))
                    .background(riskLevel.videoInk())
                    )
                    Text(
                        text = buildString {
                            append(riskLevel.label())
                            riskPercent?.let { append(" ").append((it * 100).toInt()).append("%") }
                        },
                        color = riskLevel.videoInk(),
                        fontSize = 11.5.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }

            // bottom controls
            Row(
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(FjSpace.sm),
                horizontalArrangement = Arrangement.spacedBy(FjSpace.xs),
            ) {
                if (!isWebRtc && !isMjpeg) {
                    CircleControl(
                        label = if (muted) "开启声音" else "静音",
                        onClick = { muted = controller.toggleMute() },
                    ) { tint ->
                        FjGlyphs.Volume(size = 20.dp, color = tint, muted = muted)
                    }
                }
                onTapFullscreen?.let { cb ->
                    CircleControl(label = "全屏观看", onClick = cb) { tint ->
                        FjGlyphs.Expand(size = 20.dp, color = tint)
                    }
                }
            }
        }

        if (recording && source != null && onTapFullscreen != null) {
            Box(Modifier.align(Alignment.TopEnd).padding(FjSpace.sm)) {
                CircleControl(label = "全屏观看", onClick = onTapFullscreen) { tint ->
                    FjGlyphs.Expand(size = 20.dp, color = tint)
                }
            }
        }

        // silent hint when the session will expire
        if (!isWebRtc) status.sessionSecondsLeft?.let { left ->
            AnimatedVisibility(
                visible = left in 1..20,
                enter = fadeIn(), exit = fadeOut(),
                modifier = Modifier.align(Alignment.BottomStart).padding(12.dp),
            ) {
                Text(
                    text = "会话 ${left}s 后过期",
                    color = RiskLevel.WARNING.videoInk(),
                    fontSize = 10.5.sp,
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(Color(0x99000000))
                        .padding(horizontal = 8.dp, vertical = 3.dp),
                )
            }
        }
    }
}

/**
 * Ticking wall-clock for the frame. Re-reads once a second so the timestamp is true,
 * not the moment the composable first drew.
 */
@Composable
private fun clockNow(): String {
    var now by remember { mutableStateOf(java.time.LocalTime.now()) }
    LaunchedEffect(Unit) {
        while (true) {
            now = java.time.LocalTime.now()
            kotlinx.coroutines.delay(1_000)
        }
    }
    return "%02d:%02d:%02d".format(now.hour, now.minute, now.second)
}

@Composable
private fun LoadingOverlay(text: String) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator(
                color = FjColors.monitorInk,
                strokeWidth = 2.dp,
                modifier = Modifier.size(26.dp),
            )
            Spacer(Modifier.height(10.dp))
            Text(text, color = FjColors.monitorInk, fontSize = 12.5.sp)
        }
    }
}

@Composable
private fun ErrorOverlay(message: String, canRetry: Boolean, onRetry: () -> Unit) {
    Box(
        Modifier
            .fillMaxSize()
            .background(Color(0xCC0C0E11)),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.padding(horizontal = 24.dp),
        ) {
            // A drawn camera mark above the message. Without it the empty panel was a large
            // black rectangle with one grey line in the middle, which reads as a rendering
            // failure rather than as a deliberate "no feed yet" state.
            FjGlyphs.Camera(size = 34.dp, color = FjColors.monitorInk)
            Spacer(Modifier.height(FjSpace.sm))
            Text(
                text = message,
                color = FjColors.monitorInk,
                fontSize = 13.sp,
                textAlign = TextAlign.Center,
            )
            if (canRetry) {
                Spacer(Modifier.height(12.dp))
                Text(
                    text = "重试",
                    color = FjColors.accent,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(FjColors.surfaceRaised)
                        .clickable(onClick = onRetry)
                        .padding(horizontal = 16.dp, vertical = 8.dp),
                )
            }
        }
    }
}

private fun RiskLevel.videoInk(): Color = when (this) {
    RiskLevel.SAFE -> Color(0xFFA3DFB4)
    RiskLevel.WATCH -> Color(0xFFB0D2FD)
    RiskLevel.WARNING -> Color(0xFFFFD78A)
    RiskLevel.CRITICAL -> Color(0xFFFFAFA2)
    RiskLevel.UNKNOWN -> FjColors.monitorInk
}

@Composable
private fun CircleControl(
    label: String,
    onClick: () -> Unit,
    content: @Composable (androidx.compose.ui.graphics.Color) -> Unit,
) {
    Box(
        // 44dp is the minimum comfortable touch target; these sit in the corner of a video
        // where a thumb is least accurate, so they get the full target rather than a visual
        // icon size. The glyph inside is drawn at 20dp to keep the chrome quiet.
        modifier = Modifier
            .size(48.dp)
            .clip(RoundedCornerShape(FjShape.pill))
            // A darker scrim than before, plus a hairline edge, so the control keeps its
            // shape over a bright frame instead of dissolving into it.
            .background(Color(0xB3000000))
            .border(1.dp, Color(0x1FFFFFFF), RoundedCornerShape(FjShape.pill))
            .clickable(role = Role.Button, onClick = onClick)
            .semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        content(Color.White)
    }
}
