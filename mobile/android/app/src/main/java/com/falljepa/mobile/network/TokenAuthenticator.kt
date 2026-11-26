package com.falljepa.mobile.network

import okhttp3.Authenticator
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.Route
import org.json.JSONObject

/**
 * Refreshes the access token when the Cloud answers 401, then replays the original request.
 *
 * Why an OkHttp [Authenticator] rather than a call site that checks expiry: the token's
 * `expires_in` is advisory and the clock on the device is not trustworthy, so the only
 * authority on whether a token still works is the server. OkHttp invokes this exactly when a
 * request is rejected, which is the correct trigger — and it retries the failed call, so no
 * screen has to know a refresh happened.
 *
 * The refresh token rotates on every use (Section 2.2), so the new pair must be stored before
 * the retry or the next refresh would present a token the server already invalidated.
 */
class TokenAuthenticator(
    private val store: TokenStore,
) : Authenticator {

    override fun authenticate(route: Route?, response: Response): Request? {
        // A 401 from the refresh endpoint itself must not be retried — that is a dead session.
        if (response.request.url.encodedPath.contains("/auth/refresh")) return null
        if (response.request.url.encodedPath.contains("/auth/login")) return null

        if (response.priorResponse?.priorResponse != null) return null

        synchronized(this) {
            // Another thread may have refreshed while this one was queued behind the lock.
            // Replaying with the already-new token is correct; refreshing again would
            // invalidate it (the server rotates on use).
            val current = store.accessToken
            val stale = response.request.header("Authorization")?.removePrefix("Bearer ")
            if (current != null && current != stale) {
                return response.request.newBuilder()
                    .header("Authorization", "Bearer $current")
                    .build()
            }
            val refresh = store.refreshToken ?: return null
            val refreshed = refreshBlocking(refresh) ?: return null
            if (refreshed is RefreshResult.Rejected) {
                store.completeRefresh(refresh, null)
                return null
            }
            val updated = refreshed as RefreshResult.Tokens
            if (!store.completeRefresh(refresh, updated.access to updated.refresh)) return null

            return response.request.newBuilder()
                .header("Authorization", "Bearer ${updated.access}")
                .build()
        }
    }

    /**
     * Synchronous by contract — [Authenticator] runs on the OkHttp thread that hit the 401,
     * so this uses a plain call rather than suspending.
     */
    private sealed interface RefreshResult {
        data object Rejected : RefreshResult
        data class Tokens(val access: String, val refresh: String) : RefreshResult
    }

    private val refreshClient = okhttp3.OkHttpClient.Builder()
        .connectTimeout(10, java.util.concurrent.TimeUnit.SECONDS)
        .readTimeout(20, java.util.concurrent.TimeUnit.SECONDS)
        .build()

    private fun refreshBlocking(refreshToken: String): RefreshResult? = try {
        val body = JSONObject().put("refresh_token", refreshToken).toString()
        val req = Request.Builder()
            .url(CloudClient.host.trimEnd('/') + "/api/v1/auth/refresh")
            .post(
                body.toRequestBody("application/json; charset=utf-8".toMediaTypeOrNull())
            )
            .build()

        refreshClient.newCall(req).execute().use { resp ->
            if (resp.code == 401 || resp.code == 403) return RefreshResult.Rejected
            if (!resp.isSuccessful) return null
            val text = resp.body?.string() ?: return null
            val data = JSONObject(text).optJSONObject("data") ?: return null
            val access = data.optString("access_token").takeIf { it.isNotBlank() } ?: return null
            val refresh = data.optString("refresh_token").takeIf { it.isNotBlank() } ?: return null
            RefreshResult.Tokens(access, refresh)
        }
    } catch (_: Exception) {
        null
    }
}

/**
 * Holds the token pair, persisted so a process death does not force a re-login.
 *
 * What this buys: the app is a monitor, and it gets killed by the system in the background
 * constantly. Without persistence every return to the app meant a login screen — which for a
 * caregiver checking on a parent is friction at exactly the wrong moment.
 *
 * Storage choice: `EncryptedSharedPreferences` rather than plain prefs, because a refresh
 * token is a long-lived credential. It is not a substitute for server-side revocation, but a
 * token sitting in cleartext on a lost phone is a real risk and this costs one dependency.
 */
object TokenStore {

    private const val FILE = "fj_tokens"
    private const val KEY_ACCESS = "access_token"
    private const val KEY_REFRESH = "refresh_token"
    private const val KEY_USER_ID = "user_id"
    private const val KEY_USER_ROLE = "role"
    private const val KEY_USER_NAME = "nickname"
    private const val KEY_RESIDENT = "resident_id"

    @Volatile var accessToken: String? = null
        private set
    @Volatile var refreshToken: String? = null
        private set
    @Volatile var user: com.falljepa.mobile.data.SessionUser? = null
        private set

    private var prefs: android.content.SharedPreferences? = null

    /** Called once from the Activity, before the first network call. */
    @Synchronized
    fun init(context: android.content.Context) {
        if (prefs != null) return
        prefs = try {
            val masterKey = androidx.security.crypto.MasterKey.Builder(context)
                .setKeyScheme(androidx.security.crypto.MasterKey.KeyScheme.AES256_GCM)
                .build()
            androidx.security.crypto.EncryptedSharedPreferences.create(
                context,
                FILE,
                masterKey,
                androidx.security.crypto.EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                androidx.security.crypto.EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
            )
        } catch (_: Exception) {
            // Keystore unavailable (some emulators, broken device keystores). Fall back to
            // plain prefs rather than losing the session entirely — a stored token is still
            // better than forcing a login on every launch.
            context.getSharedPreferences(FILE, android.content.Context.MODE_PRIVATE)
        }
        accessToken = prefs?.getString(KEY_ACCESS, null)
        refreshToken = prefs?.getString(KEY_REFRESH, null)
        val userId = prefs?.getString(KEY_USER_ID, null)
        val role = prefs?.getString(KEY_USER_ROLE, null)
        if (userId != null && role != null) {
            user = com.falljepa.mobile.data.SessionUser(userId, role,
                prefs?.getString(KEY_USER_NAME, null), prefs?.getString(KEY_RESIDENT, null))
        }
        CloudClient.accessToken = accessToken
    }

    @Synchronized
    fun save(access: String, refresh: String?, sessionUser: com.falljepa.mobile.data.SessionUser? = null) {
        accessToken = access
        if (refresh != null) refreshToken = refresh
        if (sessionUser != null) user = sessionUser
        CloudClient.accessToken = access
        prefs?.edit()?.apply {
            putString(KEY_ACCESS, access)
            refresh?.let { putString(KEY_REFRESH, it) }
            sessionUser?.let {
                putString(KEY_USER_ID, it.userId)
                putString(KEY_USER_ROLE, it.role)
                putString(KEY_USER_NAME, it.nickname)
                putString(KEY_RESIDENT, it.residentId)
            }
            apply()
        }
    }

    @Synchronized
    fun clear() {
        accessToken = null
        refreshToken = null
        user = null
        CloudClient.accessToken = null
        prefs?.edit()?.clear()?.apply()
    }

    @Synchronized
    fun completeRefresh(originalRefresh: String, updated: Pair<String, String>?): Boolean {
        if (refreshToken != originalRefresh) return false
        if (updated == null) clear() else save(updated.first, updated.second)
        return true
    }

    /** True when a session was restored from disk, so the UI can skip the login screen. */
    val hasStoredSession: Boolean get() = !accessToken.isNullOrBlank()
}
