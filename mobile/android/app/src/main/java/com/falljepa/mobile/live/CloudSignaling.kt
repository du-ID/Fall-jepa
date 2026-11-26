package com.falljepa.mobile.live

import com.falljepa.mobile.network.CloudClient
import com.google.gson.JsonObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * Cloud-relayed signaling for WebRTC.
 *
 * The contract keeps PC/Mobile off the Edge control plane (Section 1, principle 5), so
 * SDP never goes device-to-device. Cloud relays:
 *
 *   POST /api/v1/live/offer      { sdp }        -> { sdp: answer }
 *   POST /api/v1/live/candidate  { mid, mline, candidate }   (fire and forget)
 *
 * Two modes, chosen by [Mode]:
 *   - [Mode.CloudRelay] — the contract path; works with the Mock Cloud as-is.
 *   - [Mode.DirectEdge] — for LAN demos where the Edge exposes its own WS signaling.
 */
class CloudSignaling(
    private val token: String,
    var mode: Mode = Mode.CloudRelay,
    private val signalingUrl: String? = null,
) : WebRtcClient.SignalingChannel {

    enum class Mode { CloudRelay, DirectEdge }

    /**
     * Endpoint used when [mode] is [Mode.DirectEdge]. Set this once member C's Edge
     * publishes its signaling contract; until then it stays unused.
     *
     * Expected request/response shape (agreed placeholder — change freely, it is one file):
     *   POST {edgeSignalingBase}/offer      { "sdp": "<offer>" }  -> { "sdp": "<answer>" }
     *   POST {edgeSignalingBase}/candidate  { "sdpMid", "sdpMLineIndex", "candidate" }
     */
    var edgeSignalingBase: String? = null

    private val json = "application/json".toMediaType()
    private val gson = CloudClient.gson

    override suspend fun sendOffer(sdp: String): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            when (mode) {
                Mode.CloudRelay -> {
                    val body = JsonObject().apply {
                        addProperty("sdp", sdp)
                        addProperty("session_token", token)
                    }
                    val req = Request.Builder()
                        .url(CloudClient.host.trimEnd('/') + "/api/v1/live/offer")
                        .post(gson.toJson(body).toRequestBody(json))
                        .apply { CloudClient.accessToken?.let { header("Authorization", "Bearer $it") } }
                        .build()

                    CloudClient.http.newCall(req).execute().use { resp ->
                        if (!resp.isSuccessful) error("信令失败 HTTP ${resp.code}")
                        val text = resp.body?.string() ?: error("信令无响应")
                        val root = gson.fromJson(text, JsonObject::class.java)
                        val data = root.getAsJsonObject("data") ?: root
                        data.get("sdp")?.asString ?: error("信令响应缺少 sdp")
                    }
                }

                Mode.DirectEdge -> {
                    val base = edgeSignalingBase
                        ?: error("DirectEdge 模式需要先配置 edgeSignalingBase（Edge 的信令地址）")
                    val body = JsonObject().apply {
                        addProperty("sdp", sdp)
                        addProperty("session_token", token)
                    }
                    val req = Request.Builder()
                        .url(base.trimEnd('/') + "/offer")
                        .post(gson.toJson(body).toRequestBody(json))
                        .build()

                    CloudClient.http.newCall(req).execute().use { resp ->
                        if (!resp.isSuccessful) error("Edge 信令失败 HTTP ${resp.code}")
                        val text = resp.body?.string() ?: error("Edge 信令无响应")
                        val root = gson.fromJson(text, JsonObject::class.java)
                        // Accept either a bare {sdp} or the Cloud envelope {data:{sdp}}.
                        val data = root.getAsJsonObject("data") ?: root
                        data.get("sdp")?.asString ?: error("Edge 信令响应缺少 sdp")
                    }
                }
            }
        }
    }

    override suspend fun sendCandidate(
        candidate: WebRtcClient.IceCandidatePayload,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            when (mode) {
                Mode.CloudRelay -> {
                    val body = JsonObject().apply {
                        addProperty("session_token", token)
                        addProperty("sdp_mid", candidate.sdpMid ?: "")
                        addProperty("sdp_mline_index", candidate.sdpMLineIndex)
                        addProperty("candidate", candidate.candidate)
                    }
                    val req = Request.Builder()
                        .url(CloudClient.host.trimEnd('/') + "/api/v1/live/candidate")
                        .post(gson.toJson(body).toRequestBody(json))
                        .apply { CloudClient.accessToken?.let { header("Authorization", "Bearer $it") } }
                        .build()
                    // Candidates are best-effort; a failed one is not fatal.
                    CloudClient.http.newCall(req).execute().close()
                }
                Mode.DirectEdge -> {
                    val base = edgeSignalingBase ?: return@runCatching
                    val body = JsonObject().apply {
                        addProperty("session_token", token)
                        addProperty("sdpMid", candidate.sdpMid ?: "")
                        addProperty("sdpMLineIndex", candidate.sdpMLineIndex)
                        addProperty("candidate", candidate.candidate)
                    }
                    val req = Request.Builder()
                        .url(base.trimEnd('/') + "/candidate")
                        .post(gson.toJson(body).toRequestBody(json))
                        .build()
                    CloudClient.http.newCall(req).execute().close()
                }
            }
        }
    }
}
