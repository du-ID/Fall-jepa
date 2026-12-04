package com.falljepa.mobile.data

/**
 * Domain models — field names mirror the v1.0 Common Contract exactly, so the mock and
 * the real Cloud are interchangeable without a translation layer.
 */

/** Cloud risk_level enum (Section 3.3). */
enum class RiskLevel { SAFE, WATCH, WARNING, CRITICAL, UNKNOWN;

    companion object {
        fun from(raw: String?): RiskLevel =
            entries.firstOrNull { it.name.equals(raw, ignoreCase = true) } ?: UNKNOWN
    }
}

/** Alarm state machine (Section 2.6). */
enum class AlarmState { NEW, ASSIGNED, ACKNOWLEDGED, IN_PROGRESS, RESOLVED;

    val isOpen: Boolean get() = this != RESOLVED

    companion object {
        fun from(raw: String?): AlarmState =
            entries.firstOrNull { it.name.equals(raw, ignoreCase = true) } ?: NEW
    }
}

/** Resolution enum (Section 3.6). */
enum class ResolveResult(val label: String) {
    CONFIRMED_FALL("确认跌倒"),
    NEAR_FALL("险跌未倒"),
    FALSE_ALARM("误报"),
    NO_PERSON("无人在场"),
    DEVICE_ERROR("设备故障"),
    UNKNOWN("无法判断"),
}

data class Resident(
    val residentId: String,
    val name: String,
    val age: Int? = null,
    val room: String? = null,
    val careLevel: String? = null,
    val deviceId: String? = null,
)

/** 一台 Edge 设备下的摄像头通道；多通道时可让值班/家属按通道选流。 */
data class Camera(
    val cameraId: String,
    val name: String,
    val sourceStatus: String? = null,
)

data class Device(
    val deviceId: String,
    val name: String,
    val status: String,          // ONLINE | OFFLINE
    val modelVersion: String? = null,
    val risk: Double? = null,
    val riskLevel: RiskLevel = RiskLevel.UNKNOWN,
    val fps: Int? = null,
    val cpu: Int? = null,
    val gpu: Int? = null,
    val memory: Int? = null,
    val cameraStatus: String? = null,
    val room: String? = null,
    val cameras: List<Camera> = emptyList(),
) {
    val isOnline: Boolean get() = status.equals("ONLINE", ignoreCase = true)
}

data class Alarm(
    val alarmId: String,
    val eventId: String,
    val residentId: String,
    val deviceId: String,
    val cameraId: String? = null,
    val state: AlarmState,
    val risk: Double,
    val riskLevel: RiskLevel,
    val result: String? = null,
    val handlerName: String? = null,
    val notes: String? = null,
    val createdAt: Long,
    val updatedAt: Long,
    val room: String? = null,
) {
    /** Elapsed label used by the alert list: "5分钟", "1小时25分", "1天22小时". */
    fun elapsedLabel(now: Long = System.currentTimeMillis()): String {
        val s = ((now - createdAt).coerceAtLeast(0)) / 1000
        val d = s / 86_400
        val h = (s % 86_400) / 3_600
        val m = (s % 3_600) / 60
        return when {
            d > 0 && h > 0 -> "${d}天${h}小时"
            d > 0 -> "${d}天"
            h > 0 && m > 0 -> "${h}小时${m}分"
            h > 0 -> "${h}小时"
            else -> "${m.coerceAtLeast(1)}分钟"
        }
    }

    /** Older alarms get the amber emphasis badge — same signal VC Involve uses. */
    fun isStale(now: Long = System.currentTimeMillis()): Boolean =
        (now - createdAt) > 60 * 60 * 1000L
}

data class FallEvent(
    val eventId: String,
    val residentId: String,
    val deviceId: String,
    val cameraId: String? = null,
    val risk: Double,
    val riskLevel: RiskLevel,
    val modelVersion: String? = null,
    val createdAt: Long,
    val videoUrl: String? = null,
    val duration: Int? = null,
    val result: String? = null,
)

/** Live status pushed over WebSocket (Section 3.3). */
data class LiveStatus(
    val residentId: String? = null,
    val deviceId: String? = null,
    val deviceStatus: String = "OFFLINE",
    val risk: Double = 0.0,
    val riskLevel: RiskLevel = RiskLevel.UNKNOWN,
    val modelVersion: String? = null,
    val updatedAt: Long = System.currentTimeMillis(),
)

/** 设备近期预览会话（GET /devices/{id}/live-sessions 列表项；多通道各一条）。 */
data class LiveSessionItem(
    val sessionId: String,
    val cameraId: String? = null,
    val status: String = "",
    val recordingUrl: String? = null,
    val createdAt: Long = 0L,
    val recordingDurationMs: Int? = null,
    val viewerCount: Int = 0,
)

/** 家属与住户的照护关系（GET /family/me/bindings，家属端自查“我绑定了谁”）。 */
data class CareBinding(
    val relationshipId: String,
    val residentId: String,
    val organizationId: String? = null,
    val relation: String? = null,
    val status: String = "ACTIVE",
    val createdAt: Long = 0L,
) {
    val isActive: Boolean get() = status == "ACTIVE"
}

/** Auth payload (Section 2.2). */
data class SessionUser(
    val userId: String,
    val role: String,
    val nickname: String? = null,
    val residentId: String? = null,
)
