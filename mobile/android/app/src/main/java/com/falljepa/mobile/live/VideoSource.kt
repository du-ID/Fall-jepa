package com.falljepa.mobile.live

import com.falljepa.mobile.BuildConfig

val bundledDemoVideo: VideoSource.Progressive? = if (BuildConfig.DEBUG) {
    VideoSource.Progressive("演示录像", "asset:///fall_jepa_demo.mp4")
} else null

fun bundledCameraDemo(deviceName: String?): VideoSource.Progressive? {
    if (!BuildConfig.DEBUG) return null
    return when (deviceName) {
        "客厅摄像头" -> VideoSource.Progressive(deviceName, "asset:///fall_jepa_living_room.mp4", loop = true)
        "卧室摄像头" -> bundledDemoVideo?.copy(label = deviceName, loop = true)
        else -> null
    }
}

/**
 * A live video source, abstracted so the player UI never learns what protocol it is
 * talking to. Wire your real stream by constructing one of the [VideoSource] variants —
 * the viewer, controls, states and layout stay untouched.
 *
 * The Cloud only authorises; it never proxies media (Common Contract Section 6.7). So a
 * source is always "ask Cloud for a session, then connect to Edge yourself".
 */
sealed interface VideoSource {

    /** Human label shown in the viewer chrome. */
    val label: String

    /**
     * RTSP — what most IP cameras and the Edge RTSP Simulator speak.
     * Example: rtsp://192.168.1.20:8554/live
     */
    data class Rtsp(
        override val label: String,
        val url: String,
        val username: String? = null,
        val password: String? = null,
    ) : VideoSource

    /**
     * HLS — best for flaky networks; a few seconds behind but survives drops.
     * Example: https://obs.example.com/live/index.m3u8
     */
    data class Hls(
        override val label: String,
        val url: String,
    ) : VideoSource

    /** Progressive MP4 / fMP4 over HTTP — event playback and simple demos. */
    data class Progressive(
        override val label: String,
        val url: String,
        val loop: Boolean = false,
    ) : VideoSource

    /**
     * MJPEG multipart over HTTP — the Cloud's unified live preview (`preview_url`).
     * Rendered by [MjpegPlayerController] because ExoPlayer cannot decode multipart MJPEG.
     */
    data class Mjpeg(
        override val label: String,
        val url: String,
    ) : VideoSource

    /**
     * WebRTC — the contract's target for PC/Mobile live view (Section 3.9).
     *
     * [signalingUrl] and [token] come from POST /api/v1/live/session. [edgeSignalingBase]
     * is set when the Edge exposes its own signaling endpoint; leaving it null routes the
     * offer through Cloud instead, which is the contract's shape.
     *
     * Carrying the mode here rather than defaulting inside the panel is deliberate: the
     * panel previously always built a CloudRelay channel, so a deployment with a direct
     * Edge could never connect no matter how it was configured.
     */
    data class WebRtc(
        override val label: String,
        val signalingUrl: String,
        val token: String,
        val iceServers: List<String> = emptyList(),
        /** e.g. "http://10.0.2.2:8090" — the Edge's own signaling root, if it has one. */
        val edgeSignalingBase: String? = null,
    ) : VideoSource {
        val useDirectEdge: Boolean get() = !edgeSignalingBase.isNullOrBlank()
    }
}

/** Why a source is not playing, in words a caregiver can act on. */
enum class LiveState {
    IDLE,
    CONNECTING,
    PLAYING,
    BUFFERING,
    /** Stream dropped — the viewer offers retry. */
    RECONNECTING,
    /** Cloud refused the session (no online device, token expired). */
    UNAUTHORIZED,
    ERROR,
}

data class LiveStatusInfo(
    val state: LiveState = LiveState.IDLE,
    val message: String? = null,
    /** Seconds of session left, from the Cloud token TTL. */
    val sessionSecondsLeft: Int? = null,
)

/** Optional: pull a still frame for the alert card thumbnail. */
interface FrameGrabber {
    suspend fun captureJpeg(): ByteArray?
}
