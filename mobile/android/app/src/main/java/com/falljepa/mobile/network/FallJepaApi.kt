package com.falljepa.mobile.network

import retrofit2.http.*

/**
 * Cloud REST surface (Common Contract Sections 2.2, 2.5, 2.6, 3.3–3.7, 3.9).
 * Only the endpoints the Mobile client needs — nothing else.
 */
interface FallJepaApi {

    // ---- auth ----------------------------------------------------------
    @POST("api/v1/auth/login")
    suspend fun login(@Body body: LoginRequest): ApiEnvelope<LoginData>

    @POST("api/v1/auth/register-by-invite")
    suspend fun registerByInvite(@Body body: RegisterByInviteRequest): ApiEnvelope<LoginData>

    @POST("api/v1/auth/refresh")
    suspend fun refresh(@Body body: RefreshRequest): ApiEnvelope<LoginData>

    @POST("api/v1/auth/logout")
    suspend fun logout(): retrofit2.Response<Unit>

    @POST("api/v1/push-tokens")
    suspend fun registerPush(@Body body: PushTokenRequest): ApiEnvelope<PushTokenDto>

    @DELETE("api/v1/push-tokens/{tokenId}")
    suspend fun unregisterPush(@Path("tokenId") tokenId: String): ApiEnvelope<Any>

    // ---- resident / device / status -------------------------------------
    @GET("api/v1/residents")
    suspend fun residents(): ApiEnvelope<PageDto<ResidentDto>>

    @GET("api/v1/devices")
    suspend fun devices(): ApiEnvelope<PageDto<DeviceDto>>

    @GET("api/v1/devices/{id}")
    suspend fun device(@Path("id") id: String): ApiEnvelope<DeviceDto>

    @GET("api/v1/status")
    suspend fun status(): ApiEnvelope<StatusDto>

    // ---- alarms ---------------------------------------------------------
    @GET("api/v1/alarms")
    suspend fun alarms(@Query("alarm_status") state: String? = null): ApiEnvelope<PageDto<AlarmDto>>

    @GET("api/v1/alarms/{id}")
    suspend fun alarm(@Path("id") id: String): ApiEnvelope<AlarmDto>

    @POST("api/v1/alarms/{id}/assign")
    suspend fun assign(@Path("id") id: String): ApiEnvelope<AlarmDto>

    @POST("api/v1/alarms/{id}/acknowledge")
    suspend fun acknowledge(@Path("id") id: String): ApiEnvelope<AlarmDto>

    @POST("api/v1/alarms/{id}/in_progress")
    suspend fun inProgress(@Path("id") id: String): ApiEnvelope<AlarmDto>

    @POST("api/v1/alarms/{id}/resolve")
    suspend fun resolve(@Path("id") id: String, @Body body: ResolveRequest): ApiEnvelope<AlarmDto>

    // ---- events ---------------------------------------------------------
    @GET("api/v1/events")
    suspend fun events(
        @Query("device_id") deviceId: String? = null,
        @Query("page_size") pageSize: Int? = null,
    ): ApiEnvelope<PageDto<EventDto>>

    @GET("api/v1/events/{id}")
    suspend fun event(@Path("id") id: String): ApiEnvelope<EventDto>

    @POST("api/v1/events/{id}/playback-url")
    suspend fun eventPlaybackUrl(@Path("id") id: String): ApiEnvelope<PlaybackDto>

    // ---- app updates ----------------------------------------------------
    @GET("api/v1/app-updates/check")
    suspend fun checkAppUpdate(
        @Query("platform") platform: String,
        @Query("version") version: String,
        @Query("build_number") buildNumber: Int,
        @Query("channel") channel: String = "STABLE",
        @Query("install_key") installKey: String? = null,
    ): ApiEnvelope<AppUpdateCheckDto>

    @POST("api/v1/app-installs")
    suspend fun reportAppInstall(@Body body: InstallReportRequest): ApiEnvelope<Any>

    // ---- family / bindings (M16) ---------------------------------------
    @GET("api/v1/family/me/bindings")
    suspend fun myBindings(): ApiEnvelope<PageDto<CareBindingDto>>

    // ---- live video (M11) ----------------------------------------------
    @POST("api/v1/devices/{deviceId}/live-sessions")
    suspend fun liveSession(
        @Path("deviceId") deviceId: String,
        @Body body: LiveSessionRequest = LiveSessionRequest(),
    ): ApiEnvelope<LiveSessionDto>

    /** 设备近期预览会话（含按通道的录像地址，返回 {items,total}）。 */
    @GET("api/v1/devices/{id}/live-sessions")
    suspend fun deviceLiveSessions(
        @Path("id") id: String,
        @Query("limit") limit: Int = 10,
    ): ApiEnvelope<LiveSessionsDto>
}
