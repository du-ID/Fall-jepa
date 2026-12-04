package com.falljepa.mobile.data

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.falljepa.mobile.live.LiveSessionCoordinator
import com.falljepa.mobile.network.AlarmDto
import com.falljepa.mobile.network.DeviceDto
import com.falljepa.mobile.network.EventDto
import com.falljepa.mobile.network.ResidentDto
import com.falljepa.mobile.network.TokenStore
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

enum class AlarmAction { ASSIGN, ACKNOWLEDGE, IN_PROGRESS, RESOLVE }

/** One immutable snapshot the screens render from. */
data class UiState(
    val booting: Boolean = true,
    val user: SessionUser? = null,
    val resident: Resident? = null,
    val device: Device? = null,
    /** Every resident on the account — one for a family, several for a care home. */
    val residents: List<Resident> = emptyList(),
    /** Every registered camera, so the wall can show more than one room. */
    val devices: List<Device> = emptyList(),
    val live: LiveStatus? = null,
    val alarms: List<Alarm> = emptyList(),
    val events: List<FallEvent> = emptyList(),
    val socketConnected: Boolean = false,
    val alarmAction: AlarmAction? = null,
    val alarmActionError: String? = null,
    val alarmLookupError: Pair<String, String>? = null,
    val eventLookupError: Pair<String, String>? = null,
    val loadingEventId: String? = null,
    val error: String? = null,
    /** Playable camera source, once Cloud has authorised a live session. */
    val liveSource: com.falljepa.mobile.live.VideoSource? = null,
    val liveSourceDeviceId: String? = null,
    /** The camera channel last requested, so retry can re-open the same one. */
    val liveSourceCameraId: String? = null,
    /** Why the feed is not available, if it is not. */
    val liveError: String? = null,
    /** True once a login attempt has been made and rejected — shows the login screen. */
    val signedOut: Boolean = false,
    /** Login form is in flight; separate from [booting] so the form can show its own spinner. */
    val signingIn: Boolean = false,
    /** Message shown under the login form. */
    val loginError: String? = null,
    /** Age of the cached snapshot being shown, or null when the data is live. */
    val cacheAgeMs: Long? = null,
    /** True when every network read failed and the screen is cache-only. */
    val offline: Boolean = false,
    val alarmsLoaded: Boolean = false,
    val eventsLoaded: Boolean = false,
    val alarmsError: String? = null,
    val eventsError: String? = null,
    /** 当前账号绑定的住户（家属端“我绑定了谁”）。 */
    val bindings: List<CareBinding> = emptyList(),
    val bindingsError: String? = null,
    /** 当前设备近期预览会话（多通道各一条，含按通道的录像地址）。 */
    val deviceSessions: List<LiveSessionItem> = emptyList(),
    val deviceSessionsLoading: Boolean = false,
    val deviceSessionsError: String? = null,
    /** 当前设备最近事件录像（GET /events?device_id，含按通道回放）。 */
    val deviceEvents: List<FallEvent> = emptyList(),
    val deviceEventsLoading: Boolean = false,
    val deviceEventsError: String? = null,
) {
    val openAlarms: List<Alarm> get() = alarms.filter { it.state.isOpen }
    val recentAlarms: List<Alarm> get() = alarms.filter { !it.state.isOpen }
    val activeAlarm: Alarm? get() = openAlarms.firstOrNull()
}

class MainViewModel(
    private val repo: FallJepaRepository = FallJepaRepository(),
    /** Set by the Activity so the cache can reach the app's files dir. */
    var cache: SnapshotStore? = null,
) : ViewModel() {

    /** Resolves "watch this camera" into a playable source; see [LiveSessionCoordinator]. */
    val liveCoordinator = LiveSessionCoordinator(repo).apply {
        // WebRTC is the contract's target transport, so it is the default route. The HLS
        // fallback still wins when Cloud hands back a directly playable URL, which keeps the
        // demo working before an Edge exists.
        //
        // Endpoints are read from BuildConfig (fed by local.properties) rather than set here,
        // so this file does not need editing to point a build at another host.
        route = LiveSessionCoordinator.MediaRoute.WebRtc
    }

    /**
     * Called for every alarm that newly arrives over the socket.
     *
     * The ViewModel has no Context, and notifications need one, so the Activity installs
     * this. Kept as a plain callback rather than an event flow: a notification is a
     * fire-and-forget side effect, and replaying it after a recomposition would buzz twice.
     */
    var onAlarmArrived: ((Alarm) -> Unit)? = null

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    private var closeSocket: (() -> Unit)? = null
    private var refreshJob: Job? = null
    private var liveJob: Job? = null
    private var alarmLookupJob: Job? = null
    private var eventLookupJob: Job? = null
    private var alarmActionJob: Job? = null
    private var signOutJob: Job? = null
    private var deviceSessionsJob: Job? = null
    private var deviceEventsJob: Job? = null

    init {
        // Deliberately not booting here: the Activity injects [cache] right after the
        // ViewModel is created, and hydrating before that would show an empty screen for one
        // frame on a cold offline start. The Activity calls start() once wiring is done.
    }

    private var started = false

    /** Idempotent launch, called by the Activity after [cache] is set. */
    fun start() {
        if (started) return
        started = true
        boot()
    }

    private fun boot() {
        if (TokenStore.hasStoredSession) {
            _state.update { it.copy(user = TokenStore.user) }
            hydrateFromCache()
            afterLogin()
        } else {
            cache?.clear()
            _state.value = UiState(booting = false, signedOut = true)
        }
    }

    /** Explicit sign-in from the login form. */
    fun signIn(username: String, password: String) {
        if (_state.value.signingIn || signOutJob?.isActive == true) return
        if (username.isBlank() || password.isBlank()) {
            _state.update { it.copy(loginError = "请填写账号和密码") }
            return
        }
        viewModelScope.launch {
            _state.update { it.copy(signingIn = true, loginError = null) }
            when (val login = repo.login(username.trim(), password)) {
                is Outcome.Err -> _state.update {
                    it.copy(signingIn = false, loginError = login.message)
                }
                is Outcome.Ok -> {
                    _state.update {
                        it.copy(user = login.value, signingIn = false, signedOut = false, loginError = null)
                    }
                    afterLogin()
                }
            }
        }
    }

    /** 家属凭邀请码自助注册并登录（M14）。 */
    fun registerByInvite(code: String, username: String, password: String, displayName: String = "", email: String = "") {
        if (_state.value.signingIn || signOutJob?.isActive == true) return
        if (code.isBlank() || username.isBlank() || password.isBlank()) {
            _state.update { it.copy(loginError = "请填写邀请码、账号和密码") }
            return
        }
        viewModelScope.launch {
            _state.update { it.copy(signingIn = true, loginError = null) }
            val reg = repo.registerByInvite(code.trim(), username.trim(), password, displayName.trim().ifBlank { null }, email.trim().ifBlank { null })
            when (reg) {
                is Outcome.Err -> _state.update { it.copy(signingIn = false, loginError = reg.message) }
                is Outcome.Ok -> {
                    _state.update { it.copy(user = reg.value, signingIn = false, signedOut = false, loginError = null) }
                    afterLogin()
                }
            }
        }
    }

    /** Drop the session and return to the login form. */
    fun signOut(beforeLogout: suspend () -> Unit = {}) {
        if (signOutJob?.isActive == true) return
        refreshJob?.cancel()
        liveJob?.cancel()
        alarmLookupJob?.cancel()
        eventLookupJob?.cancel()
        alarmActionJob?.cancel()
        deviceSessionsJob?.cancel()
        deviceEventsJob?.cancel()
        closeSocket?.invoke()
        closeSocket = null

        signOutJob = viewModelScope.launch {
            _state.value = UiState(signedOut = true)
            try {
                withTimeoutOrNull(2500) { beforeLogout() }
                withTimeoutOrNull(2500) { repo.logout() }
            } finally {
                TokenStore.clear()
                cache?.clear()
                _state.value = UiState(booting = false, signedOut = true)
            }
        }
    }

    /** Everything that has to happen once a session exists. */
    private fun afterLogin() {
        refreshAll()
        connectSocket()
        _state.update { it.copy(booting = false) }
    }

    /**
     * Authorise a live session with Cloud, then hand the UI a playable source.
     * Non-fatal: a monitoring app still works for alerts and history when the feed is down.
     */
    fun prepareLiveSession(deviceId: String?, cameraId: String? = null) {
        liveJob?.cancel()
        _state.update {
            it.copy(
                liveSource = null,
                liveSourceDeviceId = deviceId,
                liveSourceCameraId = cameraId,
                liveError = null,
            )
        }
        if (deviceId.isNullOrBlank()) return
        liveJob = viewModelScope.launch {
            val label = _state.value.devices.firstOrNull { it.deviceId == deviceId }?.name ?: "监控画面"
            when (val r = liveCoordinator.prepare(deviceId, cameraId, label)) {
                is LiveSessionCoordinator.Result.Ready -> {
                    android.util.Log.i(
                        "FjLive",
                        "source=${r.source::class.simpleName}",
                    )
                    _state.update { it.copy(liveSource = r.source, liveError = null) }
                }
                is LiveSessionCoordinator.Result.Refused -> {
                    android.util.Log.w("FjLive", "refused ${r.code} ${r.message}")
                    _state.update { it.copy(liveSource = null, liveError = r.message) }
                }
            }
        }
    }

    /** 加载当前设备的近期预览会话（多通道各一条，含录像地址）。 */
    fun loadDeviceSessions(deviceId: String?) {
        if (deviceId.isNullOrBlank()) {
            _state.update { it.copy(deviceSessions = emptyList(), deviceSessionsError = null) }
            return
        }
        deviceSessionsJob?.cancel()
        _state.update { it.copy(deviceSessionsLoading = true, deviceSessionsError = null) }
        deviceSessionsJob = viewModelScope.launch {
            when (val r = repo.deviceLiveSessions(deviceId)) {
                is Outcome.Ok -> _state.update {
                    it.copy(deviceSessions = r.value, deviceSessionsLoading = false)
                }
                is Outcome.Err -> _state.update {
                    it.copy(deviceSessions = emptyList(), deviceSessionsLoading = false, deviceSessionsError = r.message)
                }
            }
        }
    }

    /** 加载当前设备的最近事件录像（含按通道回放）。 */
    fun loadDeviceEvents(deviceId: String?) {
        if (deviceId.isNullOrBlank()) {
            _state.update { it.copy(deviceEvents = emptyList(), deviceEventsError = null) }
            return
        }
        deviceEventsJob?.cancel()
        _state.update { it.copy(deviceEventsLoading = true, deviceEventsError = null) }
        deviceEventsJob = viewModelScope.launch {
            when (val r = repo.deviceEvents(deviceId)) {
                is Outcome.Ok -> _state.update {
                    it.copy(deviceEvents = r.value, deviceEventsLoading = false)
                }
                is Outcome.Err -> _state.update {
                    it.copy(deviceEvents = emptyList(), deviceEventsLoading = false, deviceEventsError = r.message)
                }
            }
        }
    }

    /**
     * Paint the last known state before touching the network.
     *
     * Called first in [boot] so a cold start on a dead network shows the alarms the caregiver
     * already knew about instead of a spinner. [UiState.cacheAgeMs] drives the "数据来自缓存"
     * strip so stale data never masquerades as live.
     */
    fun hydrateFromCache() {
        val p = cache?.read() ?: return
        val residents = p.residents.map { it.toModel() }
        val devices = p.devices.map { it.toModel() }
        _state.update {
            it.copy(
                residents = residents,
                resident = residents.firstOrNull(),
                devices = devices,
                device = devices.firstOrNull(),
                alarms = p.alarms.map { d -> d.toModel() },
                events = p.events.map { d -> d.toModel() },
                cacheAgeMs = System.currentTimeMillis() - p.savedAt,
            )
        }
    }

    /** Persist what was just fetched, so the next cold start has something to show. */
    private fun persist(residents: List<ResidentDto>?, devices: List<DeviceDto>?,
                        alarms: List<AlarmDto>?, events: List<EventDto>?) {
        val store = cache ?: return
        val prev = store.read() ?: SnapshotStore.Payload()
        store.write(
            prev.copy(
                savedAt = System.currentTimeMillis(),
                residents = residents ?: prev.residents,
                devices = devices ?: prev.devices,
                alarms = alarms ?: prev.alarms,
                events = events ?: prev.events,
            )
        )
    }

    fun refreshAll() {
        if (refreshJob?.isActive == true || _state.value.signedOut) return
        refreshJob = viewModelScope.launch {
            // Raw DTOs first so one round-trip feeds both the UI and the cache.
            var gotResidents: List<ResidentDto>? = null
            var gotDevices: List<DeviceDto>? = null
            var gotAlarms: List<AlarmDto>? = null
            var gotEvents: List<EventDto>? = null

            repo.residentDtos().let { r ->
                if (r is Outcome.Ok) {
                    gotResidents = r.value
                    val list = r.value.map { it.toModel() }
                    val keep = _state.value.resident?.residentId
                    val selected = list.firstOrNull { it.residentId == keep } ?: list.firstOrNull()
                    _state.update { it.copy(residents = list, resident = selected) }
                }
            }
            repo.deviceDtos().let { r ->
                if (r is Outcome.Ok) {
                    gotDevices = r.value
                    val list = r.value.map { it.toModel() }
                    val keep = _state.value.device?.deviceId
                    val selected = list.firstOrNull { it.deviceId == keep } ?: list.firstOrNull()
                    _state.update { it.copy(devices = list, device = selected) }
                    // pull full detail so telemetry is present before the first WS frame
                    selected?.let { d ->
                        repo.device(d.deviceId).let { full ->
                            if (full is Outcome.Ok) {
                                _state.update { st ->
                                    st.copy(
                                        device = if (st.device?.deviceId == full.value.deviceId) full.value else st.device,
                                        devices = st.devices.map {
                                            if (it.deviceId == full.value.deviceId) full.value else it
                                        },
                                    )
                                }
                            }
                        }
                    }
                }
            }
            repo.status().let { r ->
                if (r is Outcome.Ok) acceptStatus(r.value)
            }
            repo.bindings().let { r ->
                when (r) {
                    is Outcome.Ok -> _state.update { it.copy(bindings = r.value, bindingsError = null) }
                    is Outcome.Err -> _state.update { it.copy(bindingsError = r.message) }
                }
            }
            repo.alarmDtos().let { r ->
                if (r is Outcome.Ok) {
                    gotAlarms = r.value
                    _state.update { st ->
                        val alarms = (st.alarms + r.value.map { it.toModel() })
                            .groupBy { it.alarmId }.values.map { records -> records.maxBy { it.updatedAt } }
                            .sortedByDescending { it.createdAt }
                        st.copy(alarms = alarms, alarmsLoaded = true, alarmsError = null)
                    }
                } else if (r is Outcome.Err) {
                    _state.update { it.copy(alarmsError = r.message) }
                }
            }
            repo.eventDtos().let { r ->
                if (r is Outcome.Ok) {
                    gotEvents = r.value
                    _state.update { it.copy(events = r.value.map { d -> d.toModel() }, eventsLoaded = true, eventsError = null) }
                } else if (r is Outcome.Err) {
                    _state.update { it.copy(eventsError = r.message) }
                }
            }

            val anySuccess = listOf(gotResidents, gotDevices, gotAlarms, gotEvents).any { it != null }
            if (!TokenStore.hasStoredSession) {
                closeSocket?.invoke()
                closeSocket = null
                liveJob?.cancel()
                cache?.clear()
                _state.value = UiState(booting = false, signedOut = true, loginError = "登录已过期，请重新登录")
                return@launch
            }
            if (anySuccess) {
                persist(gotResidents, gotDevices, gotAlarms, gotEvents)
                // Fresh data is in; the staleness banner has nothing left to say.
                _state.update { it.copy(cacheAgeMs = null, offline = false) }
            } else {
                // Everything failed. If we have cache, say so plainly rather than showing an
                // empty screen that reads as "all clear".
                _state.update { st ->
                    st.copy(offline = true, cacheAgeMs = st.cacheAgeMs ?: 0L)
                }
            }
        }
    }

    /**
     * Switch the camera being watched.
     *
     * Re-authorises a live session because the Cloud token is per-device; reusing the old
     * source would keep showing the previous room while the header claimed the new one.
     */
    fun selectDevice(deviceId: String) {
        val dev = _state.value.devices.firstOrNull { it.deviceId == deviceId } ?: return
        if (_state.value.device?.deviceId == deviceId) return
        _state.update { st ->
            st.copy(
                device = dev,
                // Match the resident that owns this camera, when one does.
                resident = st.residents.firstOrNull { it.deviceId == deviceId } ?: st.resident,
                live = null,
            )
        }
        // The list endpoint omits telemetry, so the tile would show "v—" and a stale risk
        // until the next WS frame. Fetch the detail before re-authorising the stream.
        viewModelScope.launch {
            repo.device(deviceId).let { full ->
                if (full is Outcome.Ok) {
                    _state.update { st ->
                        st.copy(
                            device = if (st.device?.deviceId == deviceId) full.value else st.device,
                            devices = st.devices.map {
                                if (it.deviceId == full.value.deviceId) full.value else it
                            },
                        )
                    }
                }
            }
        }
    }

    private fun acceptStatus(status: LiveStatus) {
        _state.update { st ->
            val matches = status.deviceId != null && status.deviceId == st.device?.deviceId
            val singleCamera = status.deviceId == null && st.devices.size == 1
            if ((matches || singleCamera) && status.updatedAt >= (st.live?.updatedAt ?: 0L)) {
                st.copy(live = status)
            } else st
        }
    }

    /** Switch which person is being followed; their alarms and camera follow. */
    fun selectResident(residentId: String) {
        val res = _state.value.residents.firstOrNull { it.residentId == residentId } ?: return
        if (_state.value.resident?.residentId == residentId) return
        _state.update { it.copy(resident = res) }
        res.deviceId?.let { selectDevice(it) }
    }

    private fun connectSocket() {
        closeSocket?.invoke()
        closeSocket = repo.openSocket(
            onStatus = ::acceptStatus,
            onAlarm = { a ->
                viewModelScope.launch { applyIncomingAlarm(a, notify = true) }
            },
            onAlarmUpdated = { a -> viewModelScope.launch { applyIncomingAlarm(a) } },
            onPush = { push ->
                // Minimal payload (Section 2.7): the app fetches the full record.
                push.alarmId?.let { id ->
                    viewModelScope.launch {
                        repo.alarm(id).let { r ->
                            if (r is Outcome.Ok) applyIncomingAlarm(r.value, notify = true)
                        }
                    }
                }
            },
            onOpen = {
                viewModelScope.launch {
                    if (!_state.value.signedOut) {
                        _state.update { it.copy(socketConnected = true) }
                        refreshAll()
                    }
                }
            },
            onClosed = { _state.update { it.copy(socketConnected = false) } },
        )
    }

    // ---- alarm actions (Sections 3.4–3.6) ------------------------------
    fun loadAlarm(id: String) {
        alarmLookupJob?.cancel()
        _state.update { it.copy(alarmLookupError = null, alarmActionError = null) }
        alarmLookupJob = viewModelScope.launch {
            when (val r = repo.alarm(id)) {
                is Outcome.Ok -> applyIncomingAlarm(r.value)
                is Outcome.Err -> _state.update { it.copy(alarmLookupError = id to r.message) }
            }
        }
    }

    fun loadEvent(id: String) {
        eventLookupJob?.cancel()
        _state.update { it.copy(loadingEventId = id, eventLookupError = null) }
        eventLookupJob = viewModelScope.launch {
            when (val r = repo.event(id)) {
                is Outcome.Ok -> _state.update { st ->
                    val events = st.events.filterNot { it.eventId == id } + r.value
                    st.copy(events = events, loadingEventId = null)
                }
                is Outcome.Err -> _state.update { it.copy(loadingEventId = null, eventLookupError = id to r.message) }
            }
        }
    }

    private fun applyIncomingAlarm(alarm: Alarm, notify: Boolean = false) {
        val state = _state.value
        if (state.signedOut || !TokenStore.hasStoredSession) return
        val previous = state.alarms.firstOrNull { it.alarmId == alarm.alarmId }
        if (previous != null && previous.updatedAt > alarm.updatedAt) return
        _state.update {
            val alarms = it.alarms.filterNot { existing -> existing.alarmId == alarm.alarmId } + alarm
            val events = if (alarm.result == null) it.events else it.events.map { event ->
                if (event.eventId == alarm.eventId) event.copy(result = alarm.result) else event
            }
            it.copy(alarms = alarms.sortedByDescending { alarm -> alarm.createdAt }, events = events)
        }
        if (notify && previous == null && alarm.state.isOpen) onAlarmArrived?.invoke(alarm)
    }

    fun onMyWay(id: String) = mutate(id, AlarmAction.ASSIGN) { repo.assign(id) }
    fun acknowledge(id: String) = mutate(id, AlarmAction.ACKNOWLEDGE) { repo.acknowledge(id) }
    fun startProgress(id: String) = mutate(id, AlarmAction.IN_PROGRESS) { repo.inProgress(id) }
    fun resolve(id: String, result: ResolveResult, notes: String = "") =
        mutate(id, AlarmAction.RESOLVE) { repo.resolve(id, result, notes) }

    private fun mutate(id: String, action: AlarmAction, block: suspend () -> Outcome<Alarm>) {
        if (alarmActionJob?.isActive == true) return
        alarmActionJob = viewModelScope.launch {
            _state.update { it.copy(alarmAction = action, alarmActionError = null) }
            when (val r = block()) {
                is Outcome.Ok -> {
                    applyIncomingAlarm(r.value)
                    _state.update { it.copy(alarmAction = null) }
                }
                is Outcome.Err -> {
                    if (r.code == "INVALID_ALARM_STATE" || r.code == "HTTP_409") {
                        (repo.alarm(id) as? Outcome.Ok)?.let { applyIncomingAlarm(it.value) }
                    }
                    _state.update { it.copy(alarmAction = null, alarmActionError = r.message) }
                }
            }
        }
    }

    fun clearError() = _state.update { it.copy(error = null) }

    fun retry() {
        if (!TokenStore.hasStoredSession) {
            boot()
            return
        }
        refreshAll()
        if (!_state.value.socketConnected) connectSocket()
        prepareLiveSession(
            _state.value.liveSourceDeviceId ?: _state.value.device?.deviceId,
            _state.value.liveSourceCameraId,
        )
    }

    override fun onCleared() {
        closeSocket?.invoke()
        super.onCleared()
    }
}
