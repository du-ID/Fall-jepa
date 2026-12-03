package com.falljepa.mobile.live

import com.falljepa.mobile.data.FallJepaRepository
import com.falljepa.mobile.data.Outcome
import com.falljepa.mobile.network.LiveSessionDto

/**
 * Turns "I want to watch this camera" into a playable [VideoSource].
 *
 * Two things happen, in the contract's order (Section 3.9):
 *   1. ask Cloud for a live session (authorises the viewer, mints a short-lived token)
 *   2. build a source the player can actually open
 *
 * The Cloud never carries the pixels — it only authorises. So this class is where your
 * deployment decides *how* media is reached, and nothing else in the app has to change.
 */
class LiveSessionCoordinator(
    private val repo: FallJepaRepository = FallJepaRepository(),
) {

    /**
     * How this deployment serves media. Change this one value to match your Edge:
     *
     *  - [MediaRoute.WebRtc]      — the contract's target (Section 3.9). Cloud authorises,
     *                               Edge streams peer-to-peer. Default.
     *  - [MediaRoute.Rtsp]        — Edge RTSP Simulator or a real IP camera (LAN demo)
     *  - [MediaRoute.Hls]         — Edge pushes HLS to OBS/CDN (survives bad networks)
     *  - [MediaRoute.CloudProxy]  — Cloud relays the stream (simplest, costs bandwidth)
     */
    var route: MediaRoute = MediaRoute.WebRtc

    /** RTSP/HTTP endpoint template; `{device}` is replaced with the session's device id. */
    var mediaUrlTemplate: String = com.falljepa.mobile.BuildConfig.MEDIA_URL_TEMPLATE

    /**
     * The Edge's own signaling root, e.g. "http://10.0.2.2:8090".
     *
     * Set this when the Edge exposes signaling directly (LAN demo, or member C's build).
     * Left null, the offer goes through Cloud instead, which is the contract's shape and
     * what a production deployment uses. Comes from `local.properties`
     * (`FJ_EDGE_SIGNALING_BASE`); an empty value disables direct-Edge routing.
     */
    var edgeSignalingBase: String? = com.falljepa.mobile.BuildConfig.EDGE_SIGNALING_BASE
        .takeIf { it.isNotBlank() }

    sealed interface MediaRoute {
        data object Rtsp : MediaRoute
        data object Hls : MediaRoute
        data object CloudProxy : MediaRoute
        data object WebRtc : MediaRoute
    }

    sealed interface Result {
        data class Ready(val source: VideoSource, val session: LiveSessionDto) : Result
        data class Refused(val code: String, val message: String) : Result
    }

    /** Authorise with Cloud, then produce a playable source. */
    suspend fun prepare(deviceId: String, cameraId: String?, deviceLabel: String): Result {
        return when (val r = repo.liveSession(deviceId, cameraId)) {
            is Outcome.Err -> Result.Refused(r.code, r.message)
            is Outcome.Ok -> {
                val s = r.value
                if (s.deviceId != deviceId) {
                    return Result.Refused("DEVICE_MISMATCH", "云端未返回此房间的监控画面")
                }
                Result.Ready(buildSource(deviceLabel, s), s)
            }
        }
    }

    private fun buildSource(label: String, s: LiveSessionDto): VideoSource {
        val device = s.deviceId ?: "default"
        val url = mediaUrlTemplate.replace("{device}", device)
        // If Cloud hands back a directly playable feed, use it. This is what lets the app
        // show real pixels before an Edge exists — and it is additive: a backend that only
        // authorises (the contract's shape) leaves hlsUrl null and we fall through to route.
        //
        // WebRTC wins over the convenience URL when an Edge is configured, because otherwise
        // the WebRTC path can never be exercised on a deployment whose mock Cloud also serves
        // HLS — which is exactly how it stayed untested.
        // M11：后端已提供统一 MJPEG 预览（preview_url），优先使用，避免 App 侧 WebRTC 渲染依赖。
        s.previewUrl?.takeIf { it.isNotBlank() }?.let { feed ->
            return VideoSource.Mjpeg(label = label, url = feed)
        }
        val preferWebRtc = route == MediaRoute.WebRtc && !edgeSignalingBase.isNullOrBlank()
        if (!preferWebRtc) {
            s.hlsUrl?.takeIf { it.isNotBlank() }?.let { feed ->
                return if (feed.contains(".m3u8")) {
                    VideoSource.Hls(label = label, url = feed)
                } else {
                    VideoSource.Progressive(label = label, url = feed)
                }
            }
        }
        return when (route) {
            MediaRoute.Rtsp -> VideoSource.Rtsp(label = label, url = url)
            MediaRoute.Hls -> VideoSource.Hls(label = label, url = url)
            MediaRoute.CloudProxy -> VideoSource.Progressive(label = label, url = url)
            MediaRoute.WebRtc -> VideoSource.WebRtc(
                label = label,
                signalingUrl = s.signalingUrl ?: "",
                token = s.token,
                edgeSignalingBase = edgeSignalingBase,
            )
        }
    }
}
