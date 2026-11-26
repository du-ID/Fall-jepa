package com.falljepa.mobile.data

import com.google.common.truth.Truth.assertThat
import org.junit.Test

/**
 * Enum parsing at the Cloud boundary.
 *
 * Every one of these enums arrives as a JSON string from a system this app does not own, so
 * the parser is the app's only defence against a value it has never seen. The rules encoded
 * here are deliberate: an unknown risk level must never read as SAFE, and an unknown alarm
 * state must never read as RESOLVED — both mistakes would hide a real fall.
 */
class EnumParsingTest {

    @Test
    fun `risk levels parse case-insensitively`() {
        assertThat(RiskLevel.from("CRITICAL")).isEqualTo(RiskLevel.CRITICAL)
        assertThat(RiskLevel.from("critical")).isEqualTo(RiskLevel.CRITICAL)
        assertThat(RiskLevel.from("WaRnInG")).isEqualTo(RiskLevel.WARNING)
    }

    @Test
    fun `unknown risk falls to UNKNOWN, never to SAFE`() {
        // The dangerous default. A future Cloud enum value must not look like safety.
        assertThat(RiskLevel.from("SEVERE")).isEqualTo(RiskLevel.UNKNOWN)
        assertThat(RiskLevel.from("")).isEqualTo(RiskLevel.UNKNOWN)
        assertThat(RiskLevel.from(null)).isEqualTo(RiskLevel.UNKNOWN)
    }

    @Test
    fun `alarm states parse case-insensitively`() {
        assertThat(AlarmState.from("ACKNOWLEDGED")).isEqualTo(AlarmState.ACKNOWLEDGED)
        assertThat(AlarmState.from("assigned")).isEqualTo(AlarmState.ASSIGNED)
    }

    @Test
    fun `unknown alarm state falls to NEW, never to RESOLVED`() {
        // Falling to RESOLVED would file an unseen alarm into the handled list, i.e. hide it.
        assertThat(AlarmState.from("ESCALATED")).isEqualTo(AlarmState.NEW)
        assertThat(AlarmState.from(null)).isEqualTo(AlarmState.NEW)
    }

    @Test
    fun `only RESOLVED closes an alarm`() {
        assertThat(AlarmState.NEW.isOpen).isTrue()
        assertThat(AlarmState.ASSIGNED.isOpen).isTrue()
        assertThat(AlarmState.ACKNOWLEDGED.isOpen).isTrue()
        assertThat(AlarmState.IN_PROGRESS.isOpen).isTrue()
        assertThat(AlarmState.RESOLVED.isOpen).isFalse()
    }

    @Test
    fun `resolve results carry the Chinese label the UI shows`() {
        assertThat(ResolveResult.CONFIRMED_FALL.label).isEqualTo("确认跌倒")
        assertThat(ResolveResult.FALSE_ALARM.label).isEqualTo("误报")
        assertThat(ResolveResult.NEAR_FALL.label).isEqualTo("险跌未倒")
        assertThat(ResolveResult.NO_PERSON.label).isEqualTo("无人在场")
        assertThat(ResolveResult.DEVICE_ERROR.label).isEqualTo("设备故障")
    }

    @Test
    fun `device online is case-insensitive and nothing else counts`() {
        fun dev(status: String) = Device(deviceId = "d", name = "cam", status = status)
        assertThat(dev("ONLINE").isOnline).isTrue()
        assertThat(dev("online").isOnline).isTrue()
        assertThat(dev("OFFLINE").isOnline).isFalse()
        assertThat(dev("").isOnline).isFalse()
    }
}
