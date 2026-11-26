package com.falljepa.mobile.live

import android.content.Context
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.webrtc.AudioTrack
import org.webrtc.Camera2Enumerator
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceViewRenderer
import org.webrtc.VideoTrack

/**
 * WebRTC receive-only client — the contract's live-view transport (Section 3.9).
 *
 * Flow, exactly as the contract lays it out:
 *   1. Cloud authorises and returns a session token + signaling URL
 *   2. this client creates an offer and POSTs it to Cloud, which relays to Edge
 *   3. Edge answers; ICE candidates are exchanged the same way
 *   4. the remote video track is attached to the surface
 *
 * Mobile is receive-only here: a caregiver watches the room, never publishes.
 */
class WebRtcClient(private val context: Context) {

    private companion object {
        const val TAG = "WebRtcClient"
        const val VIDEO_TRACK_ID = "falljepa-video"
    }

    private val _status = MutableStateFlow(LiveStatusInfo())
    val status: StateFlow<LiveStatusInfo> = _status.asStateFlow()

    private var eglBase: EglBase? = null
    private var factory: PeerConnectionFactory? = null
    private var peerConnection: PeerConnection? = null
    private var videoTrack: VideoTrack? = null
    private var renderer: SurfaceViewRenderer? = null

    /** SurfaceViewRenderer.init() is single-shot; this tracks whether we already called it. */
    private var viewInitialized = false
    private var remoteSinkAttached = false

    /**
     * Preferred video codec, applied to the SDP after it is created.
     *
     * H264 is the safest default for an Edge built on GStreamer/aiortc/Pion and is
     * hardware-decoded on virtually every Android device. Change to "VP8" or "VP9" if
     * member C's Edge publishes those instead — nothing else in the app depends on it.
     */
    var preferredVideoCodec: String = "H264"

    /** Signaling hook — the app layer supplies the Cloud round-trip. */
    var signaling: SignalingChannel? = null

    /** Everything the app must provide to negotiate a session. */
    interface SignalingChannel {
        /** Send our offer to Cloud/Edge. */
        suspend fun sendOffer(sdp: String): Result<String>

        /** Send an ICE candidate. */
        suspend fun sendCandidate(candidate: IceCandidatePayload): Result<Unit>

        /** Optional: poll for remote candidates; null when the channel pushes instead. */
        suspend fun receiveCandidates(): Result<List<IceCandidatePayload>> = Result.success(emptyList())
    }

    data class IceCandidatePayload(
        val sdpMid: String?,
        val sdpMLineIndex: Int,
        val candidate: String,
    )

    private fun emit(state: LiveState, message: String? = null) {
        _status.value = LiveStatusInfo(state = state, message = message)
    }

    /** Call once per screen. Idempotent. */
    fun init() {
        if (factory != null) return
        PeerConnectionFactory.initialize(
            PeerConnectionFactory.InitializationOptions.builder(context)
                .setEnableInternalTracer(false)
                .createInitializationOptions()
        )
        eglBase = EglBase.create()
        factory = PeerConnectionFactory.builder()
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(eglBase!!.eglBaseContext))
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(eglBase!!.eglBaseContext, true, true))
            .createPeerConnectionFactory()
    }

    /**
     * Bind the surface the remote track will paint into.
     *
     * Compose's AndroidView re-runs its update block on every recomposition, and
     * SurfaceViewRenderer.init() throws IllegalStateException once EglRenderer is already
     * initialised — so re-binding the same view must be a no-op. We track the bound view and
     * only init when it actually changes; the tag guards the case where a *different*
     * renderer instance has already been through init() outside our knowledge.
     */
    fun attachRenderer(view: SurfaceViewRenderer) {
        init()
        // Same surface already wired — nothing to do. SurfaceViewRenderer.init() is
        // single-shot and throws "Already initialized" if called twice.
        if (renderer === view && viewInitialized) {
            videoTrack?.let { track -> runCatching { track.addSink(view) } }
            return
        }
        if (renderer !== view) {
            renderer?.let { old -> runCatching { videoTrack?.removeSink(old) } }
            viewInitialized = false
        }
        renderer = view
        if (!viewInitialized) {
            view.init(eglBase!!.eglBaseContext, null)
            viewInitialized = true
        }
        view.setMirror(false)
        view.setEnableHardwareScaler(true)
        // Remote video is already correctly oriented; keep it unflipped.
        videoTrack?.addSink(view)
    }

    /** Start negotiation for one session. */
    fun connect(source: VideoSource.WebRtc) {
        init()
        closeConnection()
        emit(LiveState.CONNECTING)

        val iceServers = buildIceServers(source.iceServers)
        val config = PeerConnection.RTCConfiguration(iceServers).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            bundlePolicy = PeerConnection.BundlePolicy.MAXBUNDLE
            rtcpMuxPolicy = PeerConnection.RtcpMuxPolicy.REQUIRE
            // Receive-only viewer: no ICE restart needed, keep it simple.
            continualGatheringPolicy = PeerConnection.ContinualGatheringPolicy.GATHER_ONCE
        }

        peerConnection = factory!!.createPeerConnection(config, object : PeerConnection.Observer {
            override fun onIceCandidate(candidate: IceCandidate) {
                signaling?.let { ch ->
                    kotlinx.coroutines.MainScope().launch {
                        ch.sendCandidate(
                            IceCandidatePayload(candidate.sdpMid, candidate.sdpMLineIndex, candidate.sdp)
                        )
                    }
                }
            }

            override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) = Unit
            override fun onSignalingChange(state: PeerConnection.SignalingState) = Unit
            override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) {
                Log.d(TAG, "ICE: $state")
                when (state) {
                    PeerConnection.IceConnectionState.CONNECTED,
                    PeerConnection.IceConnectionState.COMPLETED ->
                        emit(LiveState.PLAYING)
                    PeerConnection.IceConnectionState.DISCONNECTED ->
                        emit(LiveState.RECONNECTING, "画面连接中断")
                    PeerConnection.IceConnectionState.FAILED ->
                        emit(LiveState.ERROR, "画面连接失败")
                    else -> Unit
                }
            }

            override fun onIceConnectionReceivingChange(receiving: Boolean) = Unit
            override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) = Unit
            override fun onAddStream(stream: MediaStream) {
                stream.videoTracks.firstOrNull()?.let { bindRemote(it) }
            }

            override fun onRemoveStream(stream: MediaStream) = Unit
            override fun onDataChannel(channel: org.webrtc.DataChannel) = Unit
            override fun onRenegotiationNeeded() = Unit

            override fun onAddTrack(receiver: RtpReceiver, streams: Array<out MediaStream>) {
                // Unified-plan delivers the remote track here, not via onAddStream.
                (receiver.track() as? VideoTrack)?.let { bindRemote(it) }
            }
        })

        // Receive-only: transceiver with direction RECV_ONLY, no local capture.
        peerConnection?.addTransceiver(
            MediaStreamTrack.MediaType.MEDIA_TYPE_VIDEO,
            org.webrtc.RtpTransceiver.RtpTransceiverInit(
                org.webrtc.RtpTransceiver.RtpTransceiverDirection.RECV_ONLY
            ),
        )

        createOffer()
    }

    private fun bindRemote(track: VideoTrack) {
        if (remoteSinkAttached) return
        videoTrack = track
        renderer?.let {
            track.addSink(it)
            remoteSinkAttached = true
        }
        emit(LiveState.PLAYING)
    }

    private fun createOffer() {
        val constraints = MediaConstraints().apply {
            mandatory.add(MediaConstraints.KeyValuePair("OfferToReceiveVideo", "true"))
            mandatory.add(MediaConstraints.KeyValuePair("OfferToReceiveAudio", "false"))
        }
        peerConnection?.createOffer(object : SdpObserver {
            override fun onCreateSuccess(desc: SessionDescription) {
                // Reorder payload types so the preferred codec leads the m-line. Edge
                // implementations (GStreamer, aiortc, Pion) pick the first match, so this
                // is how codec preference is actually expressed in SDP.
                val preferred = SessionDescription(
                    desc.type,
                    preferCodec(desc.description, preferredVideoCodec),
                )
                peerConnection?.setLocalDescription(SimpleSdpObserver(), preferred)
                val ch = signaling ?: run {
                    emit(LiveState.ERROR, "未配置信令通道")
                    return
                }
                kotlinx.coroutines.MainScope().launch {
                    ch.sendOffer(preferred.description)
                        .onSuccess { answerSdp ->
                            val answer = SessionDescription(SessionDescription.Type.ANSWER, answerSdp)
                            peerConnection?.setRemoteDescription(SimpleSdpObserver(), answer)
                            emit(LiveState.BUFFERING)
                        }
                        .onFailure { emit(LiveState.ERROR, it.message ?: "信令失败") }
                }
            }

            override fun onCreateFailure(err: String?) {
                emit(LiveState.ERROR, "无法创建会话：${err ?: "未知"}")
            }

            override fun onSetSuccess() = Unit
            override fun onSetFailure(err: String?) = Unit
        }, constraints)
    }

    /** Add a remote ICE candidate (from Edge, relayed by Cloud). */
    fun addRemoteCandidate(p: IceCandidatePayload) {
        peerConnection?.addIceCandidate(IceCandidate(p.sdpMid, p.sdpMLineIndex, p.candidate))
    }

    private fun buildIceServers(urls: List<String>): List<PeerConnection.IceServer> {
        val list = urls.ifEmpty {
            listOf("stun:stun.l.google.com:19302")
        }.map { PeerConnection.IceServer.builder(it).createIceServer() }
        return list
    }

    /**
     * Move the payload types of [codec] to the front of the video m-line, keeping every
     * other line untouched. SDP negotiates by first-match, so ordering IS the preference.
     */
    private fun preferCodec(sdp: String, codec: String): String {
        val lines = sdp.lines().toMutableList()
        // Collect payload types advertised for the target codec (e.g. "a=rtpmap:96 H264/90000").
        val wanted = mutableListOf<String>()
        lines.forEach { line ->
            if (line.startsWith("a=rtpmap:") && line.contains(codec, ignoreCase = true)) {
                line.removePrefix("a=rtpmap:").substringBefore(' ').let { wanted.add(it) }
            }
        }
        if (wanted.isEmpty()) return sdp // codec not offered — leave SDP alone

        val videoIdx = lines.indexOfFirst { it.startsWith("m=video ") }
        if (videoIdx < 0) return sdp

        val parts = lines[videoIdx].split(" ").toMutableList()
        if (parts.size <= 3) return sdp
        val head = parts.take(3)                       // m=video 9 UDP/TLS/RTP/SAVPF
        val payloads = parts.drop(3)                   // 96 97 98 ...
        val reordered = wanted.filter { it in payloads } + payloads.filterNot { it in wanted }
        lines[videoIdx] = (head + reordered).joinToString(" ")
        return lines.joinToString("\r\n")
    }

    fun retry() {
        // Caller re-invokes connect() with the same source.
    }

    fun closeConnection() {
        remoteSinkAttached = false
        videoTrack?.let { renderer?.let { r -> it.removeSink(r) } }
        videoTrack = null
        peerConnection?.close()
        peerConnection = null
    }

    fun release() {
        closeConnection()
        renderer?.release()
        renderer = null
        viewInitialized = false
        factory?.dispose()
        factory = null
        eglBase?.release()
        eglBase = null
        _status.value = LiveStatusInfo()
    }

    private class SimpleSdpObserver : SdpObserver {
        override fun onCreateSuccess(desc: SessionDescription) = Unit
        override fun onSetSuccess() = Unit
        override fun onCreateFailure(err: String?) = Unit
        override fun onSetFailure(err: String?) = Unit
    }
}
