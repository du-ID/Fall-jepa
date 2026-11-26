package com.falljepa.mobile.push

import android.content.Context
import androidx.core.app.NotificationManagerCompat
import com.falljepa.mobile.data.FallJepaRepository
import com.falljepa.mobile.data.Outcome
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
                if (signingOut || !TokenStore.hasStoredSession) return@withLock
                val appVersion = runCatching {
                    context.packageManager.getPackageInfo(context.packageName, 0).versionName
                }.getOrNull()
                when (val r = repo.registerPush(token, "ANDROID", appVersion)) {
                    is Outcome.Ok -> r.value?.let { saveTokenId(context, it) }
                    is Outcome.Err -> Unit
                }
            }
        }
    }

    suspend fun unregister(context: Context) {
        signingOut = true
        requests.withLock {
            savedTokenId(context)?.let { id ->
                repo.unregisterPush(id)
                clearTokenId(context)
            }
        }
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences("push_registration", Context.MODE_PRIVATE)

    private fun savedTokenId(context: Context): String? = prefs(context).getString("token_id", null)

    private fun saveTokenId(context: Context, tokenId: String) {
        prefs(context).edit().putString("token_id", tokenId).apply()
    }

    private fun clearTokenId(context: Context) {
        prefs(context).edit().remove("token_id").apply()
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
