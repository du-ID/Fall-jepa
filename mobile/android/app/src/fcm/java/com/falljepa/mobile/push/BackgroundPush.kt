package com.falljepa.mobile.push

import android.content.Context
import androidx.core.app.NotificationManagerCompat
import com.falljepa.mobile.data.FallJepaRepository
import com.falljepa.mobile.network.TokenStore
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.UUID

object BackgroundPush {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val requests = Mutex()
    private val repo = FallJepaRepository()
    @Volatile private var signingOut = false

    fun register(context: Context) {
        if (!TokenStore.hasStoredSession || !NotificationManagerCompat.from(context).areNotificationsEnabled()) return
        signingOut = false
        val app = context.applicationContext
        FirebaseMessaging.getInstance().token.addOnSuccessListener { token -> sync(app, token) }
    }

    internal fun sync(context: Context, token: String) {
        scope.launch {
            requests.withLock {
                if (!signingOut && TokenStore.hasStoredSession) repo.registerPush(installationId(context), token)
            }
        }
    }

    suspend fun unregister(context: Context) {
        signingOut = true
        requests.withLock { repo.unregisterPush(installationId(context)) }
    }

    private fun installationId(context: Context): String {
        val prefs = context.getSharedPreferences("push_registration", Context.MODE_PRIVATE)
        val existing = prefs.getString("installation_id", null)
        if (existing != null) return existing
        return UUID.randomUUID().toString().also {
            prefs.edit().putString("installation_id", it).apply()
        }
    }
}

class CloudPushService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        TokenStore.init(applicationContext)
        if (TokenStore.hasStoredSession && NotificationManagerCompat.from(this).areNotificationsEnabled()) {
            BackgroundPush.sync(applicationContext, token)
        }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        TokenStore.init(applicationContext)
        val alarmId = message.data["alarm_id"]?.takeIf { it.isNotBlank() } ?: return
        if (!TokenStore.hasStoredSession || message.data["type"] != "ALARM") return
        AlarmNotifier.showCloudAlarm(applicationContext, alarmId)
    }
}
