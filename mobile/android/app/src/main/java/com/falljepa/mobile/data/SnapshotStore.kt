package com.falljepa.mobile.data

import android.content.Context
import com.falljepa.mobile.network.AlarmDto
import com.falljepa.mobile.network.DeviceDto
import com.falljepa.mobile.network.EventDto
import com.falljepa.mobile.network.ResidentDto
import com.google.gson.Gson
import java.io.File

/**
 * Last-known-good snapshot of everything the list screens render.
 *
 * Why this exists: the app is a fall monitor, and a fall is exactly the event that coincides
 * with a network fault — the router drops, the uplink blips, the caregiver walks into a lift.
 * A blank screen in that moment is worse than slightly stale data, because "no alarms" and
 * "no connection" look identical to the person holding the phone. So the last successful
 * response is kept and shown immediately on launch, with the UI saying how old it is.
 *
 * Stored as one JSON file rather than a database: the whole payload is a few dozen KB, there
 * is no querying, and a single atomic write cannot leave the cache half-updated. A Room schema
 * would be more code for strictly less reliability here.
 */
class SnapshotStore(context: Context) {

    private val file = File(context.filesDir, "snapshot.json")
    private val gson = Gson()

    /** The wire DTOs, so a cache read and a network read produce identical models. */
    data class Payload(
        val savedAt: Long = 0L,
        val residents: List<ResidentDto> = emptyList(),
        val devices: List<DeviceDto> = emptyList(),
        val alarms: List<AlarmDto> = emptyList(),
        val events: List<EventDto> = emptyList(),
    ) {
        val isEmpty: Boolean get() = residents.isEmpty() && devices.isEmpty() &&
            alarms.isEmpty() && events.isEmpty()
    }

    fun read(): Payload? = try {
        if (!file.exists()) null
        else gson.fromJson(file.readText(), Payload::class.java)
            ?.takeIf { !it.isEmpty }
    } catch (_: Exception) {
        // A corrupt cache must never block startup — it is an optimisation, not a source of
        // truth. Drop it and let the network refill.
        file.delete()
        null
    }

    fun write(payload: Payload) {
        try {
            // Write to a temp file then rename: a process death mid-write would otherwise
            // leave truncated JSON, which reads as "no cache" on the next launch.
            val tmp = File(file.parentFile, "snapshot.json.tmp")
            tmp.writeText(gson.toJson(payload))
            if (file.exists()) file.delete()
            tmp.renameTo(file)
        } catch (_: Exception) {
            // Disk full or permission denied: losing the cache is acceptable, crashing is not.
        }
    }

    fun clear() {
        file.delete()
    }
}
