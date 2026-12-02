# Mobile 端契约对齐与编译验证指引

> 适用：`mobile/android`（Android / Kotlin + Compose，applicationId `com.falljepa.mobile`，versionName `1.0`）。
> 背景：mobile 为他人交付模块，契约**以后端为准**。本机已于 2026-11-27 安装 Android SDK（`E:\Android\Sdk`）+ emulator/AVD，`assembleDebug`/`testDebugUnitTest` 通过，并在模拟器完成端到端联调（详见第六节）。联调服务器地址以 `<server-host>` 代替，勿写死公网 IP。

## 一、已完成对齐项（M1–M14 全部完成）

| 编号 | 内容 | 主要文件 | 提交 |
|---|---|---|---|
| M1 | 列表分页包装：`ApiEnvelope<PageDto<T>>`，统一读 `data.items` | Dtos / FallJepaApi / Repository | c1a18e1 |
| M2 | 登录字段：`user.display_name→nickname`，`resident_id` 可空 | Dtos.kt | c1a18e1 |
| M5 | residents 字段：`birth_year`、`room_id` | Dtos.kt | c1a18e1 |
| M6 | devices 字段：`device_status`、扁平 `cpu/gpu/memory` | Dtos.kt | c1a18e1 |
| M8 | alarms 查询参数 `alarm_status`；字段 `alarm_status/assignee_user_id` | FallJepaApi / Dtos | c1a18e1 |
| M3 | logout 无 body、按 204 处理并清本地 | FallJepaApi / LocalDemoApi / Repository / MainViewModel | 8e5ac90 |
| M7 | 移除不存在的 `GET /status`，`status()` 由 `GET /devices` 组合 | Repository | 8e5ac90 |
| M9 | 告警处置补 `in_progress`：NEW→认领、ASSIGNED→确认、ACKNOWLEDGED→开始处理；提交处置仅 IN_PROGRESS 可用 | FallJepaApi / LocalDemoApi / Repository / MainViewModel / AlarmDetailScreen / MainActivity | 09f73ef |
| M10 | 事件回放改用 `POST /events/{id}/playback-url` 取签名地址 | Dtos / FallJepaApi / LocalDemoApi / Repository | 06af6b7 |
| M12 | WebSocket 对齐：`/api/v1/ws/stream?token=`、信封 `{type,data}`、`ALARM_CREATED/ALARM_ESCALATED` | CloudClient / Dtos / Repository | 3634931 |
| M4 | 推送 Token 对齐：`POST /push-tokens` + `DELETE /push-tokens/{token_id}`，持久化 token_id | Dtos / FallJepaApi / LocalDemoApi / Repository / BackgroundPush(fcm) | 5526a73 |
| M13 | 应用更新：`GET /app-updates/check`（公开）+ `POST /app-installs`（登录后）；新增 `AppInstallReporter` | Dtos / FallJepaApi / LocalDemoApi / Repository / AppInstallReporter / MainActivity | 4291ffd |
| M14 | 家属邀请：登录页「凭邀请码注册激活」`POST /auth/register-by-invite`，注册即登录 | Dtos / FallJepaApi / LocalDemoApi / Repository / MainViewModel / LoginScreen / MainActivity | ef53e2a |
| M11 | 实时视频统一走后端 MJPEG：`POST /devices/{id}/live-sessions` 的 `preview_url` → `VideoSource.Mjpeg`，新增 `MjpegPlayerController` 解码渲染。**原实现误用 `api/v1/live/session?device_id=` 恒 404，已修正为 `api/v1/devices/{deviceId}/live-sessions`** | Dtos / FallJepaApi / VideoSource / LiveSessionCoordinator / LivePlayerController / LiveVideoPanel / MjpegPlayerController | 5f24db9 / 47d125f |
| M15 | 告警房间显示：`AlarmDto`/`DeviceDto` 增 `room_name`（映射 `Alarm.room`/`Device.room`），列表优先 `alarm.room` 并回退设备房间，修复「未知房间」（含无 event 的 SUSTAINED_RISK） | Dtos.kt / Models.kt / AlertsScreen.kt | 2026-11-27 |
| M16 | 家属「我的绑定」：新增 `CareBindingDto` 与 `GET /family/me/bindings` 调用，`Account` 页展示当前账号绑定的住户与关系（空态提示联系管理员），离线演示返回 1 条示例绑定；补齐 M14 遗留的“查看绑定住户” | Dtos / FallJepaApi / LocalDemoApi / Models / Repository / MainViewModel / AccountScreen / DtoConversionTest | 2026-12-02 |

## 二、改动文件清单（按文件与要点）

- `network/Dtos.kt`：`PageDto`；`UserDto`（nickname/residentId）；`ResidentDto`；`DeviceDto`；`AlarmDto`（alarmStatus/assigneeUserId）；`EventDto`；`WsEnvelope`（新增 `data`，保留 `type`）；`PlaybackDto`；`PushTokenRequest`/`PushTokenDto`。
- `network/FallJepaApi.kt`：列表统一 `ApiEnvelope<PageDto<...>>`；`alarms(@Query("alarm_status"))`；新增 `in_progress`、`events/{id}/playback-url`、`push-tokens`；`logout()` 无 body。
- `network/CloudClient.kt`：`wsUrl()` → `/api/v1/ws/stream` 并按 `?token=` 附带 Access JWT（query 鉴权）。
- `network/LocalDemoApi.kt`：同步实现新增/变更接口（`inProgress`、`eventPlaybackUrl`、`logout`、`registerPush/unregisterPush`）。
- `data/FallJepaRepository.kt`：列表读 `items`；`event()` 在无 `video_url` 时调 `playbackUrl()` 填充；`logout()` 按 204；`status()` 由 devices 组合；`registerPush` 返回并保存 `token_id`；`openSocket` 读 `type/data`。
- `data/MainViewModel.kt`：新增 `startProgress()`；`signOut` 调 `repo.logout()`。
- `ui/screens/AlarmDetailScreen.kt`：操作栏按告警状态机显示，提交处置仅 `IN_PROGRESS` 可点。
- `MainActivity.kt`：`AlarmDetailScreen(onStartProgress = { vm.startProgress(...) })`。
- `push/BackgroundPush.kt`（`src/fcm` 变体）：注册上报 `platform=ANDROID`+`app_version`，持久化 `token_id`，注销用 `token_id`；`src/noFcm` 变体保持空实现。
- `data/AppInstallReporter.kt`（新增）：登录后上报安装（`install_key/os_version/device_model`）、启动检查更新；version 规范化为 `x.y.z`；`MainActivity` 登录后调 `report()`、启动调 `check()`。
- `network/Dtos.kt` 另含 `AppReleaseDto`/`AppUpdateCheckDto`/`InstallReportRequest`；`FallJepaApi`/`Repository` 另含 `checkAppUpdate`/`reportAppInstall`。
- `ui/screens/LoginScreen.kt` + `data/MainViewModel.kt`（M14）：登录页「我有邀请码」注册模式；`Repository.registerByInvite`、`vm.registerByInvite` 复用登录的 token 保存。
- `live/`（M11）：`VideoSource.Mjpeg`；`LiveSessionCoordinator.prepare` 调 `POST /devices/{id}/live-sessions` 并优先 `preview_url`；`LiveVideoPanel` 以 `Image` 渲染 MJPEG；新增 `MjpegPlayerController`（OkHttp 读 multipart、FFD8..FFD9 切帧解码）。
- `network/FallJepaApi.kt`（M11 修正）：`liveSession` 由 `@POST api/v1/live/session @Query` 改为 `@POST api/v1/devices/{deviceId}/live-sessions @Path`（否则后端 404）。

## 三、未完成项
无 —— M1–M14 已全部完成。

## 四、编译验证步骤

1. **安装 Android SDK**：用 Android Studio 首次启动安装；在 `mobile/android/local.properties` 生成 `sdk.dir=...`。
2. **打开工程**：Android Studio 打开 `mobile/android`，等待 Gradle Sync 完成。
3. **配置 `local.properties`**（参考 `mobile/android/local.properties.example`，复制为 `local.properties`）：
   - `sdk.dir=...`：Android SDK 路径（Android Studio 首次打开通常自动写入）；
   - `FJ_CLOUD_BASE=https://<server-host>:8443`（真机）或 `http://10.0.2.2:8080`（模拟器访问宿主机）。
   注意：`BuildConfig.CLOUD_BASE` 来自 **`local.properties` 的 `FJ_CLOUD_BASE`**，**不是** Gradle `-P` 参数（`build.gradle.kts` 用 `fjProps.getProperty` 读取该文件）。
4. **编译 Debug 包**（Gradle 8.9 / JDK 17 / compileSdk 34）：
   ```bash
   cd mobile/android
   gradlew.bat assembleDebug            # 产物 app/build/outputs/apk/debug/
   ```
   > 推送源集：`firebaseMessagingEnabled = file("app/google-services.json").isFile`。**默认无 `google-services.json` 走 `src/noFcm`**（`BackgroundPush` 空实现），`assembleDebug` **不编译** `src/fcm/BackgroundPush.kt`。要验证 M4 的 FCM 改动，请放入 Firebase 的 `app/google-services.json` 触发 `src/fcm` 源集。
5. **运行单元测试**（覆盖 DTO 映射与枚举解析等）：
   ```bash
   gradlew.bat testDebugUnitTest
   ```
   现有单测：`DtoConversionTest`、`EnumParsingTest`、`SnapshotStoreTest`、`SnapshotPayloadTest`、`ElapsedLabelTest`。
6. **离线演示变体**（`OFFLINE_DEMO=true`，不连后端，使用本地演示数据）：`gradlew.bat assembleDebug -PfjOfflineDemo=true`（生成 applicationId 后缀 `.preview` 的 debug 包）。

## 五、联调注意
- **明文/自签证书**：`AndroidManifest.xml` 已设 `usesCleartextTraffic="true"`；云端 8443 为**自签证书**（CN=`<server-host>`）。仓库已入库 `res/xml/network_security_config.xml`（system CA + `@raw/server_crt` trust anchor）并在 Manifest 引用；但**真实证书 `res/raw/server_crt.pem` 由 `*.pem` 忽略、不入库**——克隆仓库后需把服务器证书导出到该路径，否则 `@raw/server_crt` 缺失会编译失败；换服务器/证书时同步替换。
- **WS 鉴权**：走 `/api/v1/ws/stream?token=<AccessJWT>` 的 query 参数（浏览器/WS 不能设 Header），非 Bearer Header。
- **推送**：FCM 需自备 Firebase 工程；无 Firebase 时使用 `noFcm` 源集（`BackgroundPush` 为空实现，仅用 WS 通知）。
- **端到端账号**：后端 seed 账号（口令见 `backend/app/seed.py`）。注意 **FAMILY 角色不在 `DEVICE_READ_ROLES`**，家属 App 的 `/devices` 无权限（设备页为空/走缓存快照），实时视频需用 `orgadmin`/`care_staff` 等有设备权限的账号登录验证。

## 六、编译与端到端验证结果（2026-11-27）

### 编译/单测
- 本机 Android SDK：`E:\Android\Sdk`（cmdline-tools + platform-tools + platforms;android-34 + build-tools;34.0.0；JDK 21）；另有 emulator 37.3.10.0 + `system-images;android-34;google_apis;x86_64` + AVD `falljepa34`。
- `gradlew.bat assembleDebug` → **BUILD SUCCESSFUL**，`app/build/outputs/apk/debug/app-debug.apk`（约 48MB）。
- `gradlew.bat testDebugUnitTest` → **BUILD SUCCESSFUL**，37 个单测全部通过。
- 编译中修复：`LocalDemoApi` 的 M1/M2/M5/M6 遗留（demo 旧字段、列表未用 `PageDto` 包装、`updatedAt` 可空），并同步 3 个测试到当前契约（`alarm_status`/`room_id`/`device_status`/`cpu_percent` 等）。
- `local.properties`（`sdk.dir` + `FJ_CLOUD_BASE`）为本机文件，已 gitignore，不入库。
- 注：默认无 `google-services.json` 时走 `src/noFcm`，不编译 `src/fcm/BackgroundPush.kt`。

### 模拟器端到端（已在 emulator-5554 实测）
- 启动模拟器（WHPX 加速）→ 安装 APK → 连云端 `FJ_CLOUD_BASE=https://<server-host>:8443`。
- **自签证书信任已生效**（原报 `CertPathValidatorException`，加入 `server_crt.pem` + `network_security_config` 后消失）。
- 用 `orgadmin`（口令见 `backend/app/seed.py`）登录成功；WS 顶部显示「已连接」；设备 `Edge Room101/102/103` 在线、`Edge Room104` 离线；监护页待处理告警 22 条。
- **实时 MJPEG 已打通**：修正 `liveSession` 路径后，logcat `POST …/devices/{id}/live-sessions → 200`、`FjLive source=Mjpeg`；画面显示「LIVE / Edge Room102 / 时间戳 / 警告 48% / FALL-JEPA EDGE - SIMULATED MJPEG」，无错误提示。
- 已确认 `family`（FAMILY 角色）设备页无实时设备（无 `/devices` 权限），家属端以告警/事件为主；实时视频验证用 `orgadmin`。

### 尚需真机补充
以下项需真机（非模拟器）回归：
1. 登录 / 登出（logout 走 204，无解析异常）；
2. 告警：认领 → 确认 → 开始处理 → 提交处置；未到 `IN_PROGRESS` 时不得直接 `resolve`（否则后端 409）；
3. 事件回放：能取到并播放 `playback-url` 签名地址；
4. 实时告警：WS `/ws/stream` 收到 `{type,data}` 并弹出通知；
5. 推送：注册返回 `token_id`、注销按 `token_id` 生效（需 `google-services.json`）。