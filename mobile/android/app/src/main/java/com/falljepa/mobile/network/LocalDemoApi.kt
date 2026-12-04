package com.falljepa.mobile.network

import android.content.Context
import android.content.SharedPreferences
import com.falljepa.mobile.data.AlarmState
import com.falljepa.mobile.data.ResolveResult
import com.falljepa.mobile.live.bundledDemoVideo
import com.google.gson.reflect.TypeToken

internal object LocalDemoApi : FallJepaApi {
    private val residents = listOf(
        ResidentDto("demo-resident-1", "张奶奶", birthYear = java.time.Year.now().value - 82, roomId = "B-301", careLevel = "HIGH"),
        ResidentDto("demo-resident-2", "李爷爷", birthYear = java.time.Year.now().value - 79, roomId = "B-302", careLevel = "MEDIUM"),
    )
    private val devices = listOf(
        DeviceDto("demo-camera-1", "客厅摄像头", status = "ONLINE", modelVersion = "演示", risk = 0.93, riskLevel = "CRITICAL", fps = 24.0),
        DeviceDto("demo-camera-2", "卧室摄像头", status = "ONLINE", modelVersion = "演示", risk = 0.05, riskLevel = "SAFE", fps = 24.0),
    )
    private val session = LoginData(
        "local-demo-session", "local-demo-refresh", 0,
        UserDto("demo-family", "FAMILY", nickname = "演示家属", residentId = residents.first().residentId),
    )
    private lateinit var prefs: SharedPreferences

    fun init(context: Context) {
        prefs = context.applicationContext.getSharedPreferences("local_demo", Context.MODE_PRIVATE)
    }

    private val lock = Any()
    private val alarmType = object : TypeToken<List<AlarmDto>>() {}.type

    private fun readAlarms(): List<AlarmDto> {
        val stored = prefs.getString("alarms", null)?.let { saved ->
            runCatching { CloudClient.gson.fromJson<List<AlarmDto>>(saved, alarmType) }.getOrNull()
        }
        if (stored != null) return stored
        val now = System.currentTimeMillis()
        val sample = listOf(
            AlarmDto(
                "demo-alarm-1", "demo-event-1", residents[0].residentId, devices[0].deviceId,
                risk = 0.93, riskLevel = "CRITICAL", createdAt = now, updatedAt = now,
            ),
            AlarmDto(
                "demo-alarm-2", "demo-event-2", residents[1].residentId, devices[1].deviceId,
                state = "RESOLVED", risk = 0.65, riskLevel = "WARNING", result = "FALSE_ALARM",
                handlerName = "演示家属", createdAt = now - 86_400_000L, updatedAt = now - 86_400_000L,
            ),
        )
        saveAlarms(sample)
        return sample
    }

    private fun saveAlarms(items: List<AlarmDto>) {
        prefs.edit().putString("alarms", CloudClient.gson.toJson(items)).apply()
    }

    private fun <T> ok(value: T) = ApiEnvelope(success = true, data = value)

    private fun <T> fail(code: String, message: String) = ApiEnvelope<T>(error = ApiError(code, message))

    override suspend fun login(body: LoginRequest): ApiEnvelope<LoginData> =
        if (body.username == "family" && body.password == "demo1234") ok(session)
        else fail("DEMO_ACCOUNT_REQUIRED", "请使用页面上的演示账号")

    override suspend fun registerByInvite(body: RegisterByInviteRequest): ApiEnvelope<LoginData> =
        fail("LOCAL_DEMO", "体验版不支持邀请码注册")

    override suspend fun refresh(body: RefreshRequest): ApiEnvelope<LoginData> = ok(session)

    override suspend fun logout(): retrofit2.Response<Unit> = retrofit2.Response.success(Unit)

    override suspend fun registerPush(body: PushTokenRequest): ApiEnvelope<PushTokenDto> = ok(PushTokenDto("demo-token"))

    override suspend fun unregisterPush(tokenId: String): ApiEnvelope<Any> = ok(Unit)

    override suspend fun residents() = ok(PageDto(items = residents))

    override suspend fun devices() = ok(PageDto(items = devices))

    override suspend fun myBindings() = ok(
        PageDto(
            items = listOf(
                CareBindingDto(
                    relationshipId = "demo-rel-1",
                    residentId = residents.first().residentId,
                    relation = "家属",
                    status = "ACTIVE",
                    createdAt = System.currentTimeMillis(),
                ),
            ),
        ),
    )

    override suspend fun device(id: String): ApiEnvelope<DeviceDto> =
        devices.firstOrNull { it.deviceId == id }?.let(::ok) ?: fail("NOT_FOUND", "没有这台演示设备")

    override suspend fun status(): ApiEnvelope<StatusDto> = ok(StatusDto(
        residentId = residents[0].residentId, deviceId = devices[0].deviceId, deviceStatus = "ONLINE",
        risk = 0.93, riskLevel = "CRITICAL", modelVersion = "演示",
    ))

    override suspend fun alarms(state: String?) = synchronized(lock) {
        ok(PageDto(items = readAlarms().filter { state == null || it.state == state }))
    }

    override suspend fun alarm(id: String): ApiEnvelope<AlarmDto> = synchronized(lock) {
        readAlarms().firstOrNull { it.alarmId == id }?.let(::ok) ?: fail("NOT_FOUND", "没有这条演示告警")
    }

    override suspend fun assign(id: String) = updateAlarm(id, setOf(AlarmState.NEW)) {
        it.copy(state = "ASSIGNED", handlerName = session.user.nickname)
    }

    override suspend fun acknowledge(id: String) = updateAlarm(id, setOf(AlarmState.ASSIGNED, AlarmState.IN_PROGRESS)) {
        it.copy(state = "ACKNOWLEDGED")
    }

    override suspend fun inProgress(id: String) = updateAlarm(id, setOf(AlarmState.ACKNOWLEDGED)) {
        it.copy(state = "IN_PROGRESS")
    }

    override suspend fun resolve(id: String, body: ResolveRequest): ApiEnvelope<AlarmDto> {
        if (ResolveResult.entries.none { it.name == body.result }) {
            return fail("INVALID_RESULT", "请选择有效的处置结果")
        }
        return updateAlarm(id, AlarmState.entries.filter { it.isOpen }.toSet()) {
            it.copy(state = "RESOLVED", result = body.result, notes = body.notes, handlerName = session.user.nickname)
        }
    }

    private fun updateAlarm(
        id: String,
        allowed: Set<AlarmState>,
        change: (AlarmDto) -> AlarmDto,
    ): ApiEnvelope<AlarmDto> = synchronized(lock) {
        val items = readAlarms()
        val current = items.firstOrNull { it.alarmId == id }
            ?: return@synchronized fail("NOT_FOUND", "没有这条演示告警")
        if (AlarmState.from(current.state) !in allowed) {
            return@synchronized fail("INVALID_ALARM_STATE", "这条演示告警的状态已更新")
        }
        val updated = change(current).copy(updatedAt = maxOf(System.currentTimeMillis(), (current.updatedAt ?: current.createdAt) + 1))
        saveAlarms(items.map { if (it.alarmId == id) updated else it })
        ok(updated)
    }

    override suspend fun events(deviceId: String?, pageSize: Int?) = synchronized(lock) {
        val items = readAlarms().map(::eventFor).let { list ->
            deviceId?.let { id -> list.filter { it.deviceId == id } } ?: list
        }
        ok(PageDto(items = items))
    }

    override suspend fun event(id: String): ApiEnvelope<EventDto> = synchronized(lock) {
        readAlarms().firstOrNull { it.eventId == id }?.let { ok(eventFor(it)) }
            ?: fail("NOT_FOUND", "没有这条演示录像")
    }

    override suspend fun eventPlaybackUrl(id: String): ApiEnvelope<PlaybackDto> = synchronized(lock) {
        readAlarms().firstOrNull { it.eventId == id }?.let { ok(PlaybackDto(url = eventFor(it).videoUrl)) }
            ?: fail("NOT_FOUND", "没有这条演示录像")
    }

    private fun eventFor(alarm: AlarmDto) = EventDto(
        eventId = checkNotNull(alarm.eventId), residentId = alarm.residentId, deviceId = alarm.deviceId,
        risk = alarm.risk, riskLevel = alarm.riskLevel, modelVersion = "演示",
        createdAt = alarm.createdAt, videoUrl = bundledDemoVideo?.url, duration = 16,
        feedback = alarm.result?.let { FeedbackDto(it, alarm.notes) },
    )

    override suspend fun checkAppUpdate(
        platform: String, version: String, buildNumber: Int, channel: String, installKey: String?,
    ): ApiEnvelope<AppUpdateCheckDto> = ok(AppUpdateCheckDto(updateAvailable = false, reason = "NO_RELEASE"))

    override suspend fun reportAppInstall(body: InstallReportRequest): ApiEnvelope<Any> = ok(Unit)

    override suspend fun liveSession(deviceId: String, body: LiveSessionRequest): ApiEnvelope<LiveSessionDto> =
        fail("LOCAL_DEMO", "手机体验版播放本机演示录像")

    override suspend fun deviceLiveSessions(id: String, limit: Int): ApiEnvelope<LiveSessionsDto> =
        ok(LiveSessionsDto())
}
