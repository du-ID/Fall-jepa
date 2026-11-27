package com.falljepa.mobile.data

import com.google.common.truth.Truth.assertThat
import com.google.gson.Gson
import org.junit.Test

/**
 * The cache's serialisation contract.
 *
 * SnapshotStore itself needs a Context, so it cannot run here — but the part that actually
 * breaks is the payload round-trip: a field renamed or a type changed silently produces an
 * empty cache, which reads as "no offline support" rather than as a bug. These tests pin the
 * JSON shape.
 */
class SnapshotPayloadTest {

    private val gson = Gson()

    @Test
    fun `empty payload is recognised as empty`() {
        assertThat(SnapshotStore.Payload().isEmpty).isTrue()
    }

    @Test
    fun `a payload with only alarms still counts as data`() {
        // A family with no registered device yet can still have alarms; treating that as
        // "empty" would discard a usable cache.
        val p = SnapshotStore.Payload(
            savedAt = 1,
            alarms = listOf(com.falljepa.mobile.network.AlarmDto(alarmId = "a")),
        )
        assertThat(p.isEmpty).isFalse()
    }

    @Test
    fun `payload survives a json round trip`() {
        val original = SnapshotStore.Payload(
            savedAt = 1_700_000_000_000,
            residents = listOf(
                com.falljepa.mobile.network.ResidentDto(
                    residentId = "r1", name = "张奶奶", roomId = "B-301",
                )
            ),
            devices = listOf(
                com.falljepa.mobile.network.DeviceDto(
                    deviceId = "d1", name = "客厅摄像头", status = "ONLINE",
                )
            ),
            alarms = listOf(
                com.falljepa.mobile.network.AlarmDto(
                    alarmId = "a1", state = "NEW", risk = 0.91,
                    riskLevel = "CRITICAL", createdAt = 1_700_000_000_000,
                )
            ),
        )

        val restored = gson.fromJson(gson.toJson(original), SnapshotStore.Payload::class.java)

        assertThat(restored.savedAt).isEqualTo(original.savedAt)
        assertThat(restored.residents).hasSize(1)
        assertThat(restored.residents[0].name).isEqualTo("张奶奶")
        assertThat(restored.devices[0].status).isEqualTo("ONLINE")
        assertThat(restored.alarms[0].riskLevel).isEqualTo("CRITICAL")
    }

    @Test
    fun `a restored payload maps through the same code as a network response`() {
        // The point of caching DTOs: one mapping path, so a cached render cannot drift from
        // a live one.
        val dto = gson.fromJson(
            """{"alarm_id":"a1","alarm_status":"ACKNOWLEDGED","risk":0.72,"risk_level":"WARNING","created_at":5,"updated_at":5}""",
            com.falljepa.mobile.network.AlarmDto::class.java,
        )
        val model = dto.toModel()

        assertThat(model.state).isEqualTo(AlarmState.ACKNOWLEDGED)
        assertThat(model.riskLevel).isEqualTo(RiskLevel.WARNING)
        assertThat(model.risk).isWithin(1e-9).of(0.72)
    }

    @Test
    fun `missing keys degrade to defaults instead of throwing`() {
        // An older cache written by a previous build must not crash the app on upgrade.
        val restored = gson.fromJson("""{"savedAt":123}""", SnapshotStore.Payload::class.java)
        assertThat(restored.savedAt).isEqualTo(123)
        assertThat(restored.residents).isEmpty()
        assertThat(restored.alarms).isEmpty()
    }

    @Test
    fun `malformed json throws, which is why read must catch it`() {
        // Gson throws JsonSyntaxException rather than returning null. SnapshotStore.read()
        // wraps the parse in try/catch and deletes the file on failure — this test pins the
        // behaviour that catch exists for, so nobody "simplifies" it away later.
        val threw = try {
            gson.fromJson("{not json", SnapshotStore.Payload::class.java)
            false
        } catch (_: com.google.gson.JsonSyntaxException) {
            true
        }
        assertThat(threw).isTrue()
    }
}
