package com.falljepa.mobile.live

import android.content.Context
import androidx.annotation.OptIn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.rtsp.RtspMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.DefaultDataSource
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Owns one ExoPlayer and maps its noisy callback surface onto the four states the UI
 * actually shows. Kept out of the composable so rotation or a tab switch does not tear
 * down a stream that is still healthy.
 *
 * Call [attach] when the surface appears and [release] when the screen leaves. [retry] is
 * the only recovery path the UI needs.
 */
@OptIn(UnstableApi::class)
class LivePlayerController(private val context: Context, private val recording: Boolean = false) {

    private val _status = MutableStateFlow(LiveStatusInfo())
    val status: StateFlow<LiveStatusInfo> = _status.asStateFlow()

    var player: ExoPlayer? by mutableStateOf(null)
        private set

    private var current: VideoSource? = null
    private var muted = true

    /**
     * Live tuning: a long buffer hides camera jitter, but the default load control waits
     * for 2.5s before playing — far too slow for a monitor that must feel immediate.
     */
    private fun buildPlayer(): ExoPlayer {
        val loadControl = DefaultLoadControl.Builder()
            .setBufferDurationsMs(
                /* minBufferMs = */ 1_000,
                /* maxBufferMs = */ 8_000,
                /* bufferForPlaybackMs = */ 300,
                /* bufferForPlaybackAfterRebufferMs = */ 500,
            )
            .build()

        val http = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
            .setConnectTimeoutMs(8_000)
            .setReadTimeoutMs(12_000)

        return ExoPlayer.Builder(context)
            .setLoadControl(loadControl)
            .setMediaSourceFactory(DefaultMediaSourceFactory(DefaultDataSource.Factory(context, http)))
            .build()
            .apply {
                playWhenReady = true
                volume = 0f // monitoring starts muted; audio is opt-in
                addListener(object : Player.Listener {
                    override fun onPlaybackStateChanged(state: Int) {
                        when (state) {
                            Player.STATE_BUFFERING -> emit(LiveState.BUFFERING)
                            Player.STATE_READY -> emit(LiveState.PLAYING)
                            Player.STATE_ENDED -> if (recording) emit(LiveState.IDLE)
                                else emit(LiveState.RECONNECTING, "画面已断开")
                            Player.STATE_IDLE -> Unit
                        }
                    }

                    override fun onPlayerError(error: PlaybackException) {
                        val msg = when (error.errorCode) {
                            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED,
                            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT ->
                                "连不上摄像头，检查网络"
                            PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS ->
                                "画面地址拒绝访问"
                            else -> "画面播放失败"
                        }
                        emit(LiveState.ERROR, msg)
                    }
                })
            }
    }

    private fun emit(state: LiveState, message: String? = null) {
        _status.value = _status.value.copy(state = state, message = message)
    }

    /** Start (or switch to) a source. Safe to call repeatedly with the same source. */
    fun play(source: VideoSource) {
        if (current == source && player != null) {
            player?.playWhenReady = true
            return
        }
        current = source
        val p = player ?: buildPlayer().also { player = it }
        p.stop()
        p.clearMediaItems()
        p.repeatMode = if (source is VideoSource.Progressive && source.loop) {
            Player.REPEAT_MODE_ONE
        } else Player.REPEAT_MODE_OFF
        emit(LiveState.CONNECTING)

        val item = when (source) {
            is VideoSource.Rtsp -> {
                // RTSP carries its own transport; build the source directly.
                val rtsp = RtspMediaSource.Factory()
                    .setForceUseRtpTcp(true) // TCP survives NAT and most firewalls
                    .setTimeoutMs(10_000)
                    .createMediaSource(MediaItem.fromUri(source.url))
                p.setMediaSource(rtsp)
                null
            }
            is VideoSource.Hls -> MediaItem.fromUri(source.url)
            is VideoSource.Progressive -> MediaItem.fromUri(source.url)
            is VideoSource.WebRtc -> {
                // Media3 cannot render WebRTC. The session is already authorised, so the
                // viewer states the truth instead of showing a fake frozen frame.
                emit(LiveState.UNAUTHORIZED, "WebRTC 通道需要接入渲染库")
                null
            }
            is VideoSource.Mjpeg -> null // MJPEG 由 MjpegPlayerController 渲染，ExoPlayer 不参与
        }
        if (item != null) {
            p.setMediaItem(item)
        }
        if (source is VideoSource.WebRtc || source is VideoSource.Mjpeg) return
        p.prepare()
        p.play()
    }

    fun retry() {
        val source = current ?: return
        current = null
        play(source)
    }

    fun toggleMute(): Boolean {
        muted = !muted
        player?.volume = if (muted) 0f else 1f
        return muted
    }

    val isMuted: Boolean get() = muted

    /** Live streams should never be paused by a stray tap; pause only when backgrounded. */
    fun pause() {
        player?.playWhenReady = false
    }

    fun resume() {
        player?.playWhenReady = true
    }

    fun release() {
        player?.release()
        player = null
        current = null
        _status.value = LiveStatusInfo()
    }
}
