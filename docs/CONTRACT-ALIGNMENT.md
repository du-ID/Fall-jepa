# 四端契约对齐清单

> 基准：**以后端实现为准**（`backend/app/routers/*` + `common/contracts/openapi/openapi.yaml` 作旁证）。
> 口径：凡三端（Edge / PC Manager / Mobile）与后端不一致，默认**改三端**；若后端本身缺失或与契约矛盾，单列为「需决策 / 建议补后端」，不假设能靠改端解决。
> 生成日期：2026-11-26。差异条数：Edge 19 处云端交互、PC 36 处、Mobile 26 处，其中真正阻塞的四类见 §2。
> **状态（2026-11-29）：本清单所列差异已全部闭环** —— Edge/PC/Mobile 改造完成（Mobile M1–M15、PC P12、Edge E7–E9 等），B1–B6 契约已补齐，四端联调与实机验证通过。本文保留作对齐过程记录，不再代表当前待办。

---

## 1. 差异总览

| 类别 | 数量 | 性质 |
|---|---|---|
| 路径/Method 不同 | 18 | 改端（多数） |
| 列表包装不同（数组 vs `{items,...}`） | 4（Mobile） | 改端 |
| 字段名/语义不同 | 25+ | 改端 |
| 枚举值不同（SUCCESS/SUCCEEDED 等） | 6 | 改端 |
| 协议根本不同（WebRTC vs MJPEG、WS 信封） | 4 | 改端（量大） |
| 后端**缺失**或与 openapi 矛盾 | 6 | **需决策 / 建议补后端** |

---

## 2. 跨端共性阻塞（先解决这 5 类）

### 2.1 `enrollments` 接入码全链路后端缺失（**需决策**）
- 三端都在调：PC `client.py:514-535`（列表/详情/签发/撤销），Edge `enrollment.py:37-59`（`POST /enrollments/redeem`）。
- 后端 `backend/app/routers/` **无 enrollments**，openapi 也无；仅 `pc_manager/mock_cloud.py:291-394` 有 Mock 形状。
- 后果：设备/移动端「接入码登记」入口在真实云端完全不可用。
- 建议：**补后端 `/api/v1/enrollments`（签发/列表/撤销/兑换）**（形状照 mock_cloud.py），或产品决定「PC 改用 `/family/invitations` + `POST /devices`、Edge 改为人工填 device_id」。⚠️ 该条无法纯靠改端解决。

### 2.2 实时视频协议：后端只有 MJPEG，Mobile/Edge 按 WebRTC 设计
- 后端：`POST /api/v1/devices/{id}/live-sessions` → `preview_url = <live_stream_base_url>/live.mjpg?device_id=&token=`（MJPEG，`live_session.py:78-80`）。
- Mobile：只有 WebRTC（`CloudSignaling.kt` 调不存在的 `/api/v1/live/offer|candidate`；`VideoSource.kt` 无 MJPEG）。
- Edge：只有 WebRTC ticket 结构（`live.py:15-31`），**无 pending 轮询/ack、无 MJPEG 服务**。
- PC：有 MJPEG 但强制 `preview_url` 与 REST 同源（`client.py:595-604`），Edge 直供会被判 `INVALID_LIVE_SESSION`。
- 决定：**统一到后端 MJPEG** → Mobile 增 MJPEG 渲染、Edge 实现 pending→ack→本机 `/live.mjpg` 供流、PC 放宽同源校验。

### 2.3 WebSocket 不兼容（路径 / 鉴权 / 信封 / 类型）
- 后端：`/api/v1/ws/stream?token=<JWT>`，消息 `{"type":..,"data":..}`，类型 `ALARM_CREATED/ALARM_UPDATED/ALARM_ESCALATED/COMMAND_CREATED/COMMAND_UPDATED/DEPLOYMENT_UPDATED/APP_RELEASE_UPDATED`（`stream.py:18`）。
- Mobile：`/ws` + `Authorization` 头 + 信封 `message_type/payload` + 类型 `ALARM_NEW`（`CloudClient.kt:46-75`）——全错。
- PC：云端分支路径正确，但 loopback 用 `/api/v1/ws`（`client.py:669`）→ 直连真实后端 404；且只订阅 3 类告警、漏了 command/deployment。
- 决定：Mobile 重写 socket（query token + `type/data` + `ALARM_CREATED`）；PC loopback 改 `/ws/stream`、`types` 增加 `COMMAND_CREATED,COMMAND_UPDATED,DEPLOYMENT_UPDATED`。

### 2.4 列表接口包装：后端 `{items,total,page,page_size}`，Mobile 按纯数组解析
- 影响 `/residents`、`/devices`、`/alarms`、`/events`（`residents.py:124`、`devices.py:210`、`alarms.py:270`、`events.py:122`）。
- Mobile `FallJepaApi.kt:31-64` 全部 `ApiEnvelope<List<...>>` → 解析直接失败。
- 决定：Mobile 全部改读 `data.items`；PC/Edge 已正确用 `items`。

### 2.5 字段命名硬冲突（全局）
| 语义 | 后端 | Mobile | PC/Edge |
|---|---|---|---|
| 设备状态 | `device_status` | `status` | `device_status`（PC 归一化） |
| CPU/内存 | `cpu_percent/memory_percent` | `telemetry.cpu/memory` | `cpu/memory` |
| 告警状态 | `alarm_status` | `state` | 归一化 |
| 房间 | `room_id`（无 room_name 于 resident） | `room` | 依赖 `room_name` |
| 年龄 | `birth_year` | `age` | — |
| 时间 | `last_seen_at`(ISO 字符串) | `last_seen`(ms) | PC 已转 ms |
| 终态 | `SUCCESS` | — | PC 用 `SUCCEEDED`（错） |

---

## 3. Edge 端（`edge/`）关键差异

> 根因：Edge 按 `.build` 里的**旧 Draft 契约**实现，且依赖的 `edge-mqtt-envelope.schema.json` 在当前仓库已不存在（源码运行 `envelope()` 会 KeyError，上行链路发不出任何消息）。

| # | 端实现 | 后端基准 | 结论 | 改法 |
|---|---|---|---|---|
| E1 | `POST /enrollments/redeem`（`enrollment.py:38`） | 缺失 | 需决策（同 2.1） | 补后端或改人工登记 |
| E2 | MQTT `heartbeat/status/telemetry` 共用 `{device_status,last_seen,model_version,fps,cpu,memory,gpu}`（`app.py:359-363`） | `HeartbeatPayload/DeviceStatusPayload/TelemetryPayload` 均 `additionalProperties:false`（`models.py:76-179`） | 需改 Edge（否则 422） | 按各自 schema 拆分字段：`cpu→cpu_percent`、`memory→memory_percent`、补 `reported_at` |
| E3 | 风险发 `.../telemetry`（`cloud.py:30`） | Topic 为 `.../risk`（`asyncapi.yaml:64`） | 需改 Edge | 改 Topic 为 `risk` |
| E4 | 命令回执发 `.../command`，`status:"SUCCEEDED"`（`cloud.py:34`；`app.py:411`） | Topic `command/result`，`result:"SUCCESS"`+`finished_at`（`models.py:62-74`） | 需改 Edge | 改 Topic + 字段/枚举 |
| E5 | OTA 回执发 `.../ota`，`model_id/device_ids/status`（`app.py:408`） | Topic `ota/result`，`result/model_version/from_version/finished_at/rolled_back`（`models.py:181-195`） | 需改 Edge | 改 Topic + 载荷 |
| E6 | OTA 下载读 `payload["url"]`（`ota.py:66`） | 后端下发 `artifact_url`（`mqtt_downlink.py:63`） | 需改 Edge（否则 KeyError） | 读 `artifact_url` |
| E7 | 录像 `upload-url/complete` 用 Bearer + 缺 `device_id`（`cloud.py:345-364`） | `X-Device-Token`；body 必填 `device_id`；路径 `/events/{id}/recordings/upload-url`、`/recordings/{rid}/complete`（`recordings.py:84,198`） | 需改 Edge | 换 Header、补 device_id、保存 recording_id |
| E8 | 录像直传强制 `https`，拒绝后端 `http://127.0.0.1`（`cloud.py:296-300`） | 本地存储返回回环 http URL | 需改 Edge | 仅对回环放行 http |
| E9 | 实时预览无实现（只有 WebRTC ticket） | pending→ack→`/live.mjpg` MJPEG（`live_sessions.py:429-486`） | 需改 Edge（大） | 实现 pending 轮询 + 本机 MJPEG 供流 + HMAC token 校验 |
| E10 | 会话录像回传无实现 | `POST /live-sessions/{id}/recording`（`live_sessions.py:375-394`） | 需改 Edge | 会话结束回传 |
| E11 | 告警 `.../alarm` 方向错误（`cloud.py:32`） | 该 Topic 是云端→客户端；告警只由云端生成 | 需改 Edge | 删除上行 alarm |

---

## 4. PC Manager 端（`pc_manager/`）关键差异

> 统一响应包装 `{success,data,trace_id}`、登录/刷新/登出、设备/事件/告警列表、告警 assign/ack/in_progress/resolve、playback-url、live-sessions 申请/轮询/leave —— **这些已一致，无需改**。
> 以下为不一致项：

| # | 端实现 | 后端基准 | 结论 | 改法 |
|---|---|---|---|---|
| P1 | `GET/POST /enrollments*`（`client.py:514-535`） | 缺失 | 需决策（同 2.1） | 补后端或改流程 |
| P2 | 依赖 `Device.cameras`，缺失时合成 `camera_id=device_id`（`client.py:394-401`） | 后端 `_device_dict` 不返回 `cameras`（`devices.py:56-86`） | **需决策** | 后端补 cameras 或 PC 改设备维度 |
| P3 | 事件详情/告警详情读 `timeline`（`dialogs.py:405`） | 告警时间线字段是 `actions`（`serializers.py:141`） | 需改 PC | `actions→timeline` 映射 |
| P4 | `POST /events/{id}/feedback`（`client.py:465`） | **缺失** | 需决策 | 改用 `POST /alarms/{id}/resolve` |
| P5 | 命令终态用 `SUCCEEDED`（`client.py:904`） | 后端 `SUCCESS`（`commands.py`） | 需改 PC | 枚举映射 |
| P6 | 只靠 WS 收命令/部署回执，未订阅 `COMMAND_*`/`DEPLOYMENT_UPDATED`（`client.py:673`） | 后端会推这些类型 | 需改 PC | `types` 增补 + 补 `GET /devices/{id}/commands`、`GET /models/{id}/deployments` 兜底拉取 |
| P7 | 模型读 `name/stage/deployed_devices`（`pages.py:585`） | 后端 `model_version/lifecycle`，无 deployed_devices | 需改 PC | 字段映射 |
| P8 | 部署渲染依赖 `device_ids`（`pages.py:593`） | 返回计数字段 `target/succeeded/failed_device_count` | 需改 PC | 适配计数 + 可选 `canary_percent` |
| P9 | 住户读 `room_name`（`pages.py:575`） | `resident_dict` 无 `room_name`，只有 `room_id` | 需改 PC | 用 `/rooms` 映射 |
| P10 | loopback 用 `/api/v1/ws`、`/api/v1/live/sessions`、`/events/{id}/playback`（`client.py:557,542,669`） | 后端只有 `/ws/stream`、`/devices/{id}/live-sessions`、`/events/{id}/playback-url` | 需改 PC | 统一到后端路径 |
| P11 | 实时预览强制 `preview_url` 与 REST 同源（`client.py:595-604`） | `preview_url` 由 Edge 直供（不同源） | 需改 PC | 放宽同源校验，仅校验 https |
| P12 | 缺 `alarms/{id}/defer`、`{id}/resume` 入口 | 后端已实现（`alarms.py:414,455`） | 需改 PC（补功能） | 告警面板加「延后/恢复」 |

---

## 5. Mobile 端（`mobile/`）关键差异

> 已一致：`/auth/login`、`/auth/refresh`、告警 `assign/acknowledge/resolve`（result 枚举一致）。以下为主要不一致：

| # | 端实现 | 后端基准 | 结论 | 改法 |
|---|---|---|---|---|
| M1 | 列表按**纯数组**解析（`FallJepaApi.kt:31-64`） | `{items,total,page,page_size}` | 需改 Mobile（全局） | 改读 `data.items` |
| M2 | 登录读 `user.nickname/resident_id`（`Dtos.kt:30`） | `user.display_name/organization_id`，无 resident_id | 需改 Mobile | 字段映射，resident 由 `/residents` 推导 |
| M3 | `POST /auth/logout` 发 `{refresh_token}` 并解析 data（`FallJepaApi.kt:18`） | **204 空体**、Bearer 吊销 | 需改 Mobile | 按 204 处理、清本地 |
| M4 | 推送 `PUT/DELETE /push/registrations/{id}` + `{token,provider}`（`FallJepaApi.kt:21-27`） | `POST /push-tokens`（`token,platform∈ANDROID/IOS/HARMONYOS/WEB,app_version`）、`DELETE /push-tokens/{token_id}` | 需改 Mobile | 改路径/方法/字段，保存 `token_id` |
| M5 | `GET /residents` 读 `age/room/device_id`（`Dtos.kt:54`） | `birth_year/room_id`，无 device_id | 需改 Mobile | 映射；device 由设备 `room_id` 关联 |
| M6 | `GET /devices` 读 `status/telemetry{cpu,gpu,memory}`/`camera_id`（`Dtos.kt:62`） | `device_status`/扁平 `cpu_percent...`/无 camera_id | 需改 Mobile | 字段扁平化映射 |
| M7 | `GET /status`（`MainViewModel.kt:291`） | **不存在** | 需改 Mobile | 从 `/devices/{id}` 组合或走 WS |
| M8 | 告警查询参数 `state`、字段 `state/handler_name`（`FallJepaApi.kt:44`） | `alarm_status`、`assignee_user_id` | 需改 Mobile | 参数/字段映射 |
| M9 | 告警只做 `acknowledge→resolve`（缺 in_progress，`FallJepaApi.kt:53-56`） | `resolve` 要求 `IN_PROGRESS`（`alarms.py:378`） | 需改 Mobile | 补 `POST /alarms/{id}/in_progress` |
| M10 | 事件读 `video_url/duration/feedback/alarm`（`Dtos.kt:153`） | 列表无这些；详情 `video` 对象 + `playback-url` | 需改 Mobile | 用 `playback-url` 取播放地址 |
| M11 | 实时视频走 WebRTC（`/live/session`、`/live/offer`、`/live/candidate`） | 仅 MJPEG `preview_url` | 需改 Mobile（大） | 新增 MJPEG 渲染 |
| M12 | WS ` /ws` + Bearer + `message_type/payload` + `ALARM_NEW`（`CloudClient.kt:46-75`） | `/ws/stream?token=` + `type/data` + `ALARM_CREATED` | 需改 Mobile | 重写 socket 解析 |
| M13 | 未调用 `/app-updates/check`、`/app-installs` | 已实现（`app_releases.py`） | 需改 Mobile（补功能） | 启动检查更新、登录上报安装 |
| M14 | 无家属邀请/激活/绑定页面 | `/family/*` 已实现 | 需改 Mobile（补功能） | 按需新增 |

---

## 6. 后端自身待补 / 契约滞后（以后端为准时需一并处理）

| # | 项 | 现状 | 影响 | 建议 |
|---|---|---|---|---|
| B1 | `enrollments` 模块 | 完全缺失 | 三端接入码不可用 | **补后端**（形状照 `pc_manager/mock_cloud.py:291-394`） |
| B2 | `Device.cameras` | openapi 有，后端 `_device_dict` 无 | PC 按摄像头展示不可能 | 补后端字段（设备下挂 cameras）或 PC 重构 |
| B3 | 事件 `feedback` | openapi 与后端都无 | PC 事件结论无处提交 | 用 `/alarms/{id}/resolve` 承载，或补后端 |
| B4 | 告警 `defer/resume` | 后端有，openapi 未登记 | 契约滞后 | openapi 补路径 |
| B5 | WebSocket | openapi/asyncapi 均未描述 | 三端无权威 WS 契约 | openapi/asyncapi 补 `/ws/stream` |
| B6 | `ingest`、`commands/pending`、`model-updates/pending` | 后端有，openapi 未收录 | 设备侧 REST 兜底无契约 | openapi 补路径 |

> 结论：**「以后端为准」并不能 100% 靠改三端达成**——B1/B2/B3 必须改后端（或做产品取舍），否则对应功能无法真正跑通。这三项需要你拍板。

---

## 7. 分阶段修复路线（建议）

| 阶段 | 目标 | 范围 | 阻塞级别 |
|---|---|---|---|
| **P0 打通上行** | Edge 能上报、设备在线 | Edge E2/E3/E4/E5/E6 + 补回 `edge-mqtt-envelope.schema.json`（或直接对齐现契约）；Mobile M1 列表包装 | 最高 |
| **P1 接入与视频** | 设备/移动端可登记、可看实时画面 | 后端补 B1（enrollments）+ Edge E9/E10 + Mobile M11 + PC P11 | 高 |
| **P2 核心业务** | 告警/事件/命令/部署闭环 | Mobile M4/M8/M9/M10/M12、PC P3/P5/P6/P7/P8/P9、Edge E7/E8 | 高 |
| **P3 功能补全** | 更新/推送/家属/反馈 | Mobile M13/M14、PC P4/P12、后端 B2/B3 | 中 |
| **P4 契约收尾** | 文档与契约一致 | 后端 B4/B5/B6、各端 README 端口/路径订正 | 低 |

---

## 8. 全局 Top 阻塞点

1. **Edge 上行链路完全发不出去**：依赖的 `edge-mqtt-envelope.schema.json` 已不在仓库，且 heartbeat/status/telemetry 载荷字段全部违反 `additionalProperties:false` 契约 → 设备永远 OFFLINE。
2. **`enrollments` 后端缺失**：三端接入码签发/兑换全部悬空（唯一有实现的是 mock_cloud）。
3. **实时视频三套协议**：后端 MJPEG、Mobile WebRTC、Edge WebRTC-ticket；必须统一到 MJPEG，涉及 Mobile 渲染 + Edge 供流 + PC 同源校验三处改造。
4. **Mobile 列表包装与字段全面错配**：4 个列表接口 + 10+ 字段名，App 现版本对真实后端基本无法出数据。
5. **WebSocket 信封不兼容**：Mobile 路径/鉴权/信封/类型四项全错；PC loopback 路径错且漏订阅 command/deployment。

---

## 9. 建议的下一步

- **先请你拍板 B1/B2/B3 三项**（补后端 / 改端 / 砍功能），因为它们决定了 P1–P3 的可行性；
- 然后从 **P0（Edge 上行 + Mobile 列表包装）** 开始改，这两块改完能立刻看到「设备上线 + App 出数据」；
- 每完成一个端的一个阶段，跑该端自带测试（`edge/tests`、`pc_manager/tests`、`mobile/android` 单测）后再进下一项。