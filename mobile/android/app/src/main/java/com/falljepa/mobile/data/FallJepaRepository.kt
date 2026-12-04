package com.falljepa.mobile.data

import com.falljepa.mobile.BuildConfig
import com.falljepa.mobile.network.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import retrofit2.HttpException

/** Result wrapper so the UI never touches HTTP codes or envelopes. */
sealed interface Outcome<out T> {
    data class Ok<T>(val value: T) : Outcome<T>
    data class Err(val code: String, val message: String) : Outcome<Nothing>
}

/**
 * Single source of truth for Cloud data. Every call unwraps the {success,data,error}
 * envelope and turns a failure into a typed [Outcome.Err] with the contract's error code,
 * so screens can show the product's own words rather than "network error".
 */
class FallJepaRepository {

    private val api get() = if (BuildConfig.OFFLINE_DEMO) LocalDemoApi else CloudClient.api

    private suspend fun <T> call(block: suspend () -> ApiEnvelope<T>): Outcome<T> =
        withContext(Dispatchers.IO) {
            try {
                val env = block()
                val data = env.data
                when {
                    env.success && data != null -> Outcome.Ok(data)
                    env.error != null -> Outcome.Err(env.error.code, env.error.message)
                    else -> Outcome.Err("EMPTY_RESPONSE", "服务未返回数据")
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: HttpException) {
                val error = runCatching {
                    e.response()?.errorBody()?.use { body ->
                        CloudClient.gson.fromJson(body.charStream(), ApiEnvelope::class.java).error
                    }
                }.getOrNull()
                Outcome.Err(error?.code ?: "HTTP_${e.code()}", when (e.code()) {
                    401 -> "登录信息无效或已过期，请重新登录"
                    403 -> "当前账号没有操作权限"
                    404 -> "云端找不到这条记录"
                    409 -> "此记录已被其他人更新，请查看最新状态"
                    else -> error?.message ?: "云端请求失败，请重试"
                })
            } catch (e: Exception) {
                Outcome.Err(classify(e), friendly(e))
            }
        }

    suspend fun logout(): Outcome<Unit> = withContext(Dispatchers.IO) {
        try {
            val resp = api.logout()
            if (resp.isSuccessful) Outcome.Ok(Unit)
            else Outcome.Err("HTTP_${resp.code()}", "退出登录失败")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Outcome.Err(classify(e), friendly(e))
        }
    }

    suspend fun registerPush(token: String, platform: String = "ANDROID", appVersion: String? = null): Outcome<String?> =
        call { api.registerPush(PushTokenRequest(token, platform, appVersion)) }.map { it.tokenId }

    suspend fun unregisterPush(tokenId: String): Outcome<Any> =
        call { api.unregisterPush(tokenId) }

    private fun classify(e: Exception): String = when (e) {
        is java.net.UnknownHostException -> "NO_NETWORK"
        is java.net.SocketTimeoutException -> "TIMEOUT"
        is java.net.ConnectException -> "CLOUD_UNREACHABLE"
        else -> "CLIENT_ERROR"
    }

    private fun friendly(e: Exception): String = when (e) {
        is java.net.UnknownHostException -> "无法解析服务器地址"
        is java.net.SocketTimeoutException -> "请求超时，请重试"
        is java.net.ConnectException -> "连不上云端，检查网络或服务是否启动"
        else -> e.message ?: "未知错误"
    }

    // ---- auth ----------------------------------------------------------
    suspend fun login(username: String, password: String): Outcome<SessionUser> =
        call { api.login(LoginRequest(username, password)) }.let { r ->
            when (r) {
                is Outcome.Ok -> {
                    // Keep the refresh token too — without it a 401 is unrecoverable and the
                    // user is dropped back to the login form mid-shift.
                    val user = r.value.user.toModel()
                    TokenStore.save(r.value.accessToken, r.value.refreshToken, user)
                    Outcome.Ok(user)
                }
                is Outcome.Err -> r
            }
        }

    suspend fun registerByInvite(
        code: String, username: String, password: String, displayName: String? = null, email: String? = null,
    ): Outcome<SessionUser> =
        call { api.registerByInvite(RegisterByInviteRequest(code, username, password, displayName, email)) }.let { r ->
            when (r) {
                is Outcome.Ok -> {
                    val user = r.value.user.toModel()
                    TokenStore.save(r.value.accessToken, r.value.refreshToken, user)
                    Outcome.Ok(user)
                }
                is Outcome.Err -> r
            }
        }

    // ---- reads ---------------------------------------------------------
    // 后端无 GET /status：由设备列表组合出实时状态（取第一台设备）。
    suspend fun status(): Outcome<LiveStatus> =
        call { api.devices() }.map { page ->
            val d = page.items.firstOrNull()
            LiveStatus(
                residentId = null,
                deviceId = d?.deviceId,
                deviceStatus = d?.status ?: "OFFLINE",
                risk = d?.risk ?: 0.0,
                riskLevel = RiskLevel.from(d?.riskLevel),
                modelVersion = d?.modelVersion,
                updatedAt = System.currentTimeMillis(),
            )
        }

    // Raw DTO reads, used only by the offline cache: the cache stores the wire shape so a
    // cached render and a live render go through exactly the same mapping code.

    suspend fun residentDtos(): Outcome<List<ResidentDto>> = call { api.residents() }.map { it.items }

    suspend fun deviceDtos(): Outcome<List<DeviceDto>> = call { api.devices() }.map { it.items }

    suspend fun alarmDtos(): Outcome<List<AlarmDto>> = call { api.alarms() }.map { it.items }

    suspend fun eventDtos(): Outcome<List<EventDto>> = call { api.events() }.map { it.items }

    /** 当前账号绑定的住户（GET /family/me/bindings）。 */
    suspend fun bindings(): Outcome<List<CareBinding>> =
        call { api.myBindings() }.map { page -> page.items.map { it.toModel() } }

    suspend fun residents(): Outcome<List<Resident>> =
        call { api.residents() }.map { page -> page.items.map { it.toModel() } }

    suspend fun devices(): Outcome<List<Device>> =
        call { api.devices() }.map { page -> page.items.map { it.toModel() } }

    suspend fun device(id: String): Outcome<Device> =
        call { api.device(id) }.map { it.toModel() }

    suspend fun alarms(): Outcome<List<Alarm>> =
        call { api.alarms() }.map { page -> page.items.map { it.toModel() } }

    suspend fun alarm(id: String): Outcome<Alarm> =
        call { api.alarm(id) }.map { it.toModel() }

    suspend fun events(): Outcome<List<FallEvent>> =
        call { api.events() }.map { page -> page.items.map { it.toModel() } }

    /** 某设备最近事件（GET /events?device_id，含按通道的录像回放地址）。 */
    suspend fun deviceEvents(deviceId: String, limit: Int = 10): Outcome<List<FallEvent>> =
        call { api.events(deviceId, limit) }.map { page -> page.items.map { it.toModel() } }

    suspend fun event(id: String): Outcome<FallEvent> {
        val loaded = call { api.event(id) }.map { it.toModel() }
        if (loaded !is Outcome.Ok || BuildConfig.OFFLINE_DEMO) return loaded
        val event = loaded.value
        val base = CloudClient.host.toHttpUrlOrNull()
        val direct = event.videoUrl?.let { url -> base?.resolve(url)?.toString() }
        if (direct != null) return Outcome.Ok(event.copy(videoUrl = direct))
        return when (val pl = playbackUrl(id)) {
            is Outcome.Ok -> Outcome.Ok(event.copy(videoUrl = pl.value))
            is Outcome.Err -> Outcome.Ok(event)
        }
    }

    suspend fun playbackUrl(id: String): Outcome<String?> =
        call { api.eventPlaybackUrl(id) }.map { dto ->
            val base = CloudClient.host.toHttpUrlOrNull()
            dto.url?.let { url -> base?.resolve(url)?.toString() ?: url }
        }

    // ---- app updates ---------------------------------------------------
    suspend fun checkAppUpdate(
        platform: String,
        version: String,
        buildNumber: Int,
        channel: String = "STABLE",
        installKey: String? = null,
    ): Outcome<AppUpdateCheckDto> =
        call { api.checkAppUpdate(platform, version, buildNumber, channel, installKey) }

    suspend fun reportAppInstall(body: InstallReportRequest): Outcome<Any> =
        call { api.reportAppInstall(body) }

    // ---- alarm actions -------------------------------------------------
    suspend fun assign(id: String): Outcome<Alarm> =
        call { api.assign(id) }.map { it.toModel() }

    suspend fun acknowledge(id: String): Outcome<Alarm> =
        call { api.acknowledge(id) }.map { it.toModel() }

    suspend fun inProgress(id: String): Outcome<Alarm> =
        call { api.inProgress(id) }.map { it.toModel() }

    suspend fun resolve(id: String, result: ResolveResult, notes: String = ""): Outcome<Alarm> =
        call { api.resolve(id, ResolveRequest(result.name, notes)) }.map { it.toModel() }

    suspend fun liveSession(deviceId: String, cameraId: String? = null): Outcome<LiveSessionDto> =
        call { api.liveSession(deviceId, LiveSessionRequest(cameraId)) }

    /** 设备近期预览会话（多通道各一条，含录像地址）。 */
    suspend fun deviceLiveSessions(deviceId: String, limit: Int = 10): Outcome<List<LiveSessionItem>> =
        call { api.deviceLiveSessions(deviceId, limit) }.map { page -> page.items.map { it.toModel() } }

    // ---- realtime ------------------------------------------------------
    fun openSocket(
        onStatus: (LiveStatus) -> Unit,
        onAlarm: (Alarm) -> Unit,
        onPush: (PushPayload) -> Unit,
        onAlarmUpdated: (Alarm) -> Unit = {},
        onOpen: () -> Unit = {},
        onClosed: () -> Unit = {},
    ): () -> Unit {
        if (BuildConfig.OFFLINE_DEMO) {
            onOpen()
            return {}
        }
        return CloudClient.openSocket(
            onFrame = { env ->
                val type = env.type ?: env.messageType
                val payload = env.data ?: env.payload
                when (type) {
                    "STATUS_UPDATE", "TELEMETRY_UPDATE" -> payload?.let {
                        runCatching { CloudClient.gson.fromJson(it, StatusDto::class.java) }
                            .onSuccess { dto -> onStatus(dto.toModel()) }
                    }
                    "ALARM_CREATED", "ALARM_NEW" -> payload?.let {
                        runCatching { CloudClient.gson.fromJson(it, AlarmDto::class.java) }
                            .onSuccess { dto -> onAlarm(dto.toModel()) }
                    }
                    "ALARM_UPDATED", "ALARM_ESCALATED" -> payload?.let {
                        runCatching { CloudClient.gson.fromJson(it, AlarmDto::class.java) }
                            .onSuccess { dto -> onAlarmUpdated(dto.toModel()) }
                    }
                    "PUSH" -> payload?.let {
                        runCatching { CloudClient.gson.fromJson(it, PushPayload::class.java) }
                            .onSuccess(onPush)
                    }
                }
            },
            onOpen = onOpen,
            onClosed = onClosed,
        )
    }
}

/** Small functor so the call() result can be reshaped without re-wrapping errors. */
inline fun <T, R> Outcome<T>.map(f: (T) -> R): Outcome<R> = when (this) {
    is Outcome.Ok -> Outcome.Ok(f(value))
    is Outcome.Err -> this
}
