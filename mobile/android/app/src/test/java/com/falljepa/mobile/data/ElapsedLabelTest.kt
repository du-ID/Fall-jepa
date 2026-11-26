package com.falljepa.mobile.data

import com.google.common.truth.Truth.assertThat
import org.junit.Test

/**
 * Time labels on the alert list.
 *
 * These are asserted against fixed timestamps rather than a live clock so the suite cannot
 * flake at a boundary (a test that passes at 09:59 and fails at 10:00 is worse than no test).
 * The exact strings matter: the alert card renders them verbatim, and "1天22小时" is what
 * makes an unattended fall look as bad as it is.
 */
class ElapsedLabelTest {

    private fun alarmAgedBy(millis: Long): Alarm = Alarm(
        alarmId = "a1",
        eventId = "e1",
        residentId = "r1",
        deviceId = "d1",
        state = AlarmState.NEW,
        risk = 0.9,
        riskLevel = RiskLevel.CRITICAL,
        createdAt = 1_000_000_000_000L,
        updatedAt = 1_000_000_000_000L,
    )

    private fun labelAfter(millis: Long): String {
        val a = alarmAgedBy(millis)
        return a.elapsedLabel(now = a.createdAt + millis)
    }

    @Test
    fun `under a minute reads as one minute, never zero`() {
        // A just-arrived alarm must not say "0分钟" — zero reads as broken, not fresh.
        assertThat(labelAfter(0)).isEqualTo("1分钟")
        assertThat(labelAfter(59_000)).isEqualTo("1分钟")
    }

    @Test
    fun `minutes below an hour`() {
        assertThat(labelAfter(5 * 60_000L)).isEqualTo("5分钟")
        assertThat(labelAfter(59 * 60_000L)).isEqualTo("59分钟")
    }

    @Test
    fun `exactly one hour drops the minutes`() {
        // 60 minutes is "1小时", not "1小时0分" — a trailing zero-minute is noise.
        assertThat(labelAfter(60 * 60_000L)).isEqualTo("1小时")
    }

    @Test
    fun `hours with remainder minutes`() {
        assertThat(labelAfter(85 * 60_000L)).isEqualTo("1小时25分")
    }

    @Test
    fun `whole days drop the hours`() {
        assertThat(labelAfter(24 * 60 * 60_000L)).isEqualTo("1天")
    }

    @Test
    fun `days with remainder hours`() {
        // The case the alert card escalates to a two-line badge.
        assertThat(labelAfter(46 * 60 * 60_000L)).isEqualTo("1天22小时")
    }

    @Test
    fun `a clock that jumps backwards does not produce negative time`() {
        // Device clock corrections are real; a negative label would be a visible bug.
        val a = alarmAgedBy(0)
        assertThat(a.elapsedLabel(now = a.createdAt - 60_000L)).isEqualTo("1分钟")
    }

    @Test
    fun `stale means over an hour old`() {
        val a = alarmAgedBy(0)
        assertThat(a.isStale(now = a.createdAt + 59 * 60_000L)).isFalse()
        assertThat(a.isStale(now = a.createdAt + 61 * 60_000L)).isTrue()
    }
}
