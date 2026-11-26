package com.falljepa.mobile.push

import android.content.Context

/** The mock build keeps socket notifications without requiring a Firebase project. */
object BackgroundPush {
    fun register(context: Context) = Unit
    suspend fun unregister(context: Context) = Unit
}
