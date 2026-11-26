# Fall-JEPA Mock Cloud

**面向成员 B（Mobile Android APK）独立开发的本地 Mock Cloud**
（对应团队分工文档 v1.0 中「成员 A Cloud」的模拟实现；当真实后端就绪后无缝切换到真实地址即可）

## 快速开始

```bash
npm install          # 安装依赖（若缓存目录有权限问题，加 --cache ./npm-cache）
npm start            # 启动服务，默认 http://localhost:8080
```

启动后控制台会打印：

```
REST      http://localhost:8080/api/v1/...
WebSocket ws://localhost:8080/ws
Health    http://localhost:8080/health
```

**演示账号**：`username = family`，`password = demo1234`

## 端到端自测

```bash
node src/e2e-test.js
```

自动启动服务、模拟 Android 客户端走完全流程（认证/状态/事件/告警生命周期/WS 推送/refresh/直播/最小 Push 载荷），最后打印 `PASS` / `FAIL` 统计。当前 **38/38 全绿**。

## 已实现的接口（严格对照 v1.0 契约）

### 认证 — Section 2.2 / 3.2
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/login` | 登录，返回 `{access_token, refresh_token, expires_in, user}` |
| POST | `/api/v1/auth/refresh` | 刷新 access token（轮换 refresh token）|
| POST | `/api/v1/auth/logout` | 注销，吊销 refresh token |

### 业务 — 全部需要 `Authorization: Bearer <access_token>`
| 方法 | 路径 | 对应模块 | 契约章节 |
|---|---|---|---|
| GET | `/api/v1/residents` / `/:id` | Home / Resident | 3.3 |
| GET | `/api/v1/devices` / `/:id` | Device Status | 3.x |
| GET | `/api/v1/status`、`/residents/:id/status` | Current Status | 3.3 |
| GET | `/api/v1/events`、`/events/:id` | Event History / Detail | 3.7 / 5.4 |
| POST | `/api/v1/events` | （测试用）注入合成事件 | — |
| GET | `/api/v1/alarms`、`/alarms/:id` | Alert | 3.4 |
| POST | `/alarms/:id/assign` | On My Way | 3.5 |
| POST | `/alarms/:id/acknowledge` | 确认 | 3.4 |
| POST | `/alarms/:id/resolve` | Resolve | 3.6 |
| POST | `/alarms/:id/feedback` | Feedback | 3.6 |
| GET | `/api/v1/models` | AI Center 占位 | 2.9 / 5.6 |
| POST | `/api/v1/live/session` | Live Video 鉴权 → Token | 3.9 / 5.7 |

### 失败处理（契约第 8 节）
所有失败都返回 `{success:false, error:{code, message}, trace_id}`，HTTP 状态码语义：
- `401 UNAUTHORIZED` / `INVALID_CREDENTIALS` / `INVALID_REFRESH_TOKEN`
- `404 *_NOT_FOUND`（DEVICE/EVENT/ALARM/RESIDENT/VIDEO）
- `409 INVALID_ALARM_STATE`（状态机非法流转）
- `400 INVALID_RESULT`（处置结果不在枚举内）

## WebSocket 实时推送（Section 2.4 / 2.6 / 3.3）

`ws://localhost:8080/ws`，连接后立刻收到：

```json
{ "type": "HELLO", "payload": {"connected": true}, "published_at": 1793703212123 }
```

随后约每 5 秒推送（risk 随机游走）：

| message_type | payload |
|---|---|
| `STATUS_UPDATE` | {resident_id, device_id, device_status, risk, risk_level, model_version, updated_at} |
| `TELEMETRY_UPDATE` | {risk, risk_level, fps, cpu, gpu, memory, model_version, camera_status} |
| `ALARM_NEW` | 完整 alarm 对象 |
| `PUSH` | **最小载荷** `{type:"ALARM", alarm_id, resident_id}`（契约 2.7 → App 收到后调 `GET /alarms/:id` 拉详情）|

所有 WS 消息按统一 Envelope 包裹：`{protocol_version, message_id, message_type, device_id, trace_id, published_at, payload}`。

> 想在 App 里验证「Push→拉详情」闭环：连 WS 收 `PUSH` → 调 `GET /api/v1/alarms/{alarm_id}`。
> CRITICAL 风险时服务会以 35% 概率自动触发真实告警并推 `ALARM_NEW` + `PUSH`；也可用测试钩子手动触发（见下）。

## 直播视频（Live Video, Section 3.9）

1. `POST /api/v1/live/session`（带 Bearer）→ 返回临时 token、`signaling_url`、`iceServers`
2. 用 token 与 Edge 走 WebRTC（Mock 阶段返回 mock signaling）

## 事件录像（Playback, OBS 模拟）

- 事件详情里 `video_url = /mock/videos/{object_key}`
- 真实 MP4 放在 `media/`（已有 `demo.mp4`，ffmpeg 生成的测试片）
- 请求不存在时回退到 `demo.mp4`，保证 Playback 始终有东西可播

## 内存数据库（重启即重置）

种子数据：1 名老人「张奶奶」、1 台在线设备「客厅摄像头」、3 条历史事件、1 条已解决告警。重启服务后回到初始状态，便于重复测试。

## 测试钩子（e2e 用）

`require('./server')._test` 暴露 `{db, injectAlarm, startTelemetryLoop}`：
- `injectAlarm()` 确定性注入一条 NEW 告警并广播 `ALARM_NEW` + `PUSH`

## 与真实后端切换

所有地址集中在文件顶部常量管（`BASE`/`WS_URL` 在 Android 侧由 BuildConfig/环境变量配置）。切到成员 A 的正式服务时只需改 base URL，接口路径与统一响应结构不变。

## 已知边界（Mock 阶段）

- JWT 是本地签名（非真实华为云签发），仅用于联调流程
- 无真实 Push 服务商（HMS/APNs），Push 用 WebSocket `PUSH` 消息模拟
- WebRTC 为 mock signal（返回假 offer/answer），不传真实媒体流
- MQTT 一条都不碰——**Mobile 端本来就不该碰 MQTT**（统一原则第 5 条）