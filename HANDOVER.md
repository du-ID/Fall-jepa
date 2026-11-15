# Fall-JEPA 云端后端 · 二次开发交接文档

> 更新日期：2026-11-12
> 适用代码：`e:\AionUi_Projects\HuaWei_Fall-JEPA`
> 定位：本仓库是「Fall-JEPA 跌倒监测平台」的**云端服务 + 本地联调工具链**（B 角色交付物）。
> 本文面向接手二次开发的同学，覆盖本机环境、代码结构、关键流程、开发约定、验证方式与已知坑。
> 详细功能说明以 `backend/README.md` 为准，契约以 `common/contracts/` 为准；本文不重复全部接口字段，只给索引与经验。

---

## 1. 一分钟了解项目

```text
Edge / PC / Mobile（真实端或 simulator）
        │  HTTP 摄入 / 轮询下行 / WebSocket
        ▼
FastAPI 云端（backend/app）
        ├── SQLite（backend/falljepa.db，32 张表）
        ├── 内置控制台（backend/app/static/index.html，单文件）
        └── 同进程 Mock 推送服务（/api/v1/mock-push/*）+ 通知 Outbox
```

- 技术栈：Python 3.14 + FastAPI + SQLAlchemy 2 + pydantic-settings + SQLite（可切 PostgreSQL）。
- 设计取向：**本地零外部依赖可跑**；MQTT / OBS / Push / 视频网关等云能力均用「本地等价实现 + 相同状态机」替代，
  接口与语义按 `common/contracts` 冻结，后续替换传输层即可，不改业务逻辑。
- 前端没有构建链：控制台是单文件 `index.html`（约 4.6k 行，原生 JS + CSS 变量 + 深/浅主题）。

---

## 2. 本机环境配置（已配置好的现状）

### 2.1 操作系统与运行时

| 项 | 值 |
|---|---|
| 操作系统 | Windows 10/11（PowerShell 7+） |
| Python | **3.14.6**，解释器 `C:\Python314\python.exe` |
| 包安装位置 | `C:\Users\m1879\AppData\Roaming\Python\Python314\site-packages`（用户级 site-packages） |
| 工作目录 | `e:\AionUi_Projects\HuaWei_Fall-JEPA` |
| 浏览器 | 本机已安装 Edge（自动化验证用 `channel="msedge"`） |
| Git | **当前目录未初始化 Git 仓库**（`git status` 会报 not a repository）；接手后建议先 `git init` 并提交基线 |

### 2.2 已安装的 Python 依赖（实测版本）

| 包 | 版本 | 用途 |
|---|---|---|
| fastapi | 0.162.2 | Web 框架 |
| uvicorn | 0.54.0 | ASGI 服务器 |
| sqlalchemy | 2.1.8 | ORM / SQLite |
| pydantic | 2.14.3 | 校验 / 设置 |
| pydantic-settings | >=2.2 | `.env` → Settings |
| PyJWT | 2.15.1 | JWT 双令牌 |
| httpx | 0.28.1 | 推送适配、模拟器、验证脚本 |
| PyYAML | 6.0.3 | 契约校验 / SDK 生成 |
| Pillow | 11.3.0 | 模拟 MJPEG 画面、favicon 生成 |
| falljepa-contracts | 1.0.0（editable） | 契约 SDK，指向 `common/sdk/python` |
| playwright | 已安装（未下载 chromium） | 控制台 UI 自动化验证（用本机 Edge） |

> ⚠️ `backend/requirements.txt` 只列了 `fastapi/uvicorn/sqlalchemy/pydantic/pydantic-settings/PyJWT`，
> 实际还依赖 `httpx`（`push_provider.py`）、`PyYAML`（契约工具）、`Pillow`（模拟器供流）。
> 换机器部署时请把这三项补进 `requirements.txt`，或按本文第 2.3 节逐项安装。

### 2.3 从零搭建（新机器）

```powershell
# 1) 契约 SDK（可编辑安装，改契约后无需重装）
pip install -e e:\AionUi_Projects\HuaWei_Fall-JEPA\common\sdk\python

# 2) 后端
cd e:\AionUi_Projects\HuaWei_Fall-JEPA\backend
pip install -r requirements.txt
pip install httpx pyyaml pillow

# 3) （可选）UI 自动化验证
pip install playwright
#   不要执行 playwright install chromium；直接使用本机 Edge：
#   p.chromium.launch(channel="msedge", headless=True)

# 4) 配置（可选，不建 .env 时全部走 config.py 默认值）
copy .env.example .env

# 5) 启动
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# 开发期可加 --reload（本机当前未加，改代码后需手动重启）
```

### 2.4 当前本机运行状态（截至文档更新时）

| 进程 | 端口 | 命令 |
|---|---|---|
| 云端后端 | 8000 | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning` |
| Edge 模拟器（含 MJPEG 供流） | 9100 | `python simulator/simulator.py --devices 4 --interval 2 --rounds 5 --keep-alive --anomaly-rate 0.15 --offline-every 12 --offline-ticks 2 --pc-every 2 --mobile-every 3 --command-fail-rate 0.2` |

- 后端启动目录必须是 `backend/`：`settings.database_url` 默认 `sqlite:///./falljepa.db` 是**相对路径**，
  在项目根目录启动会创建一个空的 `falljepa.db`。
- 模拟器持续产生告警与通知，控制台角标会一直增长；做干净演示前可先停掉模拟器。
- 数据库文件：`backend/falljepa.db`（约 36 MB，WAL 模式，同时存在 `-wal`/`-shm`）。

### 2.5 数据库重置 / 重新初始化

```powershell
# 停掉后端后删除（会丢失全部演示数据）
Remove-Item backend\falljepa.db, backend\falljepa.db-wal, backend\falljepa.db-shm -ErrorAction SilentlyContinue
# 重启后端：create_all 建表 + seed 演示机构/账号
```

> 本地没有 Alembic：`Base.metadata.create_all` 只会**建新表**，不会给老表加列。
> `app/db.py::ensure_legacy_columns()` 对少数历史表做轻量 `ALTER TABLE` 兼容。
> 新增模型字段时，要么删库重建，要么把兼容 ALTER 加进这个函数。

---

## 3. 目录结构与职责

```text
HuaWei_Fall-JEPA/
├── backend/                     # 云端服务（主战场）
│   ├── app/
│   │   ├── main.py              # 路由注册、建表、seed、后台任务、trace 中间件、控制台/图标路由
│   │   ├── config.py            # pydantic-settings 全量配置
│   │   ├── db.py                # engine/session、SQLite WAL、老库补列
│   │   ├── models.py            # 32 张 ORM 表
│   │   ├── serializers.py       # ORM -> 契约 JSON
│   │   ├── deps.py              # 认证、角色、组织/照护范围
│   │   ├── security.py          # JWT 双令牌、密码哈希
│   │   ├── device_auth.py       # X-Device-Token
│   │   ├── errors.py            # AppError + 统一错误信封 + 拒绝留痕
│   │   ├── response.py          # ok() 成功信封
│   │   ├── trace.py             # ContextVar trace_id
│   │   ├── audit.py             # 独立会话写审计
│   │   ├── events_bus.py        # 进程内 Pub/Sub（WebSocket）
│   │   ├── seed.py              # 演示机构/房间/账号
│   │   ├── message_handler.py   # 设备消息路由与处理
│   │   ├── alarm_rules_service.py  # 规则匹配、冷却、超时升级循环
│   │   ├── notification_service.py # 通知 Outbox、多设备扇出、偏好、聚合、派发循环
│   │   ├── push_provider.py     # Mock 推送适配
│   │   ├── ota_service.py       # 模型 OTA 状态机
│   │   ├── live_session.py      # 实时预览会话状态与超时扫描
│   │   ├── history_service.py   # 风险/运行状态抽样与保留期清理
│   │   ├── storage.py           # 本地对象存储 + HMAC 签名 URL
│   │   ├── routers/             # 20 个路由模块（见 §6）
│   │   └── static/
│   │       ├── index.html       # 内置控制台（单文件）
│   │       ├── favicon.svg / favicon.ico
│   ├── storage/recordings/      # 本地模拟 OBS 的录像文件
│   ├── falljepa.db              # SQLite（运行时生成）
│   ├── requirements.txt
│   ├── .env.example             # 配置模板（当前未创建 .env）
│   └── README.md                # 功能与接口细节（首要参考）
├── simulator/
│   ├── simulator.py             # Edge 模拟器（心跳/遥测/风险/事件/命令/OTA/实时预览/移动端通知与更新）
│   ├── live_server.py           # 9100 MJPEG 供流
│   ├── mock_clients.py          # PC / Mobile / RBAC 模拟客户端
│   ├── live_recordings/         # 模拟器侧录像
│   └── README.md
├── common/
│   ├── contracts/               # 唯一真相源：openapi / asyncapi / json-schema / enums / errors / 文档
│   └── sdk/python/              # 由契约生成的 Pydantic SDK（不手改）
├── .trae/documents/             # 早期实施计划（设备与事件 P0、实时视频方案）
├── .screenshots/.tmp/           # 工具临时目录（可忽略）
├── _verify_live.py              # 遗留的临时验证脚本（标注「验证后删除」，可清理）
├── Fall-JEPA_B角色完整工作清单_v1.0.md  # 需求/工作清单基线
└── HANDOVER.md                  # 本文
```

---

## 4. 请求链路与后台任务

### 4.1 一次请求的完整链路

```text
HTTP
 → trace_middleware：生成 trace_id（ContextVar），响应头 X-Trace-Id
 → 路由依赖：get_current_user（Bearer）/ ensure_device_token（X-Device-Token）/ require_roles
 → 业务处理：SQLAlchemy Session（get_db）
 → ok(data) → {success:true, data, trace_id}
 异常：AppError → {success:false, error:{code,message}, trace_id}，同时写 DENIED 审计
```

### 4.2 后台任务（lifespan 启动，随进程退出取消）

| 任务 | 周期 | 作用 |
|---|---|---|
| `escalation_loop` | 15s | 告警超时升级（规则配置的单级升级） |
| `live_session_loop` | 15s | 实时预览会话超时结算 |
| `history_cleanup_loop` | 3600s | 删除超过 7 天的风险/运行状态采样 |
| `dispatch_loop` | 2s | 通知 Outbox：物化投递行、逐设备发送、重试、回执聚合 |

> 模型 OTA 超时、部署状态是**懒结算**（查询/轮询时刷新），没有独立调度器。

### 4.3 实时推送

- `events_bus` 是进程内队列：非系统管理员按 `organization_id` 过滤，家属再按 `resident_id` 过滤。
- 领域事件：`ALARM_CREATED` / `ALARM_UPDATED` / `ALARM_ESCALATED` / `COMMAND_CREATED` / `COMMAND_UPDATED` /
  `DEPLOYMENT_UPDATED` / `APP_RELEASE_UPDATED`。
- 控制台 WS 地址：`ws://127.0.0.1:8000/api/v1/ws/stream?token=<access_token>`。
- 多实例部署时需把 `events_bus` 换成 Redis Pub/Sub。

---

## 5. 数据模型（32 张表）

按领域分组（表名即 `__tablename__`）：

| 领域 | 表 | 说明 |
|---|---|---|
| 设备与风险 | `devices` `risk_state` `risk_samples` `device_runtime_samples` | 设备台账；每设备最新风险；风险/运行状态历史采样 |
| 事件与录像 | `events` `recordings` | 事件幂等（event_id 唯一）；一事件一段录像 |
| 实时视频 | `live_sessions` `live_session_viewers` | 共享会话 + 观看者；最后一人离开结束 |
| 告警 | `alarms` `alarm_actions` `alarm_rules` | 告警状态机；只追加的处置动作；按机构规则 |
| 命令 | `commands` | 下行命令与回执 |
| 模型 OTA | `models` `deployments` `deployment_tasks` | 版本、部署任务、逐设备任务 |
| 移动端 App | `app_releases` `app_installs` `app_install_daily` | 版本发布（平台/渠道/灰度/强制）；安装台账；按天聚合趋势 |
| 账号权限 | `users` `refresh_tokens` `revoked_tokens` | 用户、Refresh 轮换、吊销表 |
| 组织主数据 | `organizations` `rooms` `residents` | 机构 / 房间 / 住户档案 |
| 家属 | `care_relationships` `family_applications` `invite_codes` | 照护关系、开户申请、邀请码（只存哈希） |
| 审计 | `audit_logs` | 业务动作 + 拒绝留痕 |
| 通知推送 | `push_tokens` `notifications` `notification_deliveries` `notification_preferences` | 设备 Token；通知 Outbox；逐设备投递；偏好/免打扰 |

关键约束（二次开发时不要破坏）：

- `events.event_id` 唯一 → 摄入幂等；`alarms.event_id` 唯一 → 一事件一告警。
- `notifications(user_id, dedupe_key)` 唯一 → 重复触发不重复通知。
- `notification_deliveries(notification_id, token_id)` 唯一 + `provider_message_id` 唯一 → 回执可精确定位。
- `app_releases(platform, channel, version, build_number)` 唯一；`app_installs.install_key` 唯一；
  `app_install_daily` 以「组织 + 平台 + 渠道 + 版本 + 构建号 + 日期」唯一。
- `refresh_tokens` / `invite_codes` 只存哈希，不存明文。

---

## 6. API 索引（75 个 path，详见 `common/contracts/openapi/openapi.yaml`）

路由注册顺序见 `backend/app/main.py`，全部挂在 `/api/v1`（health 除外）：

| 模块（文件） | 主要端点 | 说明 |
|---|---|---|
| `health.py` | `GET /health` `GET /ready` | 探针 |
| `auth.py` | `/auth/login` `/refresh` `/logout` `/register-by-invite` `/activate` | JWT 双令牌、家属注册/激活 |
| `ingest.py` | `POST /ingest/device/{id}/messages` | 设备消息（9 类，见 §7.1） |
| `devices.py` | `/devices` CRUD、`risk-history`、`status-history`、`live-sessions` | 设备台账与历史 |
| `events.py` `recordings.py` | 事件查询、录像上传/播放/删除 | 内存元数据 + 本地对象存储 |
| `live_sessions.py` | 预览会话申请/查询/离开/结束/Edge 轮询/ack/录像回传 | 共享会话 |
| `alarms.py` `alarm_rules.py` | 告警列表/详情/四步处置；规则 CRUD | 状态机 + 冷却/升级 |
| `commands.py` | 下发命令、设备轮询、命令记录 | 下行模拟 |
| `models.py` | 模型登记/发布/回滚/部署记录/设备轮询 | OTA |
| `app_releases.py` | App 版本登记/发布/下线/提醒、更新检查、安装上报/明细/统计/趋势 | 移动端 App 管理 |
| `notifications.py` | Token、通知列表/未读/已读/点击/重发、偏好、推送统计、回执 | 通知与推送 |
| `mock_push.py` | `/mock-push/send` `/mock-push/messages` | 本地 Mock 服务商 |
| `stream.py` | `WS /ws/stream` | 实时推送 |
| `audit_logs.py` | `GET /audit-logs` | 审计查询 |
| `users.py` `organizations.py` `residents.py` `family.py` | 账号、机构/房间、住户、家属开户 | 主数据 |

响应信封（所有 REST）：

```json
// 成功
{"success": true, "data": {}, "trace_id": "..."}
// 失败
{"success": false, "error": {"code": "AUTH_FORBIDDEN", "message": "无权执行该操作"}, "trace_id": "..."}
```

---

## 7. 关键业务流程

### 7.1 设备消息摄入（`message_handler.py`）

- 入口：`POST /api/v1/ingest/device/{device_id}/messages`，Header `X-Device-Token`（`INGEST_AUTH_TOKEN` 为空时本地放行）。
- 9 种 `message_type`：`HEARTBEAT` `DEVICE_STATUS` `TELEMETRY` `RISK_UPDATE` `EVENT_CREATED`
  `COMMAND`(下行) `COMMAND_RESULT` `MODEL_UPDATE`(下行) `UPDATE_RESULT`。
- 设备首次出现会自动建号（归入 `BOOTSTRAP_ORGANIZATION_ID`）；`event_id` 幂等。
- `RISK_UPDATE` 乱序保护：`inferred_at` 早于当前值直接丢弃（`risk_update_stale`）。

### 7.2 告警链路

```text
EVENT_CREATED → 规则匹配（等级下限 + 最小风险 + 冷却）
  → 建 alarms + alarm_actions(CREATED) + 通知 Outbox + WS ALARM_CREATED
  → 处置：assign → acknowledge → in_progress → resolve（不跳级、不回退、幂等）
  → 超时未确认：escalation_loop 升级到机构/系统管理员 + WS ALARM_ESCALATED
```

### 7.3 通知与推送（`notification_service.py`）

```text
业务事务内写 notifications(PENDING)                     ← Outbox，不丢任务
  → dispatch_loop(2s) 物化 notification_deliveries（每个 ACTIVE Token 一行）
      · 无 Token / 命中静音类型 / 命中静音等级 / 免打扰 → SKIPPED（channel=INAPP，站内仍可读）
      · 正常 → 逐台 send_push → ACCEPTED + provider_message_id
  → Mock 服务延迟 2s 回调 /push/receipts → DELIVERED
  → 通知状态 = 投递行聚合（任一送达 ACCEPTED；全部送达 DELIVERED；全部失败 FAILED；点击 CLICKED）
```

- 通知类型：`ALARM_CREATED` / `ALARM_ESCALATED` / `DEVICE_OFFLINE` / `APP_UPDATE`。
- 接收人：告警按「角色 + 照护关系 + 等级」；`APP_UPDATE` 按安装台账（同平台同渠道、版本低于新版本）。
- 偏好：`GET/PUT /notification-preferences`，静音类型/等级 + 免打扰小时（本地时区，支持跨零点）。
- 运维：`GET /push/stats`、`POST /notifications/{id}/resend`；控制台通知中心可重发、看健康度。
- 回执接口只认 `X-Push-Secret`，不接受用户令牌；状态只前进，重复回执幂等。

### 7.4 模型 OTA（`ota_service.py`）

```text
登记模型 → 发布（整包/灰度）→ Edge 轮询 /devices/{id}/model-updates/pending（PENDING→SENT）
→ Edge 回传 UPDATE_RESULT → SUCCESS/FAILED → 聚合部署状态（10 分钟超时 TIMEOUT，懒结算）
→ 回滚 = 以更早版本重新下发，全部成功终态 ROLLED_BACK
```

### 7.5 移动端 App 管理与更新（`app_releases.py`）

```text
登记版本（平台 ANDROID/IOS + 渠道 STABLE/BETA + 版本 x.y.z + 构建号 + 包地址/SHA256/大小）
 → 发布：同平台同渠道旧 PUBLISHED 自动 WITHDRAWN；可设灰度%、强制更新、最低支持版本
         同时给「仍在使用旧版本」的用户写 APP_UPDATE 站内通知
 → App GET /app-updates/check（公开）：NEW_VERSION / FORCE_UPDATE / BELOW_MIN_SUPPORTED
          / ROLLOUT_HOLD / FORCED_DOWNGRADE / UP_TO_DATE
 → App POST /app-installs（登录后）：按 install_key upsert，返回更新提示，并累计当日趋势
 → 控制台：版本表、近 7 天上报趋势、安装分布、设备明细、提醒更新、下线
```

- 灰度分桶：`sha256(platform|channel|install_key) % 100 < rollout_percent`，同一设备结果固定；
  未带 `install_key` 视为全量；强制更新/低于最低支持不受灰度限制。
- 回滚：重新发布旧版本默认不降级，只有开启强制更新才返回 `FORCED_DOWNGRADE`。
- 提醒去重：发布通知按版本去重；`/remind` 按天去重（同一天重复点击 `notified_users=0`）。

### 7.6 实时视频与录像

- 云端只签短期 HMAC token 并维护会话状态；视频由 Edge（9100 MJPEG）直供，多人共享一路流。
- 录像：签名直传本地目录 → 完成回调 → 播放签名 URL；一事件最多一段录像。

---

## 8. 认证与权限

| 账号 | 密码 | 角色 | 说明 |
|---|---|---|---|
| `admin` | `Admin@12345`（`BOOTSTRAP_ADMIN_PASSWORD`） | SYSTEM_ADMIN | 全局；模型/App/机构管理 |
| `orgadmin` | `Demo@12345` | ORGANIZATION_ADMIN | 本组织全部 + 处置 + 命令 + 规则 + App 只读 |
| `staff` | `Demo@12345` | CARE_STAFF | 本组织数据 + 告警处置；不能下发命令 |
| `viewer` | `Demo@12345` | VIEWER | 本组织只读 |
| `family` | `Demo@12345` | FAMILY | 需绑定住户；未绑定时为空 |

- JWT：HS256，Access 30 分钟、Refresh 7 天且每次轮换；复用旧 Refresh 会撤销该用户全部 Refresh。
- 设备侧独立令牌：`X-Device-Token`（与用户 JWT 分离）。
- 共享密钥：`X-Push-Secret`（Mock 推送/回执）、`LIVE_SECRET`（预览 token）、`STORAGE_SECRET`（录像签名）。
- 归属过滤在服务端：非系统管理员按 `organization_id`；FAMILY 再按 `ACTIVE` 照护关系；
  单资源越权统一 404，避免用状态码探测。
- 控制台按钮按角色隐藏，但**权限只以服务端为准**。

---

## 9. 控制台（`backend/app/static/index.html`）

- 入口：`http://127.0.0.1:8000/`，登录后单页切换；`PAGE_META` + `switchPage` 控制标题与权限。
- 页面：总览、设备（详情/历史/实时预览/回放）、事件、告警、告警规则、模型、移动端 App、家属开户、用户管理、
  组织与房间、审计日志、通知中心（顶栏铃铛）。
- 主题：深/浅色切换，存 `localStorage`。

前端约定（改代码必读）：

- `api(path, {method, body})` 自动带 Bearer、解析 `{success,data}`、401 时尝试刷新。
- `esc(value)` 用于文本；**空串会渲染成「—」**，表单 `value` 必须用 `escAttr(value)`（新增于 App 发布弹窗）。
- 事件委托集中在 `document.addEventListener("click")`：新增按钮写 `data-action="xxx"` 并在该处分发。
- 弹窗：`openModal(modalHead(title) + html, wide)`；`closeModal()`；表单字段用 `.field` 结构。
- 表格：`<div class="table-wrap">` + 原生 `<table>`；徽标 `.badge ok|warn|bad|gray`；统计卡 `statCard()`。
- 新增页面清单：侧栏 `nav-item` → `<section id="page-xxx">` → `PAGE_META` → `switchPage` 权限 → `reloadPage`
  → 权限函数里显隐导航 → 点击分发里注册 `data-action`。

---

## 10. 配置项（`config.py` / `.env.example`）

| 分组 | 关键项 | 默认 / 说明 |
|---|---|---|
| 应用 | `APP_NAME` `DEBUG` | Fall-JEPA Cloud / true |
| 数据库 | `DATABASE_URL` | `sqlite:///./falljepa.db`；切 PG 改这里 |
| 认证 | `JWT_SECRET` `ACCESS_TOKEN_TTL_MINUTES` `REFRESH_TOKEN_TTL_DAYS` | 开发默认值；生产必须替换 |
| 设备鉴权 | `INGEST_AUTH_TOKEN` | 空 = 本地不校验 |
| 演示数据 | `BOOTSTRAP_DEMO_USERS` `BOOTSTRAP_ORGANIZATION_ID` `BOOTSTRAP_ADMIN_PASSWORD` | 仅用户表为空时生效 |
| 告警 | `ALARM_ESCALATION_INTERVAL_SECONDS` | 15s |
| 历史 | `RISK_SAMPLE_INTERVAL_SECONDS` `RUNTIME_SAMPLE_INTERVAL_SECONDS` `HISTORY_RETENTION_DAYS` | 5s / 5s / 7 天 |
| 录像 | `STORAGE_DIR` `STORAGE_SECRET` `UPLOAD_URL_TTL_SECONDS` `PLAYBACK_URL_TTL_SECONDS` `RECORDING_MAX_BYTES` | 本地目录模拟 OBS |
| 实时视频 | `LIVE_STREAM_BASE_URL` `LIVE_SECRET` `LIVE_SESSION_TTL_SECONDS` `LIVE_TOKEN_TTL_SECONDS` | 与模拟器共用 `LIVE_SECRET` |
| 推送 | `PUSH_PROVIDER` `PUSH_MOCK_URL` `PUSH_SECRET` `PUSH_DISPATCH_INTERVAL_SECONDS` `PUSH_MAX_ATTEMPTS` `PUSH_RETRY_BACKOFF_SECONDS` `PUSH_MOCK_DELIVERY_DELAY_SECONDS` | Mock 回环 + 重试策略 |
| 时区 | `PUSH_TIMEZONE` `PUSH_UTC_OFFSET_HOURS` | Asia/Shanghai；无 tzdata 时退固定 +8 |

> `.env` 当前不存在，全部使用默认值。新增配置项时同时更新 `config.py`、`.env.example`、README。

---

## 11. 开发约定（团队规范）

1. **契约先行**：跨端字段/接口/枚举/错误码先改 `common/contracts`，再改实现；改契约后重跑
   `python common/sdk/python/generate.py`（生成产物不手改）。
2. **统一信封**：成功 `{success,data,trace_id}`、失败 `{success,error{code,message},trace_id}`；不要返回裸 JSON。
3. **审计**：写操作与拒绝走 `record(...)`；拒绝由 `errors.py` 统一落库，禁止各路由自己拼。
4. **权限**：认证 + 角色 + 归属三层都在服务端；跨组织按 404。
5. **时间**：API 对外统一 UTC 毫秒；库里 `DateTime(timezone=True)`；本地展示用毫秒转本地时间。
6. **命名**：snake_case；ID 用 UUID 字符串（`String(36)`）；时间字段按语义命名，不叫 `timestamp`。
7. **状态机**：告警不回退不跳级；通知/部署只前进；幂等由唯一约束 + 状态判断共同保证。
8. **中文注释**：解释「为什么」，不要逐行翻译代码；新增模块顶部写设计意图。

---

## 12. 本地验证方法（重要的工程习惯）

### 12.1 接口验证

- 后端已启动时，用 `httpx` 写一次性脚本（放在 `%TEMP%`，**不要提交到仓库**），流程：
  登录 → 造数据 → 断言 → **清理测试数据**。
- 常用清理标记：`verify-*`（Token / install_key）、`release_notes="verify-*"`、通知标题「验证通知*」。
- 示例骨架：

```python
import httpx
BASE = "http://127.0.0.1:8000/api/v1"
tok = httpx.post(f"{BASE}/auth/login", json={"username": "admin", "password": "Admin@12345"}).json()["data"]["access_token"]
h = {"Authorization": f"Bearer {tok}"}
assert httpx.get(f"{BASE}/app-releases", headers=h).status_code == 200
```

### 12.2 控制台 UI 验证

- 用 Playwright + 本机 Edge，**不要下载 chromium**：

```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    page = b.new_page(viewport={"width": 1440, "height": 960})
    page.on("console", lambda m: print(m.type, m.text) if m.type == "error" else None)
    page.goto("http://127.0.0.1:8000/", wait_until="networkidle")
    page.fill("#username", "admin"); page.fill("#password", "Admin@12345")
    page.click("#login-submit")
    page.wait_for_selector("#app-view:not(.hidden)")
```

- 常用选择器：`[data-action="nav"][data-page="apps"]`、`#apps-table`、`#modal-root .modal`。
- 弹窗关闭是异步的：提交后 `wait_for_selector("#modal-root .modal", state="detached")` 再操作页面。
- 已知唯一无害的 console error 是 `/favicon.ico`（已修复；如仍出现是浏览器缓存，硬刷新）。

### 12.3 模拟器联调

```powershell
# Edge：持续告警 + 实时预览（当前本机正在跑）
python simulator/simulator.py --devices 4 --interval 2 --rounds 5 --keep-alive --offline-every 12 --pc-every 2 --mobile-every 3

# PC 端完整处置链
python simulator/mock_clients.py --mode pc

# Mobile：WebSocket 收告警
python simulator/mock_clients.py --mode mobile --seconds 15

# 权限用例（12 项）
python simulator/mock_clients.py --mode rbac

# 移动端 App：登录 + 注册推送 Token + 上报安装 + 检查更新 + 轮询通知
python simulator/simulator.py --mobile-user staff --mobile-only --mobile-auto-click --mobile-poll 2 `
  --mobile-app-version 1.0.0 --mobile-build 1
```

> 模拟器默认连接 `127.0.0.1:8000`；`--host/--port` 可改。实时预览需 `LIVE_SECRET` 与后端一致。

---

## 13. 已知坑与注意事项（踩过的）

1. **Python 3.14 无 tzdata**：`ZoneInfo("Asia/Shanghai")` 会抛 `ZoneInfoNotFoundError`。
   代码已统一走 `notification_service._local_zone()`，缺失时退回 `PUSH_UTC_OFFSET_HOURS`。
   新增时区逻辑请复用，不要直接 `ZoneInfo`。
2. **SQLite 读出来是 naive datetime**：不要和 `datetime.now(timezone.utc)` 直接比较/`max()`，会抛
   `can't compare offset-naive and offset-aware`。要么用 SQL 比较，要么用 `local_date_of()` 统一转换。
3. **相对路径数据库**：必须在 `backend/` 启动 uvicorn，否则会在项目根创建空库（本机曾误生成）。
4. **老库加列**：`create_all` 不 ALTER；新增列要么删库，要么写进 `ensure_legacy_columns()`。
5. **WAL 文件**：本机出现过外部工具把 `__pycache__` / `-wal` 移入回收站的情况；若刚写入的数据「消失」，
   先确认不是文件被清理，再考虑重启后端。
6. **requirements 不全**：`httpx` / `pyyaml` / `pillow` 没写进 `backend/requirements.txt`（见 §2.2）。
7. **推送回环**：`PUSH_MOCK_URL` 指向本服务的 `/api/v1/mock-push`，派发器用 `asyncio.to_thread` 调同步 httpx，
   避免同事件循环自等待死锁。
8. **控制台 `esc("")` 返回「—」**：只用于展示；表单值用 `escAttr`。
9. **模板块路由顺序**：同前缀的静态路径（如 `/app-installs/stats`、`/app-installs/trend`）与无动态段路径不冲突；
   以后加 `/app-installs/{id}` 时要把它放到静态路径之后。
10. **模拟器持续造数**：控制台角标/通知会一直增长；演示前停模拟器并清理测试数据。
11. **临时脚本不要留在仓库**：根目录 `_verify_live.py` 是遗留脚本（文件头已注明「验证后删除」），
    可删除；`.screenshots/.tmp/`、`__pycache__` 也应忽略。
12. **没有 Git**：改动无版本可回退，建议接手第一件事就是 `git init` + 提交当前基线。

---

## 14. 继续开发建议（按优先级）

1. **工程化**：初始化 Git；补全 `requirements.txt`；引入 Alembic；加 pytest + 最小 CI。
2. **真实推送**：`push_provider.py` 增加 APNs / FCM / 华为 Push 适配（保持 `send_push` 接口不变），
   回执端点已有，无需改业务。
3. **多实例**：`events_bus` 换 Redis Pub/Sub；推送派发加分布式锁（当前单实例）。
4. **数据库**：SQLite → PostgreSQL（改 `DATABASE_URL` 即可，注意 `ensure_legacy_columns` 只对 SQLite 生效）。
5. **传输层**：设备摄入/下行命令/OTA 轮询替换为 IoTDA/MQTT（`asyncapi.yaml` 已定义 9 个 Topic）。
6. **对象存储**：`storage.py` 换 OBS/S3 预签名；录像/回放接口语义不变。
7. **App 管理增强**：组织定向灰度、定时自动扩量、版本详情对比、安装趋势保留期清理（`app_install_daily` 目前不清理）。
8. **告警规则**：「持续 N 秒高风险」可基于 `risk_samples` 聚合；多级升级与「暂时无法处理」。
9. **账号体系**：重置密码、撤销照护关系、跨组织迁移。
10. **控制台拆分**：单文件 4.6k 行已接近维护上限，可按页面拆分为静态模块（仍无需构建）。

---

## 15. 交接验收清单（接手后建议依次执行）

1. `python --version` → 3.14.x；`pip show falljepa-contracts` → editable 指向 `common/sdk/python`。
2. 在 `backend/` 启动 uvicorn；`GET /health`、`GET /ready` 返回成功。
3. 浏览器打开 `http://127.0.0.1:8000/`，用 5 个演示账号分别登录，确认角色可见性。
4. 启动 `simulator.py --devices 4 --interval 2 --rounds 5 --keep-alive`，观察设备/事件/告警/实时预览。
5. 打开通知中心：注册 Token（或用移动端模拟器）→ 触发告警 → 观察 `ACCEPTED → DELIVERED`。
6. App 页：登记一个版本 → 发布 → 用 `--mobile-app-version` 较低版本跑模拟器 → 看到「发现更新」。
7. 跑 `python simulator/mock_clients.py --mode rbac`，确认 12 项权限用例通过。
8. `python common/sdk/python/generate.py` 后确认无产物差异；`common/contracts/openapi/openapi.yaml` 可正常解析。

---

## 16. 快速命令卡片

```powershell
# 后端
cd e:\AionUi_Projects\HuaWei_Fall-JEPA\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 健康检查
Invoke-RestMethod http://127.0.0.1:8000/health

# 停掉占用 8000 的进程
$c = Get-NetTCPConnection -LocalPort 8000 -State Listen; if ($c) { Stop-Process -Id $c.OwningProcess -Force }

# 重建数据库（演示数据会丢）
Remove-Item falljepa.db, falljepa.db-wal, falljepa.db-shm -ErrorAction SilentlyContinue

# 重新生成契约 SDK
cd ..\common\sdk\python; python generate.py
```

如需更细的模块说明，优先读 `backend/README.md` 对应章节；契约字段以 `common/contracts/openapi/openapi.yaml`
与 `common/contracts/asyncapi/asyncapi.yaml` 为准。
