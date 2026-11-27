# Fall-JEPA Mobile

跌倒检测平台的 Android 客户端（成员 B 交付物）。

护理员用它接收跌倒告警、查看房间实时画面、处置告警并记录结果。老人家中由边缘设备（Edge）负责推理，本 App 不参与检测，只负责"让人及时知道并响应"。

---

## 现在能做什么

| 能力 | 状态 |
|---|---|
| 登录 / Token 自动续期 / 会话持久化 | 可用 |
| 告警列表（房间号为主视觉） | 可用 |
| 告警处置（真实跌倒 / 误报 + 备注） | 可用 |
| 事件历史与回放 | 可用 |
| 设备状态页 | 可用 |
| 多老人 / 多设备切换 | 可用 |
| WebRTC 实时画面（只看不推） | 可用 |
| 离线缓存（断网冷启动显示上次数据 + 明确过期提示） | 可用 |
| 本地通知 / 全屏告警 | 可用 |
| 系统回收 App 后收到告警 | FCM 客户端已接入，需配置 Firebase 与真实 Cloud 后联调 |

## 功能验收

以 [Checklist Design](https://www.checklist.design/) 的移动端登录、底栏导航、应用内通知、表单提交、筛选和无障碍清单为验收依据。

- 登录使用可见字段标签、密码显隐与系统自动填充。错误在表单内反馈，重新打开 App 时恢复已登录会话。退出后清理本机会话和缓存。
- 告警的认领、确认和处置各自调用对应接口。提交时防止重复点击，失败后保留处置内容，成功后显示处理结果。通知从冷启动和热启动都进入对应告警。
- 在线且告警已加载时显示空状态。断网时显示「告警状态未知」，支持重连。历史支持按监护对象和录像筛选，并可清空筛选。
- 回放打开事件时重新读取详情与录像，支持暂停和拖动。查看现场时核对云端返回的设备 ID，避免将其他房间的画面标给当前告警。
- 底栏各入口支持选中语义和触感反馈，告警角标显示未处置数。通知可先阅读用途说明，再开启权限，之后可从「我的」进入系统通知设置。

### 后台告警联调

在 Android 模块的 `app/` 放入对应 `com.falljepa.mobile` 的 `google-services.json` 再构建，编译时会启用 Firebase Messaging。登录且系统允许通知后，App 通过 `PUT /api/v1/push/registrations/{installationId}` 提交 `provider` 和 `token`，退出时通过 `DELETE` 解绑。Mock Cloud 已提供对应接口供本地联调。

真实 Cloud 需要实现注册/解绑，并在高风险告警时发送高优先级 FCM 数据消息，字段为 `type=ALARM`、`alarm_id`、`resident_id`。点击通知后 App 按告警 ID 请求详情。联调验收应覆盖系统回收进程后的通知送达、点击跳转以及同一告警经 WebSocket 和 FCM 两种途径到达。 [Firebase Android 收件说明](https://firebase.google.com/docs/cloud-messaging/android/receive-messages)

Mock 中的 `ALARM_UPDATED` 实时帧及实时会话的 `device_id` 查询参数需要与成员 A 确认后用于真实 Cloud。

---

## 快速开始

### 前置

- JDK 21（本项目在 `G:\AndroidDev\jdk`）
- Android SDK，platform 34 + build-tools 34.0.0
- Gradle 8.9（用 `gradlew.bat`，无需另装）
- Node.js 20+（跑 Mock Cloud）

环境变量（Windows，用户级）：

```
JAVA_HOME=G:\AndroidDev\jdk
ANDROID_SDK_ROOT=G:\AndroidDev\sdk
ANDROID_HOME=G:\AndroidDev\sdk
GRADLE_USER_HOME=G:\AndroidDev\gradle
```

### 1. 启动 Mock Cloud

```bash
cd D:/桌面/Fall-JEPA-MockCloud
npm start
```

验证：`curl http://localhost:8080/health` 应返回 200。

演示账号：`family`（演示口令见 `mobile/mockcloud/src/server.js` 与 `LocalDemoApi.kt`）

### 2. 启动模拟 Edge（可选，用于实时画面）

```bash
cd D:/桌面/Fall-JEPA-MockCloud
python tools/edge_webrtc.py
```

监听 `8090`，`POST /offer` 返回 WebRTC answer。

### 3. 编译并安装

```bash
cd G:/AndroidDev/FallJepaMobile
./gradlew.bat assembleDebug
```

产物：`app/build/outputs/apk/debug/app-debug.apk`

安装到 MuMu 模拟器：把 APK 拖进 MuMu 窗口。

### 4. 配置地址

`local.properties`（不提交到 git）：

```properties
FJ_CLOUD_BASE=http://10.0.2.2:8080
FJ_EDGE_SIGNALING_BASE=http://10.0.2.2:8090
FJ_MEDIA_URL_TEMPLATE=rtsp://10.0.2.2:8554/live/{device}
```

`10.0.2.2` 是模拟器内访问宿主机的地址。真机改用局域网 IP，如 `http://192.168.1.20:8080`。

改完需重新编译（值在编译期注入 `BuildConfig`）。

---

## 项目结构

```
app/src/main/java/com/falljepa/mobile/
├── MainActivity.kt              入口 + 导航
├── data/
│   ├── MainViewModel.kt         状态管理（423 行，最胖的文件）
│   ├── Models.kt                数据模型、elapsedLabel()、风险映射
│   ├── FallJepaRepository.kt    REST + WebSocket
│   └── SnapshotStore.kt         离线缓存（原子写 + 损坏恢复）
├── network/
│   ├── CloudClient.kt           OkHttp + 地址配置
│   ├── TokenAuthenticator.kt    TokenStore + 401 自动刷新
│   └── Dtos.kt                  契约 DTO 映射
├── live/
│   ├── LiveSessionCoordinator.kt  路由选择（WebRTC / HLS / RTSP）
│   ├── WebRtcClient.kt          libwebrtc 封装
│   ├── CloudSignaling.kt        信令（Cloud 中继 / 直连 Edge）
│   └── LiveVideoPanel.kt        渲染切换
├── push/AlarmNotifier.kt        通知 + 全屏 Intent
└── ui/
    ├── theme/Colors.kt          设计 token
    ├── components/Common.kt     通用组件（AlertCard 等）
    └── screens/                 6 个界面
```

测试在 `app/src/test/`，37 个用例。

---

## 设计决策

**为什么 `SnapshotStore` 用单个 JSON 而不是 Room。** 数据量小（2 老人 / 2 设备 / 几十条告警），整个快照一次读写就够。Room 会引入 schema 迁移负担，而这个缓存随时可以从网络重建——它只值一次 `writeText`。用临时文件 + rename 保证原子性，读失败就删掉当无缓存，避免半写文件让 App 每次启动都崩。

**为什么 401 处理放在 OkHttp 拦截器而不是调用点。** 401 是"token 过期"唯一可靠的信号。在每个请求处判断既啰嗦又会漏。拦截器能统一捕获、刷新、重放，且刷新请求本身用独立 client 避免递归。

**为什么风险值优先用 WebSocket 实时值而不是 REST 快照。** 列表接口不返回 telemetry，REST 拿到的是旧值。两处显示同一个风险值时必须同源，否则用户会看到设备条 1% 而监控区 87%。

**为什么告警卡片最大字号是房间号。** 护理员的工作是"去哪个房间"，不是"有多危险"。风险等级用 chip 表达，房间号用最大字号——这是从 VC Involve 等成熟 App 逆向得出的层级。

**为什么 WebRTC 用 RECV_ONLY。** 护理员只需要看，不需要推。发流会浪费上行带宽并带来隐私问题。

---

## 测试

```bash
./gradlew.bat testDebugUnitTest
```

37 个用例，覆盖：

- `ElapsedLabelTest` (8) — 时间标签（<1h 纯文字、>1h 琥珀、>1d 两行）
- `EnumParsingTest` (7) — 枚举解析与默认值
- `DtoConversionTest` (8) — 契约 DTO 映射（`feedback.result`、`telemetry.model_version`）
- `SnapshotStoreTest` (8) — 文件 I/O、原子写、损坏恢复（Robolectric）
- `SnapshotPayloadTest` (6) — 快照有效性判断

不测 UI 层——那部分靠真机截图验证，比 Compose 测试更快也更接近实际。

---

## 已知限制

按严重程度排：

**1. 后台推送待真实 Cloud 联调**

交接包没有 Firebase 配置。普通调试包使用 WebSocket + 本地通知，FCM 配置和压测步骤见「后台告警联调」。

**2. 视频是合成信号（严重）**

实时画面来自 `tools/edge_webrtc.py` 生成的测试图，不是真实摄像头。演示时画面会明显不像真实房间。App 内标注「模拟信号」以免误解。

修复需要成员 C 的 Edge，或一段真实房间视频。

**3. 未与真 Edge 联调（严重）**

WebRTC 只连过 Mock Edge。`DirectEdge` 的信令格式（`POST {base}/offer`、`POST {base}/candidate`）是占位约定，成员 C 的实现可能不同。

**4. 无崩溃上报**

release 版崩溃拿不到堆栈。需接 Crashlytics 或自建上报。

**5. 无国际化**

硬编码中文，0 个 `values-*` 目录。

**6. 无障碍不完整**

3 处 `contentDescription = null`，读屏软件读不出。

---

## 模拟器踩坑

**MuMu 的 adb 经常 offline，根因是 `ro.adb.secure=1` 且 `/data/misc/adb/adb_keys` 为空。** 删过 `~/.android/adbkey` 之后，新 key 永远不被接受，`adb connect` 显示 offline 但端口是通的。

绕过方式：MuMu 自带 `mumu-cli sh`，以 root 身份直接执行命令，完全替代 adb。

```bash
cd "G:/Program Files/Netease/MuMu/nx_main"

# 执行 shell
./mumu-cli.exe sh --vmindex 0 --cmd "pm list packages | grep falljepa"

# 启动 App
./mumu-cli.exe sh --vmindex 0 --cmd "am start -n com.falljepa.mobile/.MainActivity"

# 截图（导出需 base64）
./mumu-cli.exe sh --vmindex 0 --cmd "screencap -p /sdcard/x.png"
./mumu-cli.exe sh --vmindex 0 --cmd "base64 /sdcard/x.png" | tr -d '\r\n' | base64 -d > x.png
```

装 APK：MuMu 没有共享目录也不通 `10.0.2.2`，只能把 APK 拖进窗口。

**官方 Android emulator 在本机不可用**：qemu 子进程在分配 guest 内存前静默挂起，日志停在 `CPU Acceleration: working`。已排除 AVD、分区、Wipe Data、qemu 直启、旧版 emulator、WSL2、磁盘 I/O。判断为 Win11 Build 26200 + WHPX + emulator 37.x 环境级冲突。MuMu 用自有虚拟化方案，绕过该问题。

---

## 发布签名

keystore 在项目外：`G:\AndroidDev\keystore\falljepa-release.jks`

`local.properties` 提供：

```properties
FJ_STORE_FILE=G:/AndroidDev/keystore/falljepa-release.jks
FJ_STORE_PASSWORD=<见线下交付>
FJ_KEY_ALIAS=falljepa
FJ_KEY_PASSWORD=<见线下交付>
```

`*.jks`、`local.properties` 已在 `.gitignore` 中。**密码不要写进任何提交的文件。**

```bash
./gradlew.bat assembleRelease
```

产物：`app/build/outputs/apk/release/app-release.apk`（27MB，R8 压缩 + 资源裁剪）

---

## 接口契约

Mock Cloud 端点（与团队 Common Contract 一致）：

| 用途 | 端点 |
|---|---|
| 登录 | `POST /api/v1/auth/login` |
| 刷新 | `POST /api/v1/auth/refresh` |
| 登出 | `POST /api/v1/auth/logout` |
| 老人列表 | `GET /api/v1/residents` |
| 设备列表 | `GET /api/v1/devices` |
| 设备详情（含 telemetry） | `GET /api/v1/devices/:id` |
| 状态 | `GET /api/v1/status` |
| 事件 | `GET /api/v1/events` |
| 告警 | `GET /api/v1/alarms` |
| 认领 | `POST /api/v1/alarms/:id/assign` |
| 确认 | `POST /api/v1/alarms/:id/acknowledge` |
| 处置 | `POST /api/v1/alarms/:id/resolve` |
| 直播会话 | `POST /api/v1/live/session` |
| SDP 交换 | `POST /api/v1/live/offer` |
| ICE | `POST /api/v1/live/candidate` |

WebSocket：`ws://localhost:8080/ws`，消息类型 `STATUS_UPDATE`、`TELEMETRY_UPDATE`、`ALARM_NEW`、`PUSH`。

注意：`GET /devices` **不返回 telemetry**，详情接口才返回。切换设备后必须补拉详情，否则版本号和风险值是旧的。
