# Fall-JEPA 移动端联调指南

适用接口为 REST API v1、WebSocket 协议 1.0。随包 OpenAPI 为 `1.0.0-draft`，用于移动端开发和首轮联调，由 Cloud 接口负责人确认测试环境采用的版本。

业务链路为 **Edge → Cloud → PC 和移动端**。Edge 通过 MQTT 上报设备状态、风险和事件，Cloud 生成告警。PC 和手机都连接同一个 Cloud 测试环境，通过 REST 查询和处置告警，通过 WebSocket 接收实时变化。

## 1. 联调环境

以下字段在联调前由对应负责人填写。登录密码和一次性接入码单独发送给接收人。

| 信息 | 值 | 提供方 |
| --- | --- | --- |
| Cloud HTTPS REST Base URL |  | Cloud 负责人 |
| Cloud WebSocket URL |  | Cloud 负责人 |
| 移动端测试账号用户名 |  | Cloud 负责人 |
| 移动端测试账号密码或领取方式 |  | Cloud 负责人 |
| 测试账号角色及可见机构、住户范围 |  | Cloud 负责人。首轮处置建议使用 `CARE_STAFF` |
| 移动端一次性接入码及有效截止时间 |  | PC 端机构管理员，在「跨端接入」签发 |
| 测试机构、房间及 `device_id`、`camera_id`、`resident_id` |  | PC／Edge 负责人提供测试对象，Cloud 负责人核对登记和可见权限 |

请在手机真机上使用 Cloud 负责人提供的 HTTPS 和 WSS 地址。OpenAPI 内的 `127.0.0.1:8765` 是项目原稿中保留的本机 Mock 地址。PC 的 `8766` 中继局域网入口用于接收 Edge 上报，PC 操作员接口只接受本机访问。

## 2. 移动端接口

请求 URL 由环境表中的 REST Base URL 与下列路径拼接。除登录、续期和接入码兑换外，REST 请求和 WebSocket 握手按草案携带 `Authorization: Bearer <access_token>`。带 JSON 请求体的 REST 请求使用 `Content-Type: application/json`。

| 功能 | 方法和路径 | 请求及返回要点 |
| --- | --- | --- |
| 兑换移动端接入码 | `POST /api/v1/enrollments/redeem` | 请求见下方。成功后检查 `data.status` 为 `REDEEMED`，记录关联的 `data.user_id`。后续用 Cloud 提供的账号登录。 |
| 登录 | `POST /api/v1/auth/login` | 提交 `username`、`password`。从 `data` 读取 `access_token`、`refresh_token`、`expires_in` 和 `user`。 |
| 续期 | `POST /api/v1/auth/refresh` | 提交 `refresh_token`，使用返回的会话令牌。 |
| 设备、事件、告警列表 | `GET /api/v1/devices`、`GET /api/v1/events`、`GET /api/v1/alarms` | `page` 从 1 开始，`page_size` 为 1–100。读取 `data.items`、`page`、`page_size`、`total`。 |
| 事件和告警详情 | `GET /api/v1/events/{id}`、`GET /api/v1/alarms/{id}` | 分别用 `event_id` 或 `alarm_id` 替换 `{id}`。 |
| 赶往现场 | `POST /api/v1/alarms/{id}/assign` | 提交 `{"action":"ON_MY_WAY"}`。从 `NEW` 接手后变为 `ASSIGNED`，`handler_user_id` 为当前用户。已确认的告警随后可进入 `IN_PROGRESS`。 |
| 确认告警 | `POST /api/v1/alarms/{id}/acknowledge` | 提交 `{}`，`NEW` 或 `ASSIGNED` 变为 `ACKNOWLEDGED`。首轮由 PC 操作。 |
| 关闭告警 | `POST /api/v1/alarms/{id}/resolve` | 提交 `result` 与可选的 `notes`，例如 `{"result":"CONFIRMED_FALL"}`。`ACKNOWLEDGED` 或 `IN_PROGRESS` 可转为 `RESOLVED`。 |
| 接收实时消息 | `GET /api/v1/ws` 升级至 WebSocket | 连接环境表提供的 WSS 地址，读取服务端发出的 UTF-8 JSON 文本帧。 |
| 获取事件回放 | `GET /api/v1/events/{id}/playback` | 取得短时签名 `url` 和 `expires_at`。播放签名 URL 时不附加 Cloud Bearer token。 |
| 申请实时视频会话 | `POST /api/v1/live/sessions` | 提交 `device_id`、`camera_id`。实际 WebRTC 信令、SDP／ICE 与鉴权由 Cloud、PC／Edge 和移动端负责人确认。 |

移动端接入码兑换请求体如下，将占位文字替换为 PC 管理员单独发来的码。

```json
{"target":"MOBILE","enrollment_code":"<一次性接入码>"}
```

成功响应形如 `{"success":true,"data":{...},"trace_id":"..."}`。错误响应读取 `code`、`message`、`trace_id`。兑换时收到 `404 ENROLLMENT_CODE_INVALID`，请让 PC 管理员检查目标类型、有效期和使用状态。告警操作遇到 `409 ALARM_STATE_CONFLICT` 时重新查询告警详情。业务时间是 UTC Unix 毫秒，登录返回的 `expires_in` 使用秒。

### WebSocket 样例

| 文件 | 展示内容 |
| --- | --- |
| [alarm_created.json](common/examples/golden_messages/alarm_created.json) | 新告警，`payload.status` 为 `NEW` |
| [alarm_updated.json](common/examples/golden_messages/alarm_updated.json) | 同一告警被接手，状态为 `ASSIGNED`，包含 `handler_user_id` |
| [event_created.json](common/examples/golden_messages/event_created.json) | 与上述告警关联的事件 |
| [risk_critical.json](common/examples/golden_messages/risk_critical.json) | 测试摄像头的 `CRITICAL` 风险 |
| [device_status.json](common/examples/golden_messages/device_status.json) | 同一测试设备在线 |

用 `message_type` 解析消息，按 `message_id` 去重，按 `payload.alarm_id` 更新同一条告警。告警和录像通过 `event_id` 关联。允许 `trace_id` 随后续操作变化。WebSocket 重连后重新拉取 REST 列表或当前详情，补齐离线期间的更新。样例 UUID 供解析测试使用，联调记录以 Cloud 实际返回的 ID 为准。

## 3. 首轮联调步骤

整个流程使用同一 Cloud 测试环境和同一测试机构。首轮验证手机前台 WebSocket 收件及双端处置。

| 步骤 | 谁操作 | 操作与验收 |
| --- | --- | --- |
| 1. 准备环境 | Cloud、PC／Edge | Cloud 填写连接信息并配置账号权限，核对设备、摄像头、住户的绑定关系。PC 使用 Cloud 模式登录，Edge 接入同一环境的 MQTT 并上报在线。 |
| 2. 接入与登录 | PC、移动端 | 如需新登记，从 PC 获取 `MOBILE` 接入码并兑换。手机用 Cloud 测试账号登录，拉取设备和告警列表，建立 WebSocket 连接。PC 和手机均可查看测试房间。 |
| 3. 触发新告警 | PC／Edge、Cloud | Edge 回放可触发高危的测试视频，例如 PC–Edge 本地验收用的 `FallBackwardsS9.avi`。Cloud 接收事件并生成告警。PC 和手机看到同一个 `alarm_id`，状态为 `NEW`，对应同一个 `event_id`。 |
| 4. 手机接手 | 移动端 | 点击「赶往现场」，调用 `assign`。PC 和手机收到 `ALARM_UPDATED`，同一告警变为 `ASSIGNED`，处理人为当前移动端账号。 |
| 5. PC 确认 | PC | 点击「确认」，同一告警变为 `ACKNOWLEDGED`。手机通过 `ALARM_UPDATED` 更新，随后查询详情核对状态。 |
| 6. 断线恢复 | 移动端、PC | 用一条新的测试告警，让手机在 PC 确认时短暂断开 WebSocket。手机重连并通过 REST 补齐状态，列表中同一 `alarm_id` 只有一条记录。 |

记录 PC／Edge／Mobile／Cloud 版本、测试时间、`device_id`、`event_id`、`alarm_id` 及失败请求或消息中的 `trace_id`。若手机收不到新告警，先用同一手机账号查告警详情，再核对 WebSocket 握手、消息接收及账号可见范围。

后台系统 Push、OBS 录像回放和 WebRTC 实时视频另行验收。测试后台 Push 前，由 Cloud 和移动端负责人确认推送注册与载荷，点击通知后按 `alarm_id` 拉取详情。测试 OBS 回放前，由 Cloud 和 Edge 负责人确认录像上传及 `event_id` 关联，再从手机用短时 URL 播放。

## 4. 随包契约

- [OpenAPI 3.1](common/contracts/openapi/openapi.yaml) 定义 REST 请求与响应，WebSocket 路径见其中的 `x-fall-jepa-websocket`。
- [WebSocket Envelope](common/contracts/json-schema/envelope.schema.json)、[Alarm Schema](common/contracts/json-schema/alarm.schema.json)、[公共枚举](common/contracts/enums/enums.yaml) 和 [错误码](common/contracts/errors/error_codes.yaml) 用于字段校验。
- [Edge MQTT AsyncAPI](common/contracts/asyncapi/asyncapi.yaml) 供需要追踪 Edge 上报时使用。请保留 `common/contracts` 的目录结构，以便解析契约中的相对引用。
