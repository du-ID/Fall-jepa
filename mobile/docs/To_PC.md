# Fall-JEPA 云端接口文档 · PC 控制台

> 适用：PC 浏览器控制台（管理端）
> 对应后端：HuaWei_Fall-JEPA `backend/app`（FastAPI）
> 所有字段、角色、错误码均取自源码，标注了来源文件与行号，便于核对。

---

## 1. 接入信息

| 项 | 值 |
|---|---|
| Base URL | `https://<server-host>:8443` |
| API 前缀 | `/api/v1`（`/health`、`/metrics` 例外） |
| 协议 | HTTPS（HTTP/2），自签证书 |
| 交互式文档 | `GET /docs`（Swagger UI） |
| 响应头 | 每个响应带 `X-Trace-Id` |

### 1.1 证书与同源要求

1. **自签证书**：浏览器首次访问会提示「连接不是私密连接」，需手动信任。若要做自动化测试，`curl -k` 或把证书导入受信任根。
2. **没有启用 CORS**：后端未注册 `CORSMiddleware`。PC 控制台必须**与后端同源部署**（由 Nginx 同时提供静态页与 `/api` 反代），不能从其他域直连。
3. 静态页入口：`/`（`main.py:127`），静态资源 `/static/*`。

---

## 2. 通用约定

### 2.1 响应包装

成功（200/201/202）：

```json
{ "success": true, "data": <任意>, "trace_id": "<uuid>" }
```

失败（4xx/5xx）：

```json
{ "success": false, "error": { "code": "AUTH_FORBIDDEN", "message": "中文提示" }, "trace_id": "<uuid>" }
```

空响应：`POST /api/v1/auth/logout` 返回 **204**，无 body。

来源：`app/response.py:5-6`、`app/errors.py:203-252`。

### 2.2 分页

| 项 | 约定 |
|---|---|
| 入参 | `page`（默认 1，≥1）、`page_size`（默认 20，一般 ≤200） |
| 返回 | `data = { "items": [...], "total": n, "page": n, "page_size": n }` |

个别接口不是标准分页：`GET /models/{id}/deployments`、`GET /devices/{id}/live-sessions` 只返回 `{items, total}`。

`page_size` 上限差异：`/models`、`/app-releases`、`/app-installs` 为 100，其余 200。

### 2.3 错误码

| HTTP | code | 含义 |
|---|---|---|
| 401 | `AUTH_UNAUTHORIZED` | 未携带 Bearer Token |
| 401 | `AUTH_TOKEN_INVALID` | Token 无效、类型不符或已吊销 |
| 401 | `AUTH_TOKEN_EXPIRED` | Access Token 过期，需刷新 |
| 401 | `AUTH_REFRESH_REUSED` | Refresh 被复用，已撤销该用户全部 Refresh |
| 403 | `AUTH_ACCOUNT_DISABLED` | 账号停用 |
| 403 | `AUTH_FORBIDDEN` | 角色不足 / 跨组织 / 未归属组织 |
| 404 | `AUTH_RESOURCE_NOT_FOUND` | 跨组织资源统一按 404（防探测） |
| 422 | `COMMON_VALIDATION_FAILED` | 参数校验失败（含业务参数） |

业务错误码见各章节。401/403/404 会自动写审计（`errors.py:221-227`）。

### 2.4 认证与令牌

| 项 | 值 |
|---|---|
| 算法 | HS256 |
| Access 有效期 | 30 分钟 |
| Refresh 有效期 | 7 天 |
| 请求头 | `Authorization: Bearer <access_token>` |
| Token payload | `sub`(user_id)、`role`、`org`、`type`(access/refresh)、`jti`、`iat`、`exp` |
| 登录返回 | `access_token`、`refresh_token`、`expires_in`(1800 秒)、`user{user_id, display_name, role, organization_id}` |
| 刷新 | `POST /api/v1/auth/refresh`，旧 Refresh 立即失效并记录 `replaced_by` |
| 登出 | 吊销当前 Access 的 jti + 该用户全部 Refresh |

建议：Access 过期前 1~2 分钟静默刷新；收到 `AUTH_TOKEN_EXPIRED` 时刷新一次再重放原请求。

### 2.5 组织隔离

`SYSTEM_ADMIN` 全局可见；其他角色固定为自身 `organization_id`，为空则 403。跨组织单资源返回 404 而非 403。

### 2.6 客户端类型头（用于审计）

`X-Client-Type: console-pc`（白名单 `console-pc` / `console-mobile` / `edge-agent`，`audit.py:29-36`）。

---

## 3. 认证 `/api/v1/auth`

| 方法 | 路径 | 鉴权 | 请求体 | 响应 data |
|---|---|---|---|---|
| POST | `/auth/login` | 公开 | `username`, `password` | token pair + `user` |
| POST | `/auth/refresh` | 公开 | `refresh_token` | 新 token pair + `user` |
| POST | `/auth/logout` | 需登录 | 无 | 204 |

错误：`AUTH_UNAUTHORIZED`（用户名或密码错误，统一文案）、`AUTH_ACCOUNT_DISABLED`、`AUTH_TOKEN_INVALID`、`AUTH_REFRESH_REUSED`。

---

## 4. 设备 `/api/v1/devices`

读取角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / VIEWER`（**FAMILY 不可读**）
写入角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`

| 方法 | 路径 | 用途 | 关键参数 |
|---|---|---|---|
| GET | `/devices` | 分页列表 | `page`, `page_size`, `organization_id`(仅系统管理员), `room_id`, `device_status`, `include_inactive`, `sort`(name/last_seen_at/device_status), `order`(asc/desc) |
| POST | `/devices` | 登记设备 | `device_id`(UUID), `name`, `organization_id`, `room_id`, `device_type`(EDGE/PC/MOBILE), `platform` |
| GET | `/devices/{id}` | 详情 | — |
| PATCH | `/devices/{id}` | 修改 | `name`, `organization_id`, `room_id`（至少一项） |
| DELETE | `/devices/{id}` | 逻辑删除 | — |
| GET | `/devices/{id}/risk-history` | 风险曲线 | `minutes`(1..1440, 默认60), `bucket_seconds`(5..3600, 默认60) |
| GET | `/devices/{id}/status-history` | 运行状态趋势 | 同上 |

设备对象字段：

```
device_id, name, organization_id, organization_name, room_id, room_name,
device_status(ONLINE/OFFLINE/DEGRADED/ERROR), is_active, agent_version, model_version,
device_type, platform, fps, cpu_percent, gpu_percent, memory_percent, disk_free_mb,
queue_depth, runtime_at(ms), last_seen_at(ISO8601 字符串), risk, risk_level
```

⚠️ `last_seen_at` 是 **ISO 字符串**，`runtime_at` 与其它业务时间是 **毫秒整数**，解析时不要混用。

错误：`DEVICE_EXISTS`(409)、`ROOM_ORGANIZATION_MISMATCH`(422)、`DEVICE_NOT_FOUND`(404)。

曲线返回：`{device_id, from(ms), to(ms), bucket_seconds, sample_count, items[]}`，风险项 `{at, risk, risk_level}`，状态项 `{at, fps, cpu_percent, gpu_percent, memory_percent, disk_free_mb, queue_depth}`。服务端最多返回 300 点。

---

## 5. 事件 `/api/v1/events`

读取角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / VIEWER / FAMILY`

| 方法 | 路径 | 用途 | 关键参数 |
|---|---|---|---|
| GET | `/events` | 分页列表 | `page`, `page_size`, `organization_id`, `device_id`, `room_id`, `resident_id`, `risk_level`, `from`(毫秒), `to`(毫秒) |
| GET | `/events/{id}` | 详情（含风险曲线/时间线/录像） | — |

事件字段：`event_id, device_id, camera_id, resident_id, room_id, room_name, risk, risk_level, model_version, created_at(ms), received_at(ms)`

详情额外返回：

- `risk_curve[]`：`{at, risk}`，事件前后各 5 分钟、10s 峰值降采样
- `timeline[]`：`{action, actor_user_id, occurred_at, detail}`
- `video`：`recording_dict` 或 `null`

---

## 6. 告警 `/api/v1/alarms`

读取角色：全部 `DATA_READ_ROLES`（含 FAMILY）
处置角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF`

状态机：`NEW → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → RESOLVED`

> **升级兜底（服务端行为，客户端无需处理）**：告警超时未确认触发升级时，后端除站内通知与 App 推送外，还会经华为云 **SMN** 向订阅的值班手机/邮箱发送短信/邮件，用于设备离线或 App 未安装等场景的兜底。

| 方法 | 路径 | 状态流转 | 请求体 |
|---|---|---|---|
| GET | `/alarms` | — | 查询：`page`, `page_size`, `organization_id`, `alarm_status`, `risk_level`, `device_id`, `from`, `to` |
| GET | `/alarms/{id}` | — | 返回含 `actions[]`, `result`, `notes`, `response_ms`, `handle_ms` |
| POST | `/alarms/{id}/assign` | NEW → ASSIGNED | 可选 `assignee_user_id`（缺省本人） |
| POST | `/alarms/{id}/acknowledge` | ASSIGNED → ACKNOWLEDGED | 无 |
| POST | `/alarms/{id}/in_progress` | ACKNOWLEDGED → IN_PROGRESS | 无 |
| POST | `/alarms/{id}/resolve` | IN_PROGRESS → RESOLVED | `result` 必填，`notes` 可选 |
| POST | `/alarms/{id}/defer` | 不流转，暂停升级 | `reason` 必填(1..256)，`deferred_until` 毫秒可选 |
| POST | `/alarms/{id}/resume` | 取消延后 | 无 |

`result` 枚举：`CONFIRMED_FALL / FALSE_ALARM / NEAR_FALL / NO_PERSON / DEVICE_ERROR / UNKNOWN`

告警字段：

```
alarm_id, event_id, camera_id, trigger_type, device_id, alarm_status, risk, risk_level,
organization_id, resident_id, room_id, room_name, assignee_user_id, deferred_until(ms),
defer_reason, escalation_level, escalated_at(ms), created_at(ms), acknowledged_at(ms), resolved_at(ms)
```

错误：`ALARM_ALREADY_CLAIMED`(409)、`ALARM_ALREADY_RESOLVED`(409)、`ALARM_INVALID_TRANSITION`(409)、`ALARM_NOT_FOUND`(404)。

---

## 7. 告警规则 `/api/v1/alarm-rules`

角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/alarm-rules` | 列表：`page`, `page_size`, `organization_id`, `status`, `risk_level`, `keyword` |
| POST | `/alarm-rules` | 新建 |
| GET | `/alarm-rules/{id}` | 详情 |
| PATCH | `/alarm-rules/{id}` | 修改（不能改 `organization_id`） |

请求字段：`name`(1..64), `organization_id`, `risk_level`(WARNING/CRITICAL), `min_risk`(0..1), `cooldown_seconds`(0..86400), `sustained_seconds`(0..3600), `escalate_after_seconds`(0..86400), `escalate_to_role`, `escalation_levels[]`(≤5，`after_seconds` 递增), `status`(ACTIVE/INACTIVE)

错误：`ALARM_RULE_NAME_TAKEN`(409)、`ALARM_RULE_NOT_FOUND`(404)。无物理删除，停用用 `status=INACTIVE`。

---

## 8. 用户 `/api/v1/users`

角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`（机构管理员看不到也管不了 SYSTEM_ADMIN，也不能授予 SYSTEM_ADMIN）

| 方法 | 路径 | 用途 | 关键字段 |
|---|---|---|---|
| GET | `/users` | 列表 | `page`, `page_size`, `role`, `is_active`, `keyword` |
| POST | `/users` | 创建员工 | `username`(1..64), `password`(≥8 含字母+数字), `display_name`, `role`, `organization_id` |
| PATCH | `/users/{id}` | 修改 | `display_name`, `role`, `is_active` |
| POST | `/users/{id}/reset-password` | 重置密码 | `new_password` |
| POST | `/users/{id}/transfer-organization` | 跨组织迁移（仅 SYSTEM_ADMIN） | `organization_id` |

`role` 枚举：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / VIEWER`（**不可创建 FAMILY**，家属走 family 流程）

错误：`AUTH_USERNAME_TAKEN`(409)、`AUTH_WEAK_PASSWORD`(422)、`USER_INVALID_ROLE`(422)、`USER_SELF_DISABLE`(409)、`USER_SELF_ROLE_CHANGE`(409)、`USER_SELF_TRANSFER`(409)

---

## 9. 机构与房间

### 9.1 机构 `/api/v1/organizations`

| 方法 | 路径 | 角色 |
|---|---|---|
| GET | `/organizations` | **仅 SYSTEM_ADMIN** |
| POST | `/organizations` | SYSTEM_ADMIN |
| GET | `/organizations/{id}` | ADMIN_ROLES（机构管理员仅本组织） |
| PATCH | `/organizations/{id}` | **仅 SYSTEM_ADMIN** |

字段：`code`(1..32，服务端 trim+大写), `name`(1..64), `status`(ACTIVE/INACTIVE)
错误：`ORGANIZATION_CODE_TAKEN`(409)、`ORGANIZATION_NOT_FOUND`(404)

### 9.2 房间 `/api/v1/rooms`

| 方法 | 路径 | 角色 |
|---|---|---|
| GET | `/rooms` | ADMIN_ROLES |
| POST | `/rooms` | ADMIN_ROLES |
| PATCH | `/rooms/{id}` | ADMIN_ROLES |

字段：`name`(1..64), `organization_id`, `floor_no`(-5..200), `status`
错误：`ROOM_NAME_TAKEN`(409)、`ROOM_NOT_FOUND`(404)

---

## 10. 住户 `/api/v1/residents`

读：`DATA_READ_ROLES`；写：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/residents` | 列表：`page`, `page_size`, `organization_id`, `status`, `keyword` |
| POST | `/residents` | 新建 |
| GET | `/residents/{id}` | 详情 |
| PATCH | `/residents/{id}` | 修改 |

字段：`name`(1..64), `organization_id`, `gender`(MALE/FEMALE/UNKNOWN), `birth_year`(1900..2100), `room_id`, `bed_no`, `care_level`, `status`(ACTIVE/INACTIVE), `notes`

### 10.1 家属账号（机构管理员代开户）

机构管理员在本组织内直接创建家属账号并绑定住户，家属无需邀请码或激活码，创建后即可在移动端登录。

**角色约束**：创建 `POST` 仅允许 `ORGANIZATION_ADMIN`；列表 `GET` 允许 `SYSTEM_ADMIN` 与 `ORGANIZATION_ADMIN`。
系统管理员负责建机构与机构管理员，不直接处理机构内开户业务（调用创建接口返回 403 `AUTH_FORBIDDEN`）。
控制台的「家属管理」导航同样只对机构管理员显示。

| 方法 | 路径 | 用途 | 关键参数 |
|---|---|---|---|
| GET | `/family/accounts` | 家属账号列表（含绑定住户） | `page`, `page_size`(≤200), `keyword`（账号/称呼） |
| POST | `/family/accounts` | 创建家属账号并绑定住户（201） | `resident_id`, `username`(1..64), `password`(≥8 含字母+数字), `display_name`, `relation`(默认 FAMILY) |

列表项字段：

```
user_id, username, display_name, organization_id, is_active, created_at(ms),
bindings[]{ relationship_id, resident_id, resident_name, relation, status, created_at(ms) }
```

创建响应：`{ user: {...}, binding: {...} }`

配套操作（复用既有接口）：

| 操作 | 接口 |
|---|---|
| 解绑住户 | `POST /api/v1/family/relationships/{relationship_id}/revoke` |
| 重置密码 | `POST /api/v1/users/{user_id}/reset-password` |
| 停用账号 | `PATCH /api/v1/users/{user_id}`，body `{ "is_active": false }` |

错误：`RESIDENT_NOT_FOUND`(404，含已停用住户)、`AUTH_USERNAME_TAKEN`(409)、`AUTH_WEAK_PASSWORD`(422)、`AUTH_FORBIDDEN`(403)

> 原「邀请码注册 / 申请审批」通道仍保留（`/family/invitations`、`/family-applications`），在控制台折叠区提供，作为备用开户方式。

---

## 11. 模型与 OTA

读：`DEVICE_READ_ROLES`；注册/发布/回滚：**仅 SYSTEM_ADMIN**

| 方法 | 路径 | 用途 | 关键字段 |
|---|---|---|---|
| GET | `/models` | 模型列表 | `page`, `page_size`(≤100), `lifecycle` |
| POST | `/models` | 注册模型 | `model_version`(x.y.z), `artifact_url`, `sha256`(64 hex), `size_bytes`, `min_edge_version`, `dataset_version`, `metrics` |
| POST | `/models/{id}/deploy` | 发布/灰度 | `device_ids[]`(≥1), `canary_percent`(0..100) |
| POST | `/models/{id}/rollback` | 回滚 | `device_ids[]`, `reason` |
| GET | `/models/{id}/deployments` | 部署记录 | `limit`(1..100)，返回 `{items,total}` |
| GET | `/deployments/{id}` | 任务详情 | 含 `targets[]` |

`lifecycle`：`CANDIDATE / CANARY / PRODUCTION / DEPRECATED`

错误：`MODEL_VERSION_EXISTS`(409)、`MODEL_EDGE_VERSION_TOO_LOW`(409)、`MODEL_ROLLBACK_TARGET_NOT_FOUND`(409)、`DEVICE_NOT_FOUND`(404)

---

## 12. App 版本与安装 `/api/v1/app-releases`、`/api/v1/app-installs`

读：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`；写：**仅 SYSTEM_ADMIN**

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/app-releases` | 版本列表（`platform`, `channel`, `status`, `page`, `page_size`≤100） |
| POST | `/app-releases` | 登记版本（DRAFT） |
| POST | `/app-releases/{id}/publish` | 发布（灰度/定向/定时扩量） |
| POST | `/app-releases/{id}/remind` | 提醒待更新用户（按天去重） |
| POST | `/app-releases/{id}/withdraw` | 下线 |
| GET | `/app-releases/{id}/compare?with_id=` | 版本字段对比 |
| GET | `/app-installs/stats` | 覆盖率统计 |
| GET | `/app-installs` | 安装明细 |
| GET | `/app-installs/trend` | 近 N 天趋势（`days` 1..30） |

发布字段：`rollout_percent`(0..100), `force_update`, `min_supported_version`, `target_organization_ids[]`(≤200), `rollout_plan{start_at, increment_per_day, max_percent}`

平台枚举：`ANDROID` / `IOS` / `HARMONYOS`（鸿蒙，含 HarmonyOS NEXT）。

同平台同渠道只保留一个 `PUBLISHED`，新发布自动把旧版本置 `WITHDRAWN`。

错误：`APP_RELEASE_EXISTS`(409)、`APP_RELEASE_NOT_FOUND`(404)、`APP_RELEASE_NOT_PUBLISHED`(409)、`INVALID_PLATFORM`/`INVALID_CHANNEL`/`INVALID_RELEASE_STATUS`(422)

---

## 13. 审计 `/api/v1/audit-logs`

角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN`

| 方法 | 路径 | 查询参数 |
|---|---|---|
| GET | `/audit-logs` | `page`, `page_size`, `action`, `result`(SUCCESS/DENIED), `actor_user_id`, `resource_type`, `from`(ms), `to`(ms) |

字段：`audit_id, actor_user_id, actor_role, organization_id, action, resource_type, resource_id, result, occurred_at(ms), trace_id, client_ip, client_type, detail`

注意：**查询动作本身也会写一条 `audit.read`**，所以每次打开审计页都会新增记录。

---

## 14. 录像

| 方法 | 路径 | 鉴权 | 用途 |
|---|---|---|---|
| GET | `/events/{id}/video` | 用户 JWT | 录像元数据 |
| POST | `/events/{id}/playback-url` | 用户 JWT | 申请短期播放地址 |
| GET | `/storage/recordings/{id}?token=` | **签名 token**（无 JWT） | 播放（FileResponse） |
| DELETE | `/recordings/{id}` | SYSTEM_ADMIN / ORGANIZATION_ADMIN | 软删除 |

播放地址返回 `{url, expires_at}`，**TTL 300 秒**，过期需重新申请。

错误：`VIDEO_NOT_READY`(409)、`RECORDING_DELETED`(409)、`RECORDING_NOT_FOUND`(404)、`VIDEO_URL_INVALID`(403)

> 设备侧上传链路（`upload-url` / `PUT` / `complete`）用设备令牌或签名 URL，PC 控制台不直接调用。

---

## 15. 实时视频 `/api/v1/live-sessions`

角色：`SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / FAMILY`（**VIEWER 403**）

| 方法 | 路径 | 用途 | 关键字段 |
|---|---|---|---|
| POST | `/devices/{id}/live-sessions` | 申请/加入会话 | 可选 `camera_id`(多摄像头通道), `width/height`(640x360/854x480/1280x720), `fps`(5/8/15), `quality`(50/70/88) |
| GET | `/live-sessions/{id}` | 查询状态 | 轮询到 `ACTIVE` 再起播 |
| POST | `/live-sessions/{id}/leave` | 离开 | — |
| POST | `/live-sessions/{id}/end` | 强制结束 | — |
| GET | `/devices/{id}/live-sessions` | 近期会话 | `limit`(1..50)，返回含 `camera_id`、`recording_url` |

申请响应额外返回：`token`、`preview_url`、`token_expires_at(ms)`，会话对象含 `camera_id`

- 会话有效期默认 **120 秒**；token 默认 **180 秒**
- 播放：直接请求 `preview_url`（形如 `https://<host>/edge/live.mjpg?device_id=...&token=...`；多通道追加 `&camera_id=...`）
- 会话按（设备, `camera_id`）隔离；同一设备同一通道已有活跃会话会**复用并加入观看**，画质以首个申请者为准
- 录像回看：`recording_status=READY` 时会话带 `recording_url`；多通道为 `.../{session_id}__{camera_id}.mjpg?...`
- `GET /live-sessions/{id}` **不再下发 token**，token 过期需重新申请

错误：`DEVICE_OFFLINE`(409)、`DEVICE_NOT_FOUND`(404)、`VIDEO_SESSION_NOT_FOUND`(404)

---

## 16. WebSocket `/api/v1/ws/stream`

```
ws(s)://<server-host>:8443/api/v1/ws/stream?token=<access_token>&types=ALARM_CREATED,ALARM_UPDATED
```

| 项 | 说明 |
|---|---|
| 鉴权 | Access Token 走 **query 参数 `token`**（浏览器 WS 无法设 Header） |
| 握手失败 | 401 → close **4401**；其他 → **4403** |
| `types` | 逗号分隔白名单，不传表示全部 |
| 消息格式 | `{"type": "...", "data": {...}}` |
| 心跳 | **服务端未实现应用层 ping/pong**，前端需自行保活与重连 |

事件类型：`ALARM_CREATED`、`ALARM_UPDATED`（含 `action`）、`ALARM_ESCALATED`、`COMMAND_CREATED`、`COMMAND_UPDATED`、`DEPLOYMENT_UPDATED`、`APP_RELEASE_UPDATED`

服务端过滤（重要）：

- 非 SYSTEM_ADMIN：`data.organization_id` 必须等于用户所属组织，否则丢弃
- FAMILY：还要求 `data.resident_id` 在其绑定住户内

因此 `COMMAND_*`、`DEPLOYMENT_UPDATED`、`APP_RELEASE_UPDATED` 的 data 不含 `organization_id`，**非系统管理员收不到**。PC 控制台重点订阅 `ALARM_*`。

---

## 17. 指标 `GET /metrics`

- **不带 `/api/v1` 前缀**
- 需要 `X-Metrics-Token` 头或 `?token=`；未配置 `METRICS_TOKEN` 时统一返回 404
- 返回 Prometheus 文本：`falljepa_devices_online`、`falljepa_devices_total`、`falljepa_alarms_open`、`falljepa_alarms_total`、`falljepa_events_total`、`falljepa_notifications_pending`、`falljepa_notifications_failed`

控制台一般不需要调用，仅供 Grafana/运维。

---

## 18. PC 端实现要点

1. **登录后立即建立 WebSocket**，用 `ALARM_CREATED/ALARM_UPDATED` 驱动告警列表与红点，避免轮询。
2. **统一错误处理**：按 `error.code` 分支，`message` 可直接展示；`AUTH_TOKEN_EXPIRED` 触发刷新。
3. **401 vs 404**：跨组织资源返回 404，不要用 403 判断权限。
4. **时间字段混用风险**：只有设备的 `last_seen_at` 是 ISO 字符串，其余业务时间都是毫秒。
5. **录像播放**：先 `POST playback-url` 拿签名 URL，再直接给 `<video src>`，不要给 URL 追加 Authorization（播放端点不认 JWT）。
6. **实时预览**：申请后轮询 `GET /live-sessions/{id}` 到 `ACTIVE`，再用 `preview_url` 拉 MJPEG；离开必须调 `leave`，否则会话要等 120 秒超时。
7. **审计页每次查询都会新增一条审计**，翻页时注意别误以为是重复数据。
8. **家属管理仅机构管理员可见**：`SYSTEM_ADMIN` 不应渲染该导航；后端创建接口对系统管理员返回 403，前端按 `role` 控制菜单与路由。

---

## 19. 已知限制（联调前须知）

| 项 | 现状 | 前端应对 |
|---|---|---|
| CORS | 未启用 | 与后端同源部署，或经 Nginx 反代 |
| 证书 | 自签 | 首次访问手动信任；自动化测试用 `-k` |
| `/edge/*` 实时视频 | 已部署 Edge（模拟器供流），设备在线且会话 `ACTIVE` 后可出画面（MJPEG） | 按"申请 → 轮询 ACTIVE → 播 `preview_url`"；仍建议对离线/超时做降级提示 |
| 推送 | `PUSH_PROVIDER=mock` | PC 控制台不走推送，无影响 |