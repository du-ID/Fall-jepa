package com.falljepa.mobile.network

import android.util.Log
import com.google.gson.Gson
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * Cloud connection. One OkHttp client serves REST and the realtime socket, so the auth
 * header and the reconnect policy live in exactly one place.
 *
 * Emulator note: 10.0.2.2 is the host machine's loopback from inside an AVD. On a real
 * device set [host] to the LAN IP of the machine running the mock Cloud.
 */
object CloudClient {

    private const val TAG = "CloudClient"

    /**
     * Cloud base URL. Defaults to the Mock Cloud on the developer's host.
     *
     * Overridden at build time from `local.properties` (`FJ_CLOUD_BASE`), so pointing a build
     * at a real backend or a colleague's machine is a config change, not a code change.
     * `10.0.2.2` is the host loopback as seen from inside an Android emulator.
     */
    var host: String = com.falljepa.mobile.BuildConfig.CLOUD_BASE

    /** Bearer token, set by the repository after login. */
    @Volatile var accessToken: String? = null

    val gson: Gson = Gson()

    val http: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val builder = chain.request().newBuilder()
                accessToken?.let { builder.header("Authorization", "Bearer $it") }
                chain.proceed(builder.build())
            }
            // On 401, refresh and replay. This is the only place that knows a token died, and
            // it retries transparently so no screen has to handle re-authentication.
            .authenticator(TokenAuthenticator(TokenStore))
            .addInterceptor(
                HttpLoggingInterceptor().apply {
                    level = HttpLoggingInterceptor.Level.BASIC
                }
            )
            .build()
    }

    val api: FallJepaApi by lazy {
        Retrofit.Builder()
            .baseUrl(host.trimEnd('/') + "/")
            .client(http)
            .addConverterFactory(GsonConverterFactory.create(gson))
            .build()
            .create(FallJepaApi::class.java)
    }

    /** ws(s):// URL derived from [host], pointed at the Cloud stream with a query token. */
    private fun wsUrl(): String {
        val base = host
            .replace("https://", "wss://")
            .replace("http://", "ws://")
            .trimEnd('/')
        val token = accessToken?.let { "?token=" + java.net.URLEncoder.encode(it, "UTF-8") } ?: ""
        return base + "/api/v1/ws/stream" + token
    }

    /**
     * Opens the realtime channel and reconnects with backoff. Emits each parsed frame.
     * Returns a closer — call it when the screen goes away.
     */
    fun openSocket(
        onFrame: (WsEnvelope) -> Unit,
        onOpen: () -> Unit = {},
        onClosed: () -> Unit = {},
    ): () -> Unit {
        val socket = AtomicReference<WebSocket?>()
        val closed = AtomicBoolean(false)
        val handler = android.os.Handler(android.os.Looper.getMainLooper())
        var attempt = 0
        val listener = object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                if (closed.get()) {
                    ws.close(1000, "client closing")
                    return
                }
                attempt = 0
                onOpen()
            }

            override fun onMessage(ws: WebSocket, text: String) {
                if (closed.get()) return
                runCatching { gson.fromJson(text, WsEnvelope::class.java) }
                    .onSuccess { onFrame(it) }
                    .onFailure { Log.w(TAG, "invalid realtime message") }
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                ws.cancel()
                reconnect(ws)
            }

            override fun onClosing(ws: WebSocket, code: Int, reason: String) {
                ws.close(1000, null)
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                reconnect(ws)
            }

            private fun reconnect(ws: WebSocket) {
                if (!socket.compareAndSet(ws, null) || closed.get()) return
                onClosed()
                attempt++
                val delayMs = (1000L * attempt).coerceAtMost(6000L)
                Log.w(TAG, "reconnecting in ${delayMs}ms")
                handler.postDelayed({
                    if (!closed.get()) socket.set(http.newWebSocket(Request.Builder().url(wsUrl()).build(), this))
                }, delayMs)
            }
        }
        socket.set(http.newWebSocket(Request.Builder().url(wsUrl()).build(), listener))
        return {
            closed.set(true)
            socket.getAndSet(null)?.close(1000, "client closing")
        }
    }
}
