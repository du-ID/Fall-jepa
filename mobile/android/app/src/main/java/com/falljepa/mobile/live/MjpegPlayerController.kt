package com.falljepa.mobile.live

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit

/**
 * Plays the Cloud's MJPEG live preview (`preview_url`) — `multipart/x-mixed-replace`.
 *
 * ExoPlayer cannot render MJPEG, so this reads the HTTP stream directly: it slices every
 * JPEG frame between the SOI (FFD8) and EOI (FFD9) markers, decodes it, and publishes a
 * Bitmap that the Compose surface paints. One long-lived connection, no per-frame request.
 */
class MjpegPlayerController(private val context: Context) {

    private val _status = MutableStateFlow(LiveStatusInfo())
    val status: StateFlow<LiveStatusInfo> = _status.asStateFlow()

    /** Latest decoded frame; null until the first arrives. */
    var frame: Bitmap? by mutableStateOf(null)
        private set

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var job: Job? = null
    private var lastSource: VideoSource.Mjpeg? = null

    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS) // long-lived stream: never time out mid-frame
        .retryOnConnectionFailure(true)
        .build()

    private fun emit(state: LiveState, message: String? = null) {
        _status.value = _status.value.copy(state = state, message = message)
    }

    fun play(source: VideoSource.Mjpeg) {
        stop()
        lastSource = source
        emit(LiveState.CONNECTING)
        job = scope.launch {
            try {
                client.newCall(Request.Builder().url(source.url).build()).execute().use { response ->
                    if (!response.isSuccessful) {
                        emit(LiveState.ERROR, "画面地址拒绝访问")
                        return@launch
                    }
                    val input = response.body?.byteStream() ?: run {
                        emit(LiveState.ERROR, "画面无数据")
                        return@launch
                    }
                    val frameBytes = ByteArrayOutputStream(256 * 1024)
                    val buffer = ByteArray(32 * 1024)
                    var previous = -1
                    var firstFrame = true
                    while (isActive) {
                        val read = input.read(buffer)
                        if (read < 0) {
                            emit(LiveState.RECONNECTING, "画面已断开")
                            return@launch
                        }
                        for (index in 0 until read) {
                            val value = buffer[index].toInt() and 0xFF
                            if (previous == 0xFF && value == 0xD8) {
                                frameBytes.reset()
                                frameBytes.write(0xFF)
                                frameBytes.write(0xD8)
                            } else if (previous == 0xFF && value == 0xD9 && frameBytes.size() > 2) {
                                frameBytes.write(value)
                                val jpeg = frameBytes.toByteArray()
                                frameBytes.reset()
                                val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)
                                if (bitmap != null) {
                                    withContext(Dispatchers.Main) { frame = bitmap }
                                    if (firstFrame) {
                                        emit(LiveState.PLAYING)
                                        firstFrame = false
                                    }
                                }
                            } else {
                                frameBytes.write(value)
                            }
                            previous = value
                        }
                    }
                }
            } catch (c: kotlinx.coroutines.CancellationException) {
                throw c
            } catch (e: Exception) {
                if (isActive) emit(LiveState.ERROR, "画面播放失败")
            }
        }
    }

    fun retry() {
        lastSource?.let { play(it) } ?: emit(LiveState.ERROR, "无法重试画面")
    }

    fun stop() {
        job?.cancel()
        job = null
        frame = null
        _status.value = LiveStatusInfo()
    }

    fun release() {
        stop()
        scope.cancel()
    }
}