# Fall-JEPA 云端接口文档 · 移动端 App

> 适用：移动端 App（家属 / 护理人员 / 机构管理员）
> 对应后端：HuaWei_Fall-JEPA `backend/app`（FastAPI）
> 所有字段、角色、错误码均取自源码并标注来源，便于逐项核对。

---

## 1. 接入信息

| 项 | 值 |
|---|---|
| Base URL | `https://<server-host>:8443` |
| API 前缀 | `/api/v1` |
| 协议 | HTTPS（自签证书） |
| 实时视频 | 经 `https://<server-host>:8443/edge/...` 同域反代 |
| WebSocket | `wss://<server-host>:8443/api/v1/ws/stream` |

### 1.1 自签证书对 App 的影响（必须先处理）

服务器当前用**自签证书**，App 直接请求会失败：

- **Android 9+**：需在 `network_security_config.xml` 中把该证书配置为信任锚，或对该域名/地址开启 `cleartextTrafficPermitted`（仅调试期）；
- **iOS**：ATS 默认拒绝不受信任证书，需为该地址配置例外或在调试包中允许；
- **发布包**：应改用受信任证书（域名 + Let's Encrypt DNS-01 即可，无需 80 端口）。

### 1.2 认证头

```
Authorization: Bearer <access_token>
X-Client-Type: console-mobile
```

`X-Client-Type` 用于审计白名单（`console-pc` / `console-mobile` / `edge-agent`）。

---

## 2. 通用约定

### 2.1 响应包装

```json
{ "success": true, "data": <任意>, "trace_id": "<uuid>" }
{ "success": false, "error": { "code": "...", "message": "中文提示" }, "trace_id": "<uuid>" }
```

每个响应都带 `X-Trace-Id` 头，报障时把它一起提供给后端。

### 2.2 分页

`page`（默认 1）、`page_size`（默认 20，上限 200）；返回 `{items, total, page, page_size}`。

### 2.3 通用错误码

| HTTP | code | App 侧处理 |
|---|---|---|
| 401 | `AUTH_UNAUTHORIZED` | 跳登录 |
| 401 | `AUTH_TOKEN_INVALID` | 清本地凭证，跳登录 |
| 401 | `AUTH_TOKEN_EXPIRED` | **静默刷新**后重放 |
| 401 | `AUTH_REFRESH_REUSED` | 清凭证并强制重登（该账号所有 Refresh 已撤销） |
| 403 | `AUTH_ACCOUNT_DISABLED` | 提示账号停用 |
| 403 | `AUTH_FORBIDDEN` | 无权限，隐藏对应入口 |
| 404 | `AUTH_RESOURCE_NOT_FOUND` | 资源不可见（含跨组织/未绑定） |
| 422 | `COMMON_VALIDATION_FAILED` | 展示 `message` |

### 2.4 令牌

- Access **30 分钟**，Refresh **7 天**
- Refresh 为**轮换**机制：每次刷新后旧 Refresh 立即失效，**必须用新返回的 Refresh 覆盖本地**
- **登出会吊销该用户全部 Refresh Token**（`security.py:74-90`），多设备登录时一台登出会导致其他设备掉线

### 2.5 数据范围

| 角色 | 范围 |
|---|---|
| FAMILY | 自身组织 + `care_relationships` 中 ACTIVE 的绑定住户 |
| CARE_STAFF / ORGANIZATION_ADMIN | 自身组织 |
| SYSTEM_ADMIN | 全部 |

未绑定住户的请求返回 **404**（不是 403），用于防探测。

---

## 3. 认证 `/api/v1/auth`

| 方法 | 路径 | 鉴权 | 请求体 | 响应 data |
|---|---|---|---|---|
| POST | `/auth/login` | 公开 | `username`, `password` | `access_token`, `refresh_token`, `expires_in`, `user{user_id, display_name, role, organization_id}` |
| POST | `/auth/refresh` | 公开 | `refresh_token` | 同上 |
| POST | `/auth/logout` | 需登录 | 无 | 204 |

错误：`AUTH_UNAUTHORIZED`（统一文案防枚举）、`AUTH_ACCOUNT_DISABLED`、`AUTH_TOKEN_INVALID`、`AUTH_TOKEN_EXPIRED`、`AUTH_REFRESH_REUSED`

> **没有 `/users/me` 接口**。当前用户信息只能从登录/刷新/激活响应里的 `user` 字段获取，App 需本地缓存。

---

## 4. 家属账号与绑定

### 4.1 账号来源（当前主流程）

家属账号由**机构管理员在 PC 控制台创建**：

```
POST /api/v1/family/accounts
  { resident_id, username, password, display_name?, relation? }
```

创建时同时建立 `User(role=FAMILY)` 与 `CareRelationship(status=ACTIVE)`，**移动端不再提供自助注册入口**。

App 只做两件事：

1. 用管理员下发的账号调 `POST /api/v1/auth/login`；
2. 调 `GET /api/v1/family/me/bindings` 确认绑定住户。

> 系统管理员（`admin`）不能打开 PC 端「家属管理」，也不能调用创建接口（403）。
> 家属账号必须由所属机构的 `ORGANIZATION_ADMIN` 创建。

### 4.2 登录后确认绑定

| 方法 | 路径 | 鉴权 | 关键响应 |
|---|---|---|---|
| GET | `/family/me/bindings` | 登录用户 | `items[{relationship_id, resident_id, organization_id, relation, status, granted_by, created_at}]` |

只有 `status=ACTIVE` 的住户，其事件、告警、录像、实时视频才对当前账号可见。

### 4.3 备用通道 A：邀请码自助注册

机构未启用代开户、需要家属自行注册时使用。

```
管理员生成邀请码
  POST /api/v1/family/invitations  { resident_id, relation?, expires_in_days? }
  → 返回 code（仅本次可见，1~30 天有效）

家属在 App 注册
  POST /api/v1/auth/register-by-invite  { code, username, password, display_name? }
  → 直接返回 token pair + user（role=FAMILY），并自动建立 ACTIVE 照护关系

核对绑定
  GET /api/v1/family/me/bindings
```

### 4.4 备用通道 B：申请 → 审批 → 激活

家属主动申请、机构审核时使用。

```
家属提交申请
  POST /api/v1/family-applications  { resident_id, applicant_name, phone, username, relation?, note?, organization_id? }
  → status=PENDING（不建 User）

管理员审核
  GET  /api/v1/family-applications?status=PENDING
  POST /api/v1/family-applications/{id}/approve   → 返回 activation_code（3 天有效）
  POST /api/v1/family-applications/{id}/reject    → { reason }

家属激活
  POST /api/v1/auth/activate  { username, activation_code, password }
  → 建号 + 绑定住户 + 直接返回 token pair
```

状态机：`PENDING → APPROVED → ACTIVATED` 或 `PENDING → REJECTED`

### 4.5 备用通道接口明细

| 方法 | 路径 | 鉴权 | 请求体 | 关键响应 |
|---|---|---|---|---|
| POST | `/family/invitations` | ADMIN_ROLES | `resident_id`, `organization_id`(系统管理员必填), `relation`(默认 FAMILY), `expires_in_days`(1..30，默认 7) | `code`, `resident_id`, `organization_id`, `relation`, `expires_at`(ms) |
| POST | `/auth/register-by-invite` | 公开 | `code`, `username`, `password`(≥8 且含字母+数字), `display_name` | token pair + `user` |
| POST | `/family-applications` | 公开 | `resident_id`, `applicant_name`, `phone`, `username`, `relation`, `note`, `organization_id` | 申请单字段 |
| GET | `/family-applications` | ADMIN_ROLES | 查询 `status`, `page`, `page_size`(≤100) | 分页 |
| POST | `/family-applications/{id}/approve` | ADMIN_ROLES | 无 | `activation_code`, `expires_at` |
| POST | `/family-applications/{id}/reject` | ADMIN_ROLES | `reason` | 申请单（REJECTED） |
| POST | `/auth/activate` | 公开 | `username`, `activation_code`, `password` | token pair + `user` |
| POST | `/family/relationships/{id}/revoke` | ADMIN_ROLES（机构管理员） | `reason`(≤256) | 关系（REVOKED） |

错误：`FAMILY_INVITE_INVALID`、`FAMILY_INVITE_EXPIRED`、`FAMILY_ACTIVATION_INVALID`、`FAMILY_ACTIVATION_EXPIRED`（均 401）、`AUTH_WEAK_PASSWORD`(422)、`AUTH_USERNAME_TAKEN`(409)、`FAMILY_APPLICATION_EXISTS`(409)、`FAMILY_APPLICATION_STATE_INVALID`(409)

### 4.6 关键限制

- **家属没有自助解绑接口**，解绑只能由机构管理员调 `POST /family/relationships/{id}/revoke`；
- 解绑后账号仍可登录，但所有住户相关接口立即返回 404 / 空集，且不吊销登录令牌；
- 备用通道 B 的 `organization_id` 缺省会落到 `bootstrap_organization_id`（演示机构），**App 应显式传真实机构 ID**；
- 邀请码与申请提交都**不校验 `resident_id` 是否真实存在**，App 侧要保证传入正确值；
- 主流程下家属**不需要**任何注册/激活接口，只需登录。

---

## 5. 通知 `/api/v1/notifications`

| 方法 | 路径 | 用途 | 关键参数 |
|---|---|---|---|
| GET | `/notifications` | 通知列表 | `status`, `unread_only`(默认 false), `page`, `page_size` |
| GET | `/notifications/unread-count` | 未读数（红点） | — |
| POST | `/notifications/{id}/read` | 单条已读（幂等） | — |
| POST | `/notifications/read-all` | 全部已读 | — |
| POST | `/notifications/{id}/click` | 点击（记 CLICKED 并置已读） | — |

通知字段：

```
notification_id, type, severity, title, body, alarm_id, event_id, device_id, resident_id,
delivery_status, read, attempts, error, read_at, clicked_at, sent_at, delivered_at, created_at
```

通知类型：`ALARM_CREATED / ALARM_ESCALATED / DEVICE_OFFLINE / APP_UPDATE`

⚠️ **`read`（站内已读）与 `delivery_status`（推送投递状态）是两件事**，不要用 `delivery_status` 驱动红点。

> **送达渠道（服务端行为，App 无需处理）**：告警升级（`ALARM_ESCALATED`）除站内通知与 App 推送外，还会经华为云 **SMN** 向值班人员订阅的手机/邮箱发送短信/邮件，作为设备离线或 App 未安装时的兜底。

列表响应额外带 `unread` 总数。

---

## 6. 推送 Token `/api/v1/push-tokens`

| 方法 | 路径 | 请求体 | 响应 |
|---|---|---|---|
| POST | `/push-tokens`（201） | `token`(8..256), `platform`(ANDROID/IOS/HARMONYOS/WEB), `app_version`(≤32) | `token_id`, `platform`, `app_version`, `status`, `created_at`, `updated_at` |
| GET | `/push-tokens` | — | `items[]`, `total` |
| DELETE | `/push-tokens/{token_id}` | — | `token_dict` |

要点：

1. **注册是 upsert**：同 token 重复调用会更新平台/版本并把状态置回 `ACTIVE`，可放心重复调用；
2 建议调用时机：登录成功后、推送 SDK `onNewToken` 回调、App 启动、版本升级、重装；
3. 同一 token 绑定到其他账号会返回 **409 `PUSH_TOKEN_CONFLICT`**，App 应在切换账号时先注销旧 token；
4. **响应不回传 token 明文**，注销用的是 `token_id`，所以 App 必须**本地持久化 `token_id`**；
5. token 被服务商判定失效时，后端会自动置 `INVALID`。

---

## 7. 通知偏好 `/api/v1/notification-preferences`

| 方法 | 路径 | 请求体 |
|---|---|---|
| GET | `/notification-preferences` | — |
| PUT | `/notification-preferences` | `muted_types[]`、`muted_levels[]`、`quiet_start_hour`(0..23)、`quiet_end_hour`(0..23) |

- 字段：`user_id, muted_types[], muted_levels[], quiet_start_hour, quiet_end_hour, updated_at`
- `muted_types` 可选值：`ALARM_CREATED / ALARM_ESCALATED / DEVICE_OFFLINE / APP_UPDATE`
- `muted_levels` 可选值：`CRITICAL / WARNING / SAFE`
- **免打扰起止必须同时给或同时为空**，否则 422
- 免打扰按 `Asia/Shanghai`（可配置）判定，支持跨零点（如 22 → 7）；起止相同视为关闭
- **只影响推送，站内通知照常产生**

---

## 8. 推送回执（服务端调用，App 不接）

| 方法 | 路径 | 鉴权 | 调用方 |
|---|---|---|---|
| POST | `/push/receipts` | Header `X-Push-Secret` | 推送服务商回调 |
| POST | `/push/huawei/receipts` | `?token=` 或 `X-Push-Secret` | 华为 AGC 回调 |

- 这两个接口**不接受用户 JWT**，App 端无需实现；
- AGC 无法附加自定义 Header，所以华为回执支持 URL 上的 `token`；
- 回执状态只前进不后退：`ACCEPTED → DELIVERED`，`FAILED` 终止重试；
- `GET /push/stats` 是运维视图（ADMIN_ROLES），App 不需要。

---

## 9. App 更新与安装上报

### 9.1 更新检查（公开，登录前可调）

```
GET /api/v1/app-updates/check?platform=ANDROID&version=1.0.0&build_number=1&channel=STABLE&install_key=<设备稳定标识>&organization_id=<可选>
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `platform` | 是 | `ANDROID` / `IOS` / `HARMONYOS` |
| `version` | 是 | `x.y.z` |
| `build_number` | 否 | 默认 0 |
| `channel` | 否 | `STABLE` / `BETA`，默认 `STABLE` |
| `install_key` | 否 | 4..64，用于灰度分桶；**不传视为命中全量** |
| `organization_id` | 否 | 用于组织定向 |

响应：

```json
{
  "platform": "ANDROID", "channel": "STABLE",
  "current_version": "1.0.0", "current_build_number": 1,
  "update_available": true, "force": false, "reason": "NEW_VERSION",
  "rollout_percent": 100,
  "latest": { "app_release_id": "...", "version": "1.2.0", "artifact_url": "...", "sha256": "...", "size_bytes": 123, "release_notes": "...", "min_os_version": "10" }
}
```

`reason` 取值：`NO_RELEASE / ORGANIZATION_EXCLUDED / UP_TO_DATE / BELOW_MIN_SUPPORTED / FORCE_UPDATE / NEW_VERSION / FORCED_DOWNGRADE / ROLLOUT_HOLD`

判定顺序（`app_releases.py:97-152`）：

1. 组织定向：`target_organization_ids` 非空且不含当前机构 → `ORGANIZATION_EXCLUDED`
2. 版本比较 → `UP_TO_DATE` / 有更新
3. `force_update` 或低于 `min_supported_version` → `force=true`
4. 强制降级 → `FORCED_DOWNGRADE`
5. 灰度：`install_key` 哈希分桶，桶号 ≥ `rollout_percent` → `ROLLOUT_HOLD`（**只拦自愿更新**）
6. 定时扩量：按 `rollout_plan` 计算当天放量，不改库

⚠️ **`min_os_version` 服务端不参与判定**，App 需自行比较系统版本。

### 9.2 安装上报

```
POST /api/v1/app-installs
{ "install_key": "...", "platform": "ANDROID", "channel": "STABLE",
  "app_version": "1.0.0", "build_number": 1,
  "os_version": "14", "device_model": "Pixel 8" }
```

返回 `install{...}` + `update_available/force/reason/latest_version`。

`platform` 可选 `ANDROID` / `IOS` / `HARMONYOS`；鸿蒙端请上报 `HARMONYOS`，以便按平台统计与灰度。

⚠️ **已知行为**：该接口内部计算更新时**没有传 `organization_id`**，对做了组织定向的版本会返回 `ORGANIZATION_EXCLUDED`。**App 应以 `/app-updates/check` 为准**，上报接口只用来记安装。

---

## 10. 实时视频 `/api/v1/live-sessions`

### 10.1 完整流程

```
1) App 申请
   POST /api/v1/devices/{device_id}/live-sessions
   body 可选：{ camera_id, width, height, fps, quality }
   → data.token, data.preview_url, data.token_expires_at, status=REQUESTED

2) Edge 接入（设备侧，App 不管）
   Edge: GET /devices/{id}/live-sessions/pending
   Edge: POST /live-sessions/{id}/ack

3) App 轮询到 ACTIVE
   GET /api/v1/live-sessions/{session_id}   直到 status=ACTIVE

4) App 起播
   直接请求 data.preview_url（形如 https://host/edge/live.mjpg?device_id=..&token=..）

5) 结束时必须离开
   POST /api/v1/live-sessions/{session_id}/leave
   （最后一人离开自动 ENDED / ALL_VIEWERS_LEFT）
```

### 10.2 接口明细

| 方法 | 路径 | 用途 | 请求体 |
|---|---|---|---|
| POST | `/devices/{id}/live-sessions` | 申请/加入 | 可选 `camera_id`(多摄通道), `width/height`(640x360/854x480/1280x720), `fps`(5/8/15), `quality`(50/70/88) |
| GET | `/live-sessions/{id}` | 查状态 | — |
| POST | `/live-sessions/{id}/leave` | 离开 | — |
| POST | `/live-sessions/{id}/end` | 强制结束 | — |
| GET | `/devices/{id}/live-sessions` | 近期会话（含录像回看） | `limit`(1..50) |

### 10.3 参数与限制

| 项 | 值 |
|---|---|
| 会话有效期 | 120 秒（超时 `TIMEOUT`） |
| token 有效期 | 180 秒 |
| 复用 | 会话按（设备, `camera_id`）隔离；同设备同通道已有活跃会话会复用并加入观看，画质以**首个申请者**为准 |
| token 结构 | `base64url(payload).HMAC-SHA256(payload, live_secret)`，payload `{did, cid, e, sid, w, h, fps, q}`（`cid` 为 camera_id） |
| 客户端能否改画质 | **不能**，参数以 token 内为准 |
| 重新获取 token | `GET /live-sessions/{id}` **不下发 token**，过期需重新调用申请接口 |

### 10.4 角色与数据范围

- 允许：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / FAMILY`（VIEWER 403）
- 家属额外限制：设备必须 `is_active`、同组织，且 `room_id` 属于其绑定且 ACTIVE 的住户房间，否则 404
- 设备离线：409 `DEVICE_OFFLINE`

### 10.5 录像回看

`recording_status=READY` 时，会话对象会带 `recording_url`（`{live_stream_base_url}/live-recordings/{session_id}.mjpg?...`；多通道为 `{session_id}__{camera_id}.mjpg`），可直接用于回看；会话对象另含 `camera_id`。

---

## 11. 业务只读接口

### 11.1 事件 `/api/v1/events`

| 方法 | 路径 | 查询参数 |
|---|---|---|
| GET | `/events` | `page`, `page_size`, `organization_id`, `device_id`, `room_id`, `resident_id`, `risk_level`, `from`(ms), `to`(ms) |
| GET | `/events/{id}` | — |

字段：`event_id, device_id, camera_id, resident_id, room_id, room_name, risk, risk_level, model_version, created_at(ms), received_at(ms)`

详情额外：`risk_curve[]`、`timeline[]`、`video`

### 11.2 告警 `/api/v1/alarms`

| 方法 | 路径 | 家属可用 |
|---|---|---|
| GET | `/alarms` | ✅ 只读 |
| GET | `/alarms/{id}` | ✅ 只读 |
| POST | `/alarms/{id}/assign` 等处置动作 | ❌ 403（`ALARM_ACTION_ROLES` 不含 FAMILY） |

查询参数：`page`, `page_size`, `organization_id`, `alarm_status`, `risk_level`, `device_id`, `from`, `to`

### 11.3 住户 `/api/v1/residents`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/residents` | 家属仅返回绑定住户 |
| GET | `/residents/{id}` | 未绑定返回 404 |

### 11.4 设备台账

⚠️ **家属调用 `GET /api/v1/devices` 会 403**（`DEVICE_READ_ROLES` 不含 FAMILY）。
家属要知道 `device_id` 时，应从事件/告警详情里取，不能列设备。

### 11.5 录像

| 方法 | 路径 | 鉴权 |
|---|---|---|
| GET | `/events/{id}/video` | 用户 JWT |
| POST | `/events/{id}/playback-url` | 用户 JWT → 返回 `{url, expires_at}` |
| GET | `/storage/recordings/{id}?token=` | **签名 token，不要带 JWT** |

播放地址 TTL **300 秒**，过期需重新申请。

---

## 12. WebSocket（可选，用于低延迟告警）

```
wss://<server-host>:8443/api/v1/ws/stream?token=<access_token>&types=ALARM_CREATED,ALARM_UPDATED
```

- 鉴权：Access Token 走 query（客户端无法设 Header）
- 握手失败：401 → close `4401`；其他 → `4403`
- 消息：`{"type": "...", "data": {...}}`
- 服务端**未实现应用层心跳**，App 需自行保活 + 断线重连
- 家属只会收到绑定住户相关的消息；非系统管理员只收本组织消息

如不实现 WebSocket，用轮询 `GET /notifications/unread-count` + `GET /alarms` 也能工作，但延迟更高。

---

## 13. 对接清单与注意事项

### 13.1 必做清单

1. 处理自签证书（Android `network-security-config` / iOS ATS 例外）；
2. 登录后注册推送 token（`POST /push-tokens`），并持久化 `token_id`；
3. 登录后建立 WebSocket 或用轮询获取未读告警；
4. Refresh 轮换：每次刷新后覆盖本地 refresh_token；
5. 实时视频：申请 → 轮询 ACTIVE → 播 `preview_url` → **必须调 `leave`**；
6. App 启动时调 `/app-updates/check`（带 `install_key` 才能参与灰度）；
7. 安装上报 `POST /app-installs`。

### 13.2 需要特别注意的接口缺口

| 缺口 | 影响 | 应对 |
|---|---|---|
| 没有 `/users/me` | 无法刷新用户资料 | 从登录/刷新响应的 `user` 缓存，或重新登录 |
| 家属不能列设备 | 无法做"我的设备"列表 | 从事件/告警中提取 `device_id` |
| 家属不能处置告警 | 只能看，不能接管 | 权限按角色隐藏按钮 |
| 没有自助解绑 | 家属无法解除绑定 | 引导联系机构管理员 |
| 没有通知批量删除 | 只能标记已读 | UI 不做删除入口 |
| 登出撤销全部 Refresh | 多设备互相踢下线 | 产品侧说明或改为静默登出 |

### 13.3 时间与格式

- 业务时间统一 **UTC 毫秒整数**；
- 唯一例外：设备的 `last_seen_at` 是 **ISO8601 字符串**；
- 播放地址、预览 token 都有短 TTL，过期必须重新申请，不要缓存复用。

### 13.4 联调环境

| 项 | 说明 |
|---|---|
| 服务端 | `https://<server-host>:8443`（自签） |
| 演示账号 | `admin`（系统管理员）、`orgadmin`、`staff`、`family`、`viewer`；非 admin 账号的固定演示密码见 `backend/app/seed.py` |
| 家属账号来源 | 由机构管理员在 PC 控制台创建后分发；App 不提供自助注册入口 |
| 演示机构 | `11111111-1111-1111-1111-111111111111`，预置房间 301/302 |
| 推送 | 当前 `PUSH_PROVIDER=mock`，真实推送需受信 HTTPS 证书 + 华为 AGC 配置 |
| 实时视频 | 已部署 Edge 供流（`/edge/*` 可用）；设备需在线且会话 ack 后变 `ACTIVE` 才能出画面 |