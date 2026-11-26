package com.falljepa.mobile.network

import com.falljepa.mobile.data.AlarmState
import com.falljepa.mobile.data.RiskLevel
import com.google.common.truth.Truth.assertThat
import com.google.gson.Gson
import org.junit.Test

/**
 * DTO → model conversion, and the JSON the Cloud actually sends.
 *
 * The snake_case names in the @SerializedName annotations are the contract (v1.0, Section
 * 3.x). If one drifts, every alarm silently loses a field — Gson does not fail on an unknown
 * or missing key, it just leaves the default. So these tests parse real-shaped JSON rather
 * than building DTOs by hand: a hand-built DTO would prove nothing about the wire format.
 */
class DtoConversionTest {

    private val gson = Gson()

    @Test
    fun `alarm parses from contract JSON`() {
        val json = """
            {
              "alarm_id": "al-1",
              "event_id": "ev-1",
              "resident_id": "res-1",
              "device_id": "dev-1",
              "state": "ACKNOWLEDGED",
              "risk": 0.91,
              "risk_level": "CRITICAL",
              "result": null,
              "created_at": 1700000000000,
              "updated_at": 1700000060000
            }
        """.trimIndent()

        val m = gson.fromJson(json, AlarmDto::class.java).toModel()

        assertThat(m.alarmId).isEqualTo("al-1")
        assertThat(m.state).isEqualTo(AlarmState.ACKNOWLEDGED)
        assertThat(m.riskLevel).isEqualTo(RiskLevel.CRITICAL)
        assertThat(m.risk).isWithin(1e-9).of(0.91)
        assertThat(m.createdAt).isEqualTo(1700000000000L)
        assertThat(m.result).isNull()
    }

    @Test
    fun `alarm with null optional ids degrades to empty strings, not crashes`() {
        // The push payload is minimal by contract; a partial record must still be renderable.
        val json = """{"alarm_id":"al-2","state":"NEW","risk":0.5,"created_at":1,"updated_at":1}"""
        val m = gson.fromJson(json, AlarmDto::class.java).toModel()

        assertThat(m.eventId).isEqualTo("")
        assertThat(m.residentId).isEqualTo("")
        assertThat(m.deviceId).isEqualTo("")
        assertThat(m.riskLevel).isEqualTo(RiskLevel.UNKNOWN)
    }

    @Test
    fun `event parses from contract JSON including video url`() {
        // `result` lives inside `feedback`, not at the top level — that is the shape the
        // Cloud sends (Section 3.8), and reading it from the wrong place silently loses the
        // human verdict, leaving every handled event showing as 未判定.
        val json = """
            {
              "event_id": "ev-9",
              "resident_id": "res-1",
              "device_id": "dev-1",
              "risk": 0.72,
              "risk_level": "WARNING",
              "model_version": "1.3.0",
              "created_at": 1700000000000,
              "video_url": "http://localhost:8080/mock/videos/x.mp4",
              "duration": 15,
              "feedback": { "result": "FALSE_ALARM", "notes": "老人自己站起来了" }
            }
        """.trimIndent()

        val m = gson.fromJson(json, EventDto::class.java).toModel()

        assertThat(m.eventId).isEqualTo("ev-9")
        assertThat(m.riskLevel).isEqualTo(RiskLevel.WARNING)
        assertThat(m.modelVersion).isEqualTo("1.3.0")
        assertThat(m.videoUrl).contains("/mock/videos/x.mp4")
        assertThat(m.duration).isEqualTo(15)
        assertThat(m.result).isEqualTo("FALSE_ALARM")
    }

    @Test
    fun `event without feedback has a null result, so the row reads 未判定`() {
        val json = """{"event_id":"e","resident_id":"r","device_id":"d","risk":0.4,"risk_level":"WATCH","created_at":1}"""
        val m = gson.fromJson(json, EventDto::class.java).toModel()
        assertThat(m.result).isNull()
    }

    @Test
    fun `event without a video keeps videoUrl null so the UI can say 未保存`() {
        val json = """{"event_id":"e","resident_id":"r","device_id":"d","risk":0.3,"risk_level":"WATCH","created_at":1}"""
        val m = gson.fromJson(json, EventDto::class.java).toModel()
        assertThat(m.videoUrl).isNull()
        assertThat(m.duration).isNull()
    }

    @Test
    fun `live session parses hls_url and signaling_url`() {
        val json = """
            {
              "token": "tok",
              "device_id": "dev-1",
              "expires_in": 90,
              "signaling_url": "ws://localhost:8080/ws/live",
              "hls_url": "http://localhost:8080/mock/videos/live/index.m3u8",
              "media_ready": true
            }
        """.trimIndent()

        val dto = gson.fromJson(json, LiveSessionDto::class.java)

        assertThat(dto.token).isEqualTo("tok")
        assertThat(dto.expiresIn).isEqualTo(90)
        assertThat(dto.hlsUrl).contains("index.m3u8")
        assertThat(dto.signalingUrl).contains("/ws/live")
        assertThat(dto.mediaReady).isTrue()
    }

    @Test
    fun `live session without hls_url leaves it null so the app falls back to a route`() {
        // A real Cloud authorises and lets the Edge stream; hls_url is the mock's addition.
        val json = """{"token":"t","expires_in":90,"signaling_url":"ws://edge/live"}"""
        val dto = gson.fromJson(json, LiveSessionDto::class.java)
        assertThat(dto.hlsUrl).isNull()
        assertThat(dto.signalingUrl).isEqualTo("ws://edge/live")
    }

    @Test
    fun `resident and device keep the fields the alert card needs`() {
        val res = gson.fromJson(
            """{"resident_id":"r1","name":"张奶奶","room":"B-301","care_level":"HIGH","device_id":"d1"}""",
            ResidentDto::class.java,
        ).toModel()
        assertThat(res.name).isEqualTo("张奶奶")
        assertThat(res.room).isEqualTo("B-301")
        assertThat(res.careLevel).isEqualTo("HIGH")

        // Device telemetry is nested under `telemetry`, not flattened onto the device.
        val dev = gson.fromJson(
            """
            {
              "device_id": "d1",
              "name": "客厅摄像头",
              "status": "ONLINE",
              "telemetry": {
                "model_version": "1.3.0", "risk": 0.42, "risk_level": "WATCH",
                "fps": 25, "cpu": 42, "gpu": 61, "memory": 38, "camera_status": "OK"
              }
            }
            """.trimIndent(),
            DeviceDto::class.java,
        ).toModel()
        assertThat(dev.name).isEqualTo("客厅摄像头")
        assertThat(dev.isOnline).isTrue()
        assertThat(dev.modelVersion).isEqualTo("1.3.0")
        assertThat(dev.fps).isEqualTo(25)
        assertThat(dev.cpu).isEqualTo(42)
        assertThat(dev.riskLevel).isEqualTo(RiskLevel.WATCH)
    }
}
