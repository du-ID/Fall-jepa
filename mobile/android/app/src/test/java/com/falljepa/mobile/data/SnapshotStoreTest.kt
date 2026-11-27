package com.falljepa.mobile.data

import androidx.test.core.app.ApplicationProvider
import com.falljepa.mobile.network.AlarmDto
import com.falljepa.mobile.network.ResidentDto
import com.google.common.truth.Truth.assertThat
import org.junit.After
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File

/**
 * The filesystem half of the cache, on a real Android Context via Robolectric.
 *
 * This is the code a screenshot cannot verify: whether a write survives, whether a corrupt
 * file is dropped instead of crashing startup, and whether the temp-then-rename dance leaves
 * anything behind. Those are exactly the failures that only appear on a user's phone, weeks
 * later, when the cache is the only thing standing between them and a blank screen.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SnapshotStoreTest {

    private lateinit var store: SnapshotStore
    private lateinit var dir: File

    private fun payload(alarmId: String = "a1") = SnapshotStore.Payload(
        savedAt = 1_700_000_000_000,
        residents = listOf(ResidentDto(residentId = "r1", name = "张奶奶", roomId = "B-301")),
        alarms = listOf(AlarmDto(alarmId = alarmId, state = "NEW", risk = 0.9, riskLevel = "CRITICAL")),
    )

    @Before
    fun setUp() {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        dir = ctx.filesDir
        dir.listFiles()?.forEach { it.delete() }
        store = SnapshotStore(ctx)
    }

    @After
    fun tearDown() {
        dir.listFiles()?.forEach { it.delete() }
    }

    @Test
    fun `read returns null before anything is written`() {
        assertThat(store.read()).isNull()
    }

    @Test
    fun `write then read round-trips through disk`() {
        store.write(payload("a-42"))

        val restored = store.read()

        assertThat(restored).isNotNull()
        assertThat(restored!!.alarms.single().alarmId).isEqualTo("a-42")
        assertThat(restored.residents.single().name).isEqualTo("张奶奶")
        assertThat(restored.savedAt).isEqualTo(1_700_000_000_000)
    }

    @Test
    fun `write replaces an existing snapshot`() {
        store.write(payload("first"))
        store.write(payload("second"))

        assertThat(store.read()!!.alarms.single().alarmId).isEqualTo("second")
    }

    @Test
    fun `a corrupt file is discarded rather than crashing the next launch`() {
        // The failure this guards: a half-written file from a process kill. If read() threw,
        // the app would crash on every launch until the user cleared app data.
        File(dir, "snapshot.json").writeText("{ this is not json")

        assertThat(store.read()).isNull()
        // And the bad file is gone, so the next write starts clean.
        assertThat(File(dir, "snapshot.json").exists()).isFalse()
    }

    @Test
    fun `an empty payload is treated as no cache`() {
        // A snapshot with nothing in it must not be handed to the UI as "the last known
        // state" — an empty alarm list would read as "all clear".
        store.write(SnapshotStore.Payload(savedAt = 1))

        assertThat(store.read()).isNull()
    }

    @Test
    fun `no temp file is left behind after a write`() {
        store.write(payload())

        val leftovers = dir.listFiles()?.filter { it.name.contains(".tmp") } ?: emptyList()
        assertThat(leftovers).isEmpty()
    }

    @Test
    fun `clear removes the snapshot`() {
        store.write(payload())
        assertThat(store.read()).isNotNull()

        store.clear()

        assertThat(store.read()).isNull()
    }

    @Test
    fun `a snapshot with only alarms is still returned`() {
        // A family with no camera registered yet can still have alarm history worth showing.
        store.write(
            SnapshotStore.Payload(
                savedAt = 1,
                alarms = listOf(AlarmDto(alarmId = "only", state = "NEW", risk = 0.5)),
            )
        )

        val restored = store.read()

        assertThat(restored).isNotNull()
        assertThat(restored!!.alarms.single().alarmId).isEqualTo("only")
        assertThat(restored.devices).isEmpty()
    }
}
