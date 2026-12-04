package com.falljepa.mobile.network

import com.falljepa.mobile.data.*
import com.google.gson.annotations.SerializedName

/* ------------------------------------------------------------------ *
 *  Envelope — every REST response carries {success, data|error, trace_id}
 *  (Common Contract Section 8). One shape, so one error path in the app.
 * ------------------------------------------------------------------ */
data class ApiEnvelope<T>(
    @SerializedName("success") val success: Boolean = false,
    @SerializedName("data") val data: T? = null,
    @SerializedName("error") val error: ApiError? = null,
    @SerializedName("trace_id") val traceId: String? = null,
)

data class ApiError(
    @SerializedName("code") val code: String = "",
    @SerializedName("message") val message: String = "",
)

/** 后端列表统一分页包装：{items, total, page, page_size}。 */
data class PageDto<T>(
    @SerializedName("items") val items: List<T> = emptyList(),
    @SerializedName("total") val total: Int = 0,
    @SerializedName("page") val page: Int = 1,
    @SerializedName("page_size") val pageSize: Int = 0,
)

/* ------------------------------------------------------------------ *
 *  Auth (Section 2.2)
 * ------------------------------------------------------------------ */
data class LoginRequest(
    @SerializedName("username") val username: String,
    @SerializedName("password") val password: String,
)

data class RegisterByInviteRequest(
    @SerializedName("code") val code: String,
    @SerializedName("username") val username: String,
    @SerializedName("password") val password: String,
    @SerializedName("display_name") val displayName: String? = null,
    @SerializedName("email") val email: String? = null,
)

data class LoginData(
    @SerializedName("access_token") val accessToken: String,
    @SerializedName("refresh_token") val refreshToken: String,
    @SerializedName("expires_in") val expiresIn: Int,
    @SerializedName("user") val user: UserDto,
)

data class RefreshRequest(@SerializedName("refresh_token") val refreshToken: String)

data class UserDto(
    @SerializedName("user_id") val userId: String,
    @SerializedName("role") val role: String,
    @SerializedName("display_name") val nickname: String? = null,
    @SerializedName("resident_id") val residentId: String? = null,
) {
    fun toModel() = SessionUser(userId, role, nickname, residentId)
}

/* ------------------------------------------------------------------ *
 *  Resident / Device / Status (Section 3.3)
 * ------------------------------------------------------------------ */
data class ResidentDto(
    @SerializedName("resident_id") val residentId: String,
    @SerializedName("name") val name: String,
    @SerializedName("birth_year") val birthYear: Int? = null,
    @SerializedName("room_id") val roomId: String? = null,
    @SerializedName("care_level") val careLevel: String? = null,
) {
    fun toModel() = Resident(
        residentId = residentId,
        name = name,
        age = birthYear?.let { java.time.Year.now().value - it },
        room = roomId,
        careLevel = careLevel,
        deviceId = null,
    )
}

/** 设备摄像头通道（后端 devices.cameras JSON 列表，元素 schema 宽松）。 */
data class CameraDto(
    @SerializedName("camera_id") val cameraId: String? = null,
    @SerializedName("room_name") val roomName: String? = null,
    @SerializedName("name") val name: String? = null,
    @SerializedName("source_status") val sourceStatus: String? = null,
) {
    fun toModel() = Camera(
        cameraId = cameraId ?: "",
        name = name ?: roomName ?: cameraId ?: "通道",
        sourceStatus = sourceStatus,
    )
}

data class DeviceDto(
    @SerializedName("device_id") val deviceId: String,
    @SerializedName("name") val name: String,
    @SerializedName("device_status") val status: String = "OFFLINE",
    @SerializedName("model_version") val modelVersion: String? = null,
    @SerializedName("risk") val risk: Double? = null,
    @SerializedName("risk_level") val riskLevel: String? = null,
    @SerializedName("fps") val fps: Double? = null,
    @SerializedName("cpu_percent") val cpu: Double? = null,
    @SerializedName("gpu_percent") val gpu: Double? = null,
    @SerializedName("memory_percent") val memory: Double? = null,
    @SerializedName("room_name") val roomName: String? = null,
    @SerializedName("cameras") val cameras: List<CameraDto>? = null,
) {
    fun toModel() = Device(
        deviceId = deviceId,
        name = name,
        status = status,
        modelVersion = modelVersion,
        risk = risk,
        riskLevel = RiskLevel.from(riskLevel),
        fps = fps?.toInt(),
        cpu = cpu?.toInt(),
        gpu = gpu?.toInt(),
        memory = memory?.toInt(),
        cameraStatus = null,
        room = roomName,
        cameras = cameras.orEmpty().map { it.toModel() }.filter { it.cameraId.isNotBlank() },
    )
}

data class TelemetryDto(
    @SerializedName("risk") val risk: Double? = null,
    @SerializedName("risk_level") val riskLevel: String? = null,
    @SerializedName("fps") val fps: Int? = null,
    @SerializedName("cpu") val cpu: Int? = null,
    @SerializedName("gpu") val gpu: Int? = null,
    @SerializedName("memory") val memory: Int? = null,
    @SerializedName("model_version") val modelVersion: String? = null,
    @SerializedName("camera_status") val cameraStatus: String? = null,
)

data class StatusDto(
    @SerializedName("resident_id") val residentId: String? = null,
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("device_status") val deviceStatus: String = "OFFLINE",
    @SerializedName("risk") val risk: Double = 0.0,
    @SerializedName("risk_level") val riskLevel: String? = null,
    @SerializedName("model_version") val modelVersion: String? = null,
    @SerializedName("updated_at") val updatedAt: Long = System.currentTimeMillis(),
) {
    fun toModel() = LiveStatus(
        residentId, deviceId, deviceStatus, risk,
        RiskLevel.from(riskLevel), modelVersion, updatedAt,
    )
}

/* ------------------------------------------------------------------ *
 *  Alarm (Sections 2.6 / 3.4–3.6)
 * ------------------------------------------------------------------ */
data class AlarmDto(
    @SerializedName("alarm_id") val alarmId: String,
    @SerializedName("event_id") val eventId: String? = null,
    @SerializedName("resident_id") val residentId: String? = null,
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("camera_id") val cameraId: String? = null,
    @SerializedName("alarm_status") val state: String = "NEW",
    @SerializedName("risk") val risk: Double = 0.0,
    @SerializedName("risk_level") val riskLevel: String? = null,
    @SerializedName("result") val result: String? = null,
    @SerializedName("assignee_user_id") val handlerName: String? = null,
    @SerializedName("notes") val notes: String? = null,
    @SerializedName("created_at") val createdAt: Long = 0L,
    @SerializedName("updated_at") val updatedAt: Long? = null,
    @SerializedName("room_name") val roomName: String? = null,
) {
    fun toModel() = Alarm(
        alarmId = alarmId,
        eventId = eventId ?: "",
        residentId = residentId ?: "",
        deviceId = deviceId ?: "",
        cameraId = cameraId,
        state = AlarmState.from(state),
        risk = risk,
        riskLevel = RiskLevel.from(riskLevel),
        result = result,
        handlerName = handlerName,
        notes = notes,
        createdAt = createdAt,
        updatedAt = updatedAt ?: createdAt,
        room = roomName,
    )
}

data class ResolveRequest(
    @SerializedName("result") val result: String,
    @SerializedName("notes") val notes: String = "",
)

/* ------------------------------------------------------------------ *
 *  Event (Sections 2.5 / 3.7)
 * ------------------------------------------------------------------ */
data class EventDto(
    @SerializedName("event_id") val eventId: String,
    @SerializedName("resident_id") val residentId: String? = null,
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("camera_id") val cameraId: String? = null,
    @SerializedName("risk") val risk: Double = 0.0,
    @SerializedName("risk_level") val riskLevel: String? = null,
    @SerializedName("model_version") val modelVersion: String? = null,
    @SerializedName("created_at") val createdAt: Long = 0L,
    @SerializedName("video_url") val videoUrl: String? = null,
    @SerializedName("duration") val duration: Int? = null,
    @SerializedName("feedback") val feedback: FeedbackDto? = null,
    @SerializedName("alarm") val alarm: FeedbackDto? = null,
) {
    fun toModel() = FallEvent(
        eventId = eventId,
        residentId = residentId ?: "",
        deviceId = deviceId ?: "",
        cameraId = cameraId,
        risk = risk,
        riskLevel = RiskLevel.from(riskLevel),
        modelVersion = modelVersion,
        createdAt = createdAt,
        videoUrl = videoUrl,
        duration = duration,
        result = feedback?.result ?: alarm?.result,
    )
}

data class FeedbackDto(
    @SerializedName("result") val result: String? = null,
    @SerializedName("notes") val notes: String? = null,
)

/** 短期回放地址（POST /events/{id}/playback-url 返回 {url, expires_at}）。 */
data class PlaybackDto(
    @SerializedName("url") val url: String? = null,
    @SerializedName("expires_at") val expiresAt: Long? = null,
)

/* ------------------------------------------------------------------ *
 *  Live session (Section 3.9)
 * ------------------------------------------------------------------ */
/** 创建直播会话请求体：多摄像头设备按通道选流；单摄/未指定时留空。 */
data class LiveSessionRequest(
    @SerializedName("camera_id") val cameraId: String? = null,
)

data class LiveSessionDto(
    @SerializedName("token") val token: String,
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("expires_in") val expiresIn: Int = 0,
    @SerializedName("signaling_url") val signalingUrl: String? = null,
    /**
     * A directly playable feed, when the deployment provides one.
     *
     * Contract 3.9 has Cloud authorise and Edge stream peer-to-peer, so a real backend
     * leaves this null and the app goes through WebRTC. A mock or a simple deployment can
     * fill it to serve HLS/MP4, and the app renders pixels either way.
     */
    @SerializedName("hls_url") val hlsUrl: String? = null,
    /** 后端统一 MJPEG 实时预览地址（/live.mjpg?device_id&token）；M11 走此通道。 */
    @SerializedName("preview_url") val previewUrl: String? = null,
    @SerializedName("media_ready") val mediaReady: Boolean = false,
)

/** 设备近期预览会话列表项（GET /devices/{id}/live-sessions 返回 {items,total}）。 */
data class LiveSessionItemDto(
    @SerializedName("session_id") val sessionId: String,
    @SerializedName("camera_id") val cameraId: String? = null,
    @SerializedName("status") val status: String = "ENDED",
    @SerializedName("recording_url") val recordingUrl: String? = null,
    @SerializedName("recording_duration_ms") val recordingDurationMs: Int? = null,
    @SerializedName("viewer_count") val viewerCount: Int = 0,
    @SerializedName("created_at") val createdAt: Long = 0L,
) {
    fun toModel() = com.falljepa.mobile.data.LiveSessionItem(
        sessionId = sessionId,
        cameraId = cameraId,
        status = status,
        recordingUrl = recordingUrl,
        createdAt = createdAt,
        recordingDurationMs = recordingDurationMs,
        viewerCount = viewerCount,
    )
}

/** 近期预览会话列表（后端返回 {items,total}，非标准分页）。 */
data class LiveSessionsDto(
    @SerializedName("items") val items: List<LiveSessionItemDto> = emptyList(),
    @SerializedName("total") val total: Int = 0,
)

/* ------------------------------------------------------------------ *
 *  WebSocket envelope (Section 7)
 * ------------------------------------------------------------------ */
data class WsEnvelope(
    @SerializedName("protocol_version") val protocolVersion: String? = null,
    @SerializedName("message_id") val messageId: String? = null,
    @SerializedName("message_type") val messageType: String? = null,
    @SerializedName("device_id") val deviceId: String? = null,
    @SerializedName("trace_id") val traceId: String? = null,
    @SerializedName("published_at") val publishedAt: Long = 0L,
    @SerializedName("payload") val payload: com.google.gson.JsonObject? = null,
    // Cloud /ws/stream envelope is {type, data}; older mock frames use message_type/payload.
    @SerializedName("type") val type: String? = null,
    @SerializedName("data") val data: com.google.gson.JsonObject? = null,
)

/** Minimal push payload (Section 2.7) — App must fetch detail by alarm_id. */
data class PushPayload(
    @SerializedName("type") val type: String? = null,
    @SerializedName("alarm_id") val alarmId: String? = null,
    @SerializedName("resident_id") val residentId: String? = null,
)
data class PushRegistration(
    @SerializedName("token") val token: String,
    @SerializedName("provider") val provider: String = "FCM",
)
/** 推送 Token 注册（POST /push-tokens，platform ∈ ANDROID/IOS/HARMONYOS/WEB）。 */
data class PushTokenRequest(
    @SerializedName("token") val token: String,
    @SerializedName("platform") val platform: String = "ANDROID",
    @SerializedName("app_version") val appVersion: String? = null,
)

data class PushTokenDto(
    @SerializedName("token_id") val tokenId: String? = null,
)
/* ------------------------------------------------------------------ *
 *  Family bindings (GET /family/me/bindings)
 * ------------------------------------------------------------------ */
data class CareBindingDto(
    @SerializedName("relationship_id") val relationshipId: String,
    @SerializedName("resident_id") val residentId: String,
    @SerializedName("organization_id") val organizationId: String? = null,
    @SerializedName("relation") val relation: String? = null,
    @SerializedName("status") val status: String? = null,
    @SerializedName("granted_by") val grantedBy: String? = null,
    @SerializedName("created_at") val createdAt: Long = 0L,
) {
    fun toModel() = CareBinding(
        relationshipId = relationshipId,
        residentId = residentId,
        organizationId = organizationId,
        relation = relation,
        status = status ?: "ACTIVE",
        createdAt = createdAt,
    )
}

/* ------------------------------------------------------------------ *
 *  App updates / installs (M13)
 * ------------------------------------------------------------------ */
data class AppReleaseDto(
    @SerializedName("app_release_id") val appReleaseId: String? = null,
    @SerializedName("version") val version: String? = null,
    @SerializedName("build_number") val buildNumber: Int = 0,
    @SerializedName("artifact_url") val artifactUrl: String? = null,
    @SerializedName("release_notes") val releaseNotes: String? = null,
    @SerializedName("force_update") val forceUpdate: Boolean = false,
    @SerializedName("min_supported_version") val minSupportedVersion: String? = null,
)

data class AppUpdateCheckDto(
    @SerializedName("update_available") val updateAvailable: Boolean = false,
    @SerializedName("force") val force: Boolean = false,
    @SerializedName("reason") val reason: String? = null,
    @SerializedName("rollout_percent") val rolloutPercent: Int = 0,
    @SerializedName("latest") val latest: AppReleaseDto? = null,
)

data class InstallReportRequest(
    @SerializedName("install_key") val installKey: String,
    @SerializedName("platform") val platform: String = "ANDROID",
    @SerializedName("channel") val channel: String = "STABLE",
    @SerializedName("app_version") val appVersion: String,
    @SerializedName("build_number") val buildNumber: Int = 0,
    @SerializedName("os_version") val osVersion: String? = null,
    @SerializedName("device_model") val deviceModel: String? = null,
)
