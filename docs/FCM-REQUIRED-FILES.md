# 真机 FCM 推送所需文件清单

> 目的：接入真实 FCM（Firebase Cloud Messaging）让 Android 真机在后台/锁屏收到告警推送。
> 现状：当前**未启用**——缺 `google-services.json`（客户端走 `src/noFcm`）且后端 push provider 为 mock。服务器地址用 `<server-host>`，口令见 `backend/app/seed.py`。

> **决策（2026-11-29）：采用方案 A** —— 获取不到 Firebase，保持 `PUSH_PROVIDER=mock` + 客户端 `src/noFcm`，演示依赖 **App 内 WebSocket 实时弹窗**（`/api/v1/ws/stream`，顶部「已连接」），**暂不接真实 FCM**。本清单保留，供以后若拿到 Firebase 时按步骤接入。

> **复核（2026-12-02）：维持 WebSocket 方案，标准 FCM 在当前部署不可用（网络层硬约束）**。代码侧已 100% 就绪：后端 `push_provider._send_fcm()`、客户端 `src/fcm/BackgroundPush.kt`（取 token → `POST /push-tokens`）、`build.gradle.kts` 检测 `app/google-services.json` 自动启用 `src/fcm`、`MainActivity` 登录后自动注册。但**服务器**实测：`https://www.baidu.com` = 200/0.17s，而 `https://oauth2.googleapis.com` 与 `https://fcm.googleapis.com` 的 443 均超时（`000`，12s，强制 IPv4 亦然；`fcm.googleapis.com` 仅解析到 IPv6 而服务器无 v6）。即**手机能取 token，服务端发不出 FCM**。启用真 FCM 必须先解决"服务器→Google"出网：境外代理（后端加 `HTTPS_PROXY` 即可）或改用国内推送通道（小米/华为）；否则保持 App 内 WebSocket 前台弹窗。

## 零、当前核查状态（2026-11-27，两路独立查询结论一致 + 服务器实测）
| 项 | 状态 | 说明 |
|---|---|---|
| 手机端 `google-services.json` | **未找到** | 需 Firebase 项目管理员下载包名 `com.falljepa.mobile` 的配置 |
| Firebase 服务账号私钥 JSON | **未配置** | 服务器 `.env.docker` 中 `FCM_PROJECT_ID/CLIENT_EMAIL/PRIVATE_KEY` 均缺失（grep 计数 0） |
| 服务器 `backend/.env.docker` 的 `PUSH_PROVIDER` | **mock**（已实测） | 容器 env 亦为 `mock`，未切 `fcm` |
| Firebase 启用 Cloud Messaging | **未核实** | 需在 Firebase 控制台确认 |
| Android 通知权限 | **已有** | 代码含权限声明 + 登录后授权引导 |

## 一、客户端（Android App）必需
1. **`google-services.json`**
   - 来源：Firebase 控制台 → 项目 → 添加 **Android** 应用（包名 **`com.falljepa.mobile`**）→ 下载。
   - 放置：`mobile/android/app/google-services.json`（该文件已被 `.gitignore` 排除，不入库）。
   - 作用：`app/build.gradle.kts` 检测到该文件后启用 **`src/fcm`** 源集并应用 `com.google.gms.google-services` 插件；`BackgroundPush.kt` 取得 FCM token 后调用 `POST /api/v1/push-tokens`（`token/platform=ANDROID/app_version`）上报。**没有它则自动走 `src/noFcm`（空实现，无系统通知）**。

## 二、服务端（后端）必需
2. **Firebase 服务账号私钥 JSON**
   - 来源：Firebase 控制台 → 项目设置 → **服务账号** → 生成新私钥（下载 JSON）。
   - 用途：从中提取 `project_id`、`client_email`、`private_key`，仅用于配置后端环境变量（**不要提交进仓库/不要回显**）。
3. **后端环境变量**（写在服务器 `backend/.env.docker`，不入库）：
   ```
   PUSH_PROVIDER=fcm
   FCM_PROJECT_ID=<服务账号 project_id>
   FCM_CLIENT_EMAIL=<服务账号 client_email>
   FCM_PRIVATE_KEY=<服务账号 private_key（含 BEGIN PRIVATE KEY 多行，注意换行转义）>
   # FCM_AUTH_URL / FCM_SCOPE 有默认值，一般无需改
   ```
   - 作用：`backend/app/push_provider.py` 的 `_send_fcm()` 用服务账号换取 OAuth access_token（缓存 1 小时），向 FCM v1 发送告警通知；
   - 改 env 后需**重启 backend 容器**生效。

## 三、其他前提
4. Firebase 项目需启用 **Cloud Messaging**（FCM）。
5. App 需有系统通知权限（Android 13+ `POST_NOTIFICATIONS`，App 登录后已有通知引导页）。

## 四、提供后我方要做的事
1. 把 `google-services.json` 放到 `mobile/android/app/` → `assembleDebug`（自动启用 `src/fcm`）→ 装真机；
2. App 登录后自动 `POST /push-tokens` 上报 FCM token（服务端保存 `token_id`）；
3. 服务器配置上述 `PUSH_PROVIDER=fcm` + FCM 凭据 → 重启 backend；
4. 触发一条告警（Edge 实机或模拟器）→ 验证真机在**后台/锁屏**收到通知。

## 五、若无法使用 Firebase（国内网络等）
- **退回 mock 推送**：后端 `PUSH_PROVIDER=mock`（打到 `push_mock_url`），App 走 `src/noFcm`，演示时依赖 App 内 **WebSocket 实时弹窗**（`/api/v1/ws/stream`），无系统级通知；
- **或改用华为 Push Kit**：`push_provider.py` 注释提及但当前仅实现 `mock`/`fcm`，需要新增实现代码 + AGC 配置。

## 六、最小提供清单（你去找/给我）
- [ ] `google-services.json`（包名 `com.falljepa.mobile`）
- [ ] Firebase 服务账号私钥 JSON（或其 `project_id`/`client_email`/`private_key`）
- [ ] 确认 Firebase 项目已启用 Cloud Messaging