# Fall-JEPA 云端后端（本地部署版）

云端服务（成员 A）的 FastAPI 实现，本地零外部依赖可跑：SQLite + 进程内推送 + REST 摄入。
Edge / PC / Mobile 三端均可用模拟器替代，跑通「登录 → 上报 → 告警 → 查看 → 处置 → 命令回执」全流程。

## 启动

```bash
# 1. 安装依赖（含契约 SDK）
pip install -e ../common/sdk/python
pip install -r requirements.txt

# 2. （可选）复制配置
cp .env.example .env

# 3. 启动
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

默认 SQLite（`falljepa.db`），切 PostgreSQL 改 `.env` 的 `DATABASE_URL`。
表结构变更后需删除本地 `falljepa.db` 重启重建（Alembic 迁移在 S1 接入）。

## 控制台页面

浏览器打开 <http://127.0.0.1:8000/> 即是内置控制台（单文件静态页，无需前端构建）：

- 登录页提供 5 个演示账号一键填充，登录后进入总览。
- 总览：设备在线/待处置告警/今日事件/高风险设备统计，设备风险进度条、实时动态（WebSocket）、待处置告警。
- 设备：状态、类型、风险、最后心跳；管理员可登记设备、改名并绑定房间，可删除（逻辑停用，历史事件与告警保留），可下发 PING / RESTART_INFERENCE / UPDATE_CONFIG，并查看命令记录与回执进度；
  「类型」列展示接入端形态（Edge / PC / 移动端）与平台，来自设备心跳上报的 `device_type` / `platform`，未上报前显示「未上报」；
  登记设备时可声明 `device_type`（默认 EDGE），心跳上报后会覆盖为设备自报值；
  所有角色可打开「详情」弹窗查看设备号、状态、最新风险、房间、机构、接入类型、型号与版本、上报帧率与最后心跳，管理员在弹窗内直接改名 / 改机构 / 改绑房间；
  详情弹窗同时展示「风险历史（近 60 分钟）」折线与 CPU / GPU / 内存 / 磁盘可用 / 队列深度 / 帧率的运行状态与近 60 分钟趋势；
  管理员 / 护理人员可对在线设备打开「实时预览」：先选分辨率（360p / 480p / 720p）、帧率（5 / 8 / 15）与画质（低 / 中 / 高），
  弹窗内直连 Edge 的 MJPEG 画面，显示会话状态、观看人数与剩余时长；同一设备多人共享一路流，关闭弹窗仅退出当前观看者；
  设备详情弹窗的「最近预览」可查看最近会话，并对已留存录像执行「回放」（进度 / 倍速 / 暂停）或「下载」。
- 事件 / 告警：按等级、状态筛选；告警支持抢单 → 确认收到 → 到场处理 → 关闭（选择处置结论 + 备注）全流程操作，
  列表与详情展示房间名、实际操作用户与响应/处理耗时；重复点击按幂等返回当前状态；
  事件详情展示「风险曲线（事件前后 5 分钟）」，由历史采样按 10 秒峰值降采样后绘制。
- 告警规则：机构管理员维护触发等级、最小风险、重复冷却与超时升级策略（升级到机构/系统管理员），
  支持启停，不提供物理删除；超时未确认的告警在列表/详情与实时推送中标记「已升级」。
- 模型：系统管理员登记模型版本（版本号、下载地址、SHA-256、体积、最低 Edge 版本、数据集与指标），
  对在线设备整包发布或按灰度比例发布，可回滚到更早的历史版本；「部署记录」展示每次发布 / 回滚的
  目标数、成功 / 失败 / 待执行数，点开可看逐设备状态、来源版本与失败原因，OTA 回执经 WebSocket 实时刷新。
- 移动端 App：系统管理员登记 Android / iOS 安装包版本（版本号 + 构建号、渠道、下载地址、SHA-256、大小、
  更新说明），按灰度比例发布、设置强制更新与最低支持版本，或下线当前版本；发布时自动给仍在使用旧版本的
  用户发站内 + 推送通知，可再次「提醒更新」；「近 7 天版本上报」展示每日活跃安装与版本构成，
  「安装分布」按平台 / 版本展示安装量与占比并标出待更新数量，点开可看具体账号与设备明细。
- 审计日志：仅 SYSTEM_ADMIN / ORGANIZATION_ADMIN 可见，按结果与动作筛选；
  「客户端」列记录请求端形态（`console-pc` / `console-mobile` / `edge-agent`），来自请求头 `X-Client-Type`，
  控制台按窄屏或触控主指针自动声明，仅用于展示与审计，不参与权限判断。
- 家属开户：机构管理员生成邀请码、审批开户申请并拿到一次性激活码；登录页提供「邀请码注册 / 提交申请 / 激活账号」三个家属自助入口。
- 家属登录后自动收敛视角：隐藏设备与审计入口，总览改为「绑定住户」卡片并提示已绑定的住户，只展示该住户的事件与告警。
- 用户管理：机构管理员管理本组织员工账号（新建、改角色、停用/启用），系统管理员可见全局。
- 组织与房间：系统管理员维护机构（新建、改名、启停），机构管理员维护本机构房间（新建、改名、楼层、启停）；
  房间是住户档案 `room_id` 的可选来源。
- 深色 / 浅色主题可一键切换（登录页右上角与顶部工具栏），选择保存在 `localStorage`，刷新后保持。
- 按钮按角色渲染：CARE_STAFF 无命令下发入口，VIEWER/FAMILY 无处置入口；所有校验仍由服务端兜底。

## 认证与权限

JWT 双令牌（HS256）：Access 30 分钟、Refresh 7 天，Refresh 每次刷新轮换，
复用旧 Refresh 会被识别并撤销该用户全部 Refresh Token；登出立即吊销当前 Access。

演示账号（首次启动且用户表为空时创建，密码可在 `.env` 覆盖）：

| 账号 | 密码 | 角色 | 说明 |
|---|---|---|---|
| `admin` | `BOOTSTRAP_ADMIN_PASSWORD`（环境变量） | SYSTEM_ADMIN | 全局可见，唯一可跨组织查看 |
| `orgadmin` | 见 `backend/app/seed.py` | ORGANIZATION_ADMIN | 本组织全部数据 + 告警处置 + 命令下发 |
| `staff` | 见 `backend/app/seed.py` | CARE_STAFF | 本组织数据 + 告警处置，**不能下发命令** |
| `viewer` | 见 `backend/app/seed.py` | VIEWER | 本组织只读 |
| `family` | 见 `backend/app/seed.py` | FAMILY | 需绑定居户；未绑定时结果为空（不报错） |

权限过滤全部在服务端完成：非系统管理员的列表查询按 `organization_id` 收敛，
单资源越权统一返回 404（避免用状态码探测资源存在性）。
FAMILY 额外叠加「照护关系」收敛，见下节。

## 家属开户

家属不开放自主注册，必须先由机构侧授予「与某个住户的照护关系」，两条通道最终都落到
`care_relationships`（`status=ACTIVE`）：

```text
通道 A（邀请码）
  机构管理员 POST /family/invitations 生成一次性码（8 位，默认 7 天）
  → 家属 POST /auth/register-by-invite 提交码 + 账号密码
  → 服务端建 User(FAMILY) + CareRelationship，直接返回令牌

通道 B（申请审核）
  家属 POST /family-applications 提交 PENDING 申请（公开接口，此时不建号）
  → 机构管理员 GET /family-applications 查看，POST .../approve 或 .../reject
  → 通过时返回一次性激活码（默认 3 天），家属 POST /auth/activate 设置密码完成建号
```

- 邀请码 / 激活码只在响应中出现一次，库中仅存 SHA-256 哈希，用后即失效并记录 `used_by`。
- 审批前不创建任何用户，避免产生可登录但无授权的空账号。
- 密码策略：至少 8 位且同时包含字母与数字；用户名冲突返回 409。
- 开户动作全部留痕：`family_invitation.create`、`auth.register`、`family_application.create|approve|reject`、`auth.activate`。
- 数据范围：`/events`、`/alarms` 按绑定 `resident_id` 收敛，WebSocket 逐条比对住户；
  `/devices`、`/devices/{id}/commands` 对 FAMILY 直接 403；未绑定住户时结果为空。
- `GET /family/me/bindings` 供家属自查已绑定的住户，控制台据此展示「绑定住户」卡片。

## 审计日志

每次请求分配 `trace_id`，同时出现在响应体 `trace_id`、响应头 `X-Trace-Id` 与审计记录中，
可把「客户端看到的结果」和「服务端留痕」一一对上。

- 业务动作留痕：`auth.login` / `auth.refresh` / `auth.logout`、`alarm.assign|acknowledge|in_progress|resolve`、
  `command.create`、`audit.read`。
- 拒绝留痕：401 / 403 / 404 由统一异常处理写入，`result=DENIED`，`action` 为 `"METHOD /path"`，
  `detail` 带错误码与状态码（P-16：所有拒绝都必须可追溯）。
- 写入用独立会话提交，业务事务回滚不会丢审计；审计失败只记日志，不影响业务响应。
- SQLite 启用 WAL + `busy_timeout`，避免审计写库被请求会话的读事务阻塞。
- 查询权限：`SYSTEM_ADMIN` 全局，`ORGANIZATION_ADMIN` 仅本组织，其余角色 403；查询本身也写 `audit.read`。

## 端点

| 端点 | 说明 | 角色 |
|---|---|---|
| `GET /health` `GET /ready` | 存活 / 就绪探针 | 公开 |
| `POST /api/v1/auth/login` `/auth/refresh` `/auth/logout` | 登录 / 刷新 / 退出 | 公开 / 公开 / 需登录 |
| `POST /api/v1/ingest/device/{device_id}/messages` | 设备消息摄入（本地替代 IoTDA） | 设备令牌 |
| `GET /api/v1/devices` `POST /api/v1/devices` | 设备列表（分页/组织/房间/状态过滤，按名称、心跳、状态排序）/ 登记设备（设备号唯一） | 列表：除 FAMILY；登记：ADMIN / ORG_ADMIN |
| `GET /api/v1/devices/{id}` `PATCH /api/v1/devices/{id}` | 设备详情（含最新风险、运行状态快照与房间名）/ 改名、改绑房间或机构 | 详情：除 FAMILY；更新：ADMIN / ORG_ADMIN |
| `GET /api/v1/devices/{id}/risk-history` | 风险历史曲线：按 `minutes`（默认 60）与 `bucket_seconds`（默认 60）返回峰值降采样，单次最多 300 点 | 除 FAMILY |
| `GET /api/v1/devices/{id}/status-history` | 运行状态趋势：fps / CPU / GPU / 内存 / 磁盘 / 队列深度，每 bucket 取最后一条遥测 | 除 FAMILY |
| `DELETE /api/v1/devices/{id}` | 逻辑删除设备：置 `is_active=false` 并下线，列表默认隐藏，历史数据保留 | ADMIN / ORG_ADMIN |
| `GET /api/v1/events` `GET /api/v1/events/{event_id}` | 事件列表（组织/设备/房间/住户/等级/时间过滤）/ 详情（含关联告警处置时间线与录像元数据，FAMILY 按住户收敛） | 全部登录角色 |
| `POST /api/v1/events/{event_id}/recordings/upload-url` | 申请录像上传授权，返回短期签名直传地址（一个事件最多一段录像） | 设备令牌 |
| `PUT /api/v1/storage/recordings/{recording_id}?token=...` | 凭签名 URL 直传录像文件（只认签名/用途/有效期） | 签名 URL |
| `POST /api/v1/recordings/{recording_id}/complete` | 上传完成回调，校验文件已落盘、大小与摘要后置 `UPLOADED` | 设备令牌 |
| `GET /api/v1/events/{event_id}/video` `POST /api/v1/events/{event_id}/playback-url` | 查询录像元数据 / 申请短期播放地址（校验组织与照护范围并审计） | 全部登录角色 |
| `GET /api/v1/storage/recordings/{recording_id}?token=...` | 播放端点，凭短期签名 URL 返回文件（支持 Range 拖拽） | 签名 URL |
| `DELETE /api/v1/recordings/{recording_id}` | 删除录像：元数据置 `DELETED` + 删除对象文件 | ADMIN / ORG_ADMIN |
| `POST /api/v1/devices/{id}/live-sessions` | 申请实时预览会话（离线设备 409），可选画质预设 `{width,height,fps,quality}`；同设备共享会话，复用并加入观看者 | ADMIN / ORG_ADMIN / STAFF / FAMILY（仅绑定住户房间） |
| `GET /api/v1/devices/{id}/live-sessions?limit=5` | 设备最近预览记录（含录像状态 / 大小 / 时长与下载地址） | 同上 |
| `GET /api/v1/live-sessions/{id}` | 查询会话状态（过期懒置 `TIMEOUT`），含 `viewer_count` 与录像信息 | 申请者 / 观看者 / ADMIN、ORG_ADMIN |
| `POST /api/v1/live-sessions/{id}/leave` | 当前观看者离开；最后一人离开时会话 `ENDED`（`ALL_VIEWERS_LEFT`） | 观看者本人 |
| `POST /api/v1/live-sessions/{id}/end` | 强制结束会话，所有观看者一并退出（幂等） | 申请者 / ADMIN、ORG_ADMIN |
| `POST /api/v1/live-sessions/{id}/recording` | Edge 回传录像留存结果（`READY` / `FAILED`、大小、时长） | 设备令牌 |
| `GET /api/v1/devices/{id}/live-sessions/pending` | 模拟设备通道：Edge 轮询待接入预览会话 | 设备令牌 |
| `POST /api/v1/live-sessions/{id}/ack` | 设备确认接入 → `ACTIVE`，客户端开始直连拉流 | 设备令牌 |
| `GET /api/v1/alarms` `GET /api/v1/alarms/{alarm_id}` | 告警列表（组织/状态/等级/设备/时间过滤）/ 详情（房间名、实际处置动作时间线与耗时，FAMILY 按住户收敛） | 全部登录角色 |
| `POST /api/v1/alarms/{id}/assign` | 抢单 / 指派 / On My Way → ASSIGNED | ADMIN / ORG_ADMIN / STAFF |
| `POST /api/v1/alarms/{id}/acknowledge` | 确认收到 → ACKNOWLEDGED | 同上 |
| `POST /api/v1/alarms/{id}/in_progress` | 到场处理 → IN_PROGRESS | 同上 |
| `POST /api/v1/alarms/{id}/resolve` | 关闭告警 → RESOLVED（必须带 result） | 同上 |
| `GET /api/v1/alarm-rules` `POST /api/v1/alarm-rules` | 告警规则列表（组织/状态/等级/关键字）/ 新建（同机构重名 409） | ADMIN / ORG_ADMIN |
| `GET /api/v1/alarm-rules/{rule_id}` `PATCH /api/v1/alarm-rules/{rule_id}` | 规则详情 / 更新触发条件、冷却与升级策略、启停 | ADMIN / ORG_ADMIN |
| `POST /api/v1/devices/{id}/commands` | 下发命令（UPDATE_CONFIG / RESTART_INFERENCE / PING） | ADMIN / ORG_ADMIN |
| `GET /api/v1/devices/{id}/commands/pending` | 模拟下行通道：Edge 轮询取待执行命令 | 设备令牌 |
| `GET /api/v1/devices/{id}/commands` `GET /api/v1/commands/{id}` | 命令记录 / 状态 | 除 FAMILY |
| `GET /api/v1/models` `POST /api/v1/models` | 模型列表（生命周期过滤 + 分页）/ 登记模型版本（`x.y.z` 唯一，重复 409） | 列表：除 FAMILY；登记：ADMIN |
| `POST /api/v1/models/{id}/deploy` | 发布模型：`device_ids` + `canary_percent`（默认 100）；灰度置 `CANARY`，整包将其它 `PRODUCTION` 置 `DEPRECATED` | ADMIN |
| `POST /api/v1/models/{id}/rollback` | 回滚：以更早的历史版本为目标重新下发，当前版本置 `DEPRECATED` | ADMIN |
| `GET /api/v1/models/{id}/deployments` | 该模型的部署记录（成功 / 失败 / 待执行计数，超时懒结算） | 除 FAMILY |
| `GET /api/v1/deployments/{id}` | 部署详情：逐设备目标状态、来源版本、错误码与消息 | 除 FAMILY |
| `GET /api/v1/devices/{id}/model-updates/pending` | 模拟下行通道：Edge 轮询待执行模型更新（`PENDING → SENT`） | 设备令牌 |
| `GET /api/v1/app-releases` `POST /api/v1/app-releases` | App 版本列表（平台 / 渠道 / 状态过滤）/ 登记版本（`平台+渠道+版本+构建号` 唯一，重复 409） | 列表：ADMIN / ORG_ADMIN；登记：ADMIN |
| `POST /api/v1/app-releases/{id}/publish` `POST /api/v1/app-releases/{id}/withdraw` | 发布（同平台同渠道旧版本自动下线，支持灰度 / 强制更新 / 最低支持版本，并自动通知旧版本用户）/ 下线（不再提供更新） | ADMIN |
| `POST /api/v1/app-releases/{id}/remind` | 手动提醒待更新用户：对仍停留在旧版本的安装再发一次站内通知（同一天去重） | ADMIN |
| `GET /api/v1/app-updates/check` | 客户端更新检查：新版本 / 强制更新 / 最低支持 / 灰度拦截 / 强制降级（公开接口） | 公开 |
| `POST /api/v1/app-installs` `GET /api/v1/app-installs` `GET /api/v1/app-installs/stats` | 上报安装版本（按 `install_key` upsert）/ 安装明细（平台 / 渠道 / 版本 / 待更新筛选）/ 覆盖率与待更新数量 | 上报：需登录；明细与统计：ADMIN / ORG_ADMIN |
| `GET /api/v1/app-installs/trend` | 近 N 天版本上报趋势（按天聚合当日上报过的安装数） | ADMIN / ORG_ADMIN |
| `POST /api/v1/push-tokens` `GET /api/v1/push-tokens` `DELETE /api/v1/push-tokens/{token_id}` | 注册 / 刷新推送 Token（同账号多设备，Token 全局唯一）、本人 Token 列表、解绑置 `REVOKED`（明文 Token 不回传） | 需登录（仅本人） |
| `GET /api/v1/notifications` `GET /api/v1/notifications/unread-count` | 通知列表（投递状态 / 未读过滤 + 分页，附未读数）/ 角标未读数 | 需登录（仅本人） |
| `GET /api/v1/notification-preferences` `PUT /api/v1/notification-preferences` | 推送偏好：静音类型 / 静音等级 / 免打扰小时区间（只拦推送，站内通知保留） | 需登录（仅本人） |
| `POST /api/v1/notifications/{id}/read` `POST /api/v1/notifications/read-all` `POST /api/v1/notifications/{id}/click` | 单条已读 / 全部已读 / 点击通知（置 `CLICKED` 并已读，响应带 `alarm_id` 供跳转） | 需登录（仅本人） |
| `POST /api/v1/notifications/{id}/resend` | 重发通知：清空旧投递行并按当前设备重新扇出 | ADMIN / ORG_ADMIN（本组织） |
| `GET /api/v1/push/stats` | 推送运维视图：通知 / 投递 / Token 分组计数、失败率、重试中数量 | ADMIN / ORG_ADMIN（本组织） |
| `POST /api/v1/push/receipts` | 推送服务商送达回执（`X-Push-Secret`，幂等且状态只前进不倒退） | 服务商共享密钥 |
| `POST /api/v1/mock-push/send` `GET /api/v1/mock-push/messages` | 本地 Mock 推送服务：受理推送并延迟回调送达 / 查看最近消息（Token 掩码） | 服务商共享密钥 |
| `GET /api/v1/audit-logs` | 审计日志查询（`action` / `result` / `actor_user_id` / `resource_type` / 时间范围） | ADMIN / ORG_ADMIN（本组织） |
| `POST /api/v1/family/invitations` | 为住户生成一次性邀请码（明文仅本次返回） | ADMIN / ORG_ADMIN |
| `POST /api/v1/auth/register-by-invite` | 家属凭邀请码注册并自动绑定住户 | 公开 |
| `POST /api/v1/family-applications` `GET /api/v1/family-applications` | 提交开户申请 / 查询申请列表（按组织） | 公开 / ADMIN、ORG_ADMIN |
| `POST /api/v1/family-applications/{id}/approve` `/reject` | 审批通过（发激活码）/ 驳回 | ADMIN / ORG_ADMIN |
| `POST /api/v1/auth/activate` | 用激活码设置密码并建号 | 公开 |
| `GET /api/v1/family/me/bindings` | 当前账号的照护关系 | 需登录 |
| `GET /api/v1/residents` `POST /api/v1/residents` | 住户档案列表（组织/状态/姓名过滤）/ 新建 | 列表：全部登录角色；新建：ADMIN / ORG_ADMIN |
| `GET /api/v1/residents/{resident_id}` `PATCH /api/v1/residents/{resident_id}` | 住户详情 / 更新（含 `status=INACTIVE` 停用） | 详情：全部登录角色；更新：ADMIN / ORG_ADMIN |
| `GET /api/v1/users` `POST /api/v1/users` | 本机构员工账号列表（角色/状态/关键字过滤）/ 新建账号 | ADMIN / ORG_ADMIN |
| `PATCH /api/v1/users/{user_id}` | 改角色、停用/启用（停用立即生效并撤销 Refresh Token） | ADMIN / ORG_ADMIN |
| `GET /api/v1/organizations` `POST /api/v1/organizations` | 机构列表（状态/关键字过滤）/ 新建（编码转大写、全局唯一） | ADMIN |
| `GET /api/v1/organizations/{organization_id}` | 机构详情（跨机构 404） | ADMIN / ORG_ADMIN |
| `PATCH /api/v1/organizations/{organization_id}` | 机构改名 / 启停（编码不可修改） | ADMIN |
| `GET /api/v1/rooms` `POST /api/v1/rooms` | 房间列表（机构/状态/关键字过滤）/ 新建（同机构重名 409） | ADMIN / ORG_ADMIN |
| `PATCH /api/v1/rooms/{room_id}` | 房间改名 / 楼层 / 启停（跨机构 404，重名 409） | ADMIN / ORG_ADMIN |
| `WS /api/v1/ws/stream?token=...` | 实时推送（按组织过滤，FAMILY 按住户过滤） | 需 Access Token |

响应统一 `{success:true, data, trace_id}`；错误统一 `{success:false, error:{code,message}, trace_id}`，
同时响应头回传 `X-Trace-Id`。

## 结构

```text
backend/
├── app/
│   ├── main.py             # 入口：路由注册 + 建表 + 演示账号初始化
│   ├── config.py           # pydantic-settings 配置（JWT / 设备令牌 / 数据库）
│   ├── db.py               # SQLAlchemy engine / session
│   ├── models.py           # Device / RiskState / Event / Recording / LiveSession / Alarm / Command / User / Token / AuditLog / Organization / Room / Resident / CareRelationship / FamilyApplication / InviteCode / Model / Deployment / DeploymentTask / PushToken / Notification / AppRelease / AppInstall
│   ├── security.py         # 密码哈希、JWT 签发校验、Refresh 轮换与吊销
│   ├── storage.py          # 本地对象存储适配器（目录 + HMAC 短期签名 URL，模拟 OBS）
│   ├── live_session.py     # 实时预览签名 / 校验 / 超时扫描（Cloud 只签 token，Edge 供流）
│   ├── deps.py             # 认证依赖、角色白名单、组织范围、照护关系范围（bound_resident_ids）
│   ├── device_auth.py      # 设备侧令牌校验（与用户 JWT 分离）
│   ├── seed.py             # 本地演示机构/房间与演示账号初始化
│   ├── message_handler.py  # 消息分发：校验 + 幂等 + 落库 + 简化告警规则 + 命令回执
│   ├── ota_service.py      # 模型 OTA 状态机：任务超时结算、结果幂等、部署聚合与推送
│   ├── notification_service.py # 通知 Outbox：接收人计算、去重、多设备扇出、重试、偏好拦截与状态聚合
│   ├── push_provider.py    # 推送服务商适配（当前为本地 Mock，含失效 Token 判定）
│   ├── history_service.py  # 风险 / 运行状态抽样落库、降采样查询、保留期清理（默认 7 天）
│   ├── serializers.py      # ORM -> 契约 JSON 字段映射
│   ├── audit.py            # 审计写入（独立会话；拒绝事件统一入口）
│   ├── trace.py            # 请求级 trace_id（ContextVar）
│   ├── events_bus.py       # 进程内消息总线（上云后换 Redis Pub/Sub）
│   ├── response.py         # 统一成功包装
│   ├── errors.py           # AppError + 统一错误响应 + 拒绝留痕
│   ├── routers/
│   │   ├── health.py  auth.py  ingest.py  devices.py
│   │   ├── events.py  alarms.py  recordings.py  live_sessions.py  commands.py  models.py  app_releases.py  audit_logs.py  family.py  residents.py  users.py  organizations.py
│   │   ├── notifications.py  mock_push.py   # 通知 / Token / 回执 + 本地 Mock 推送服务
│   │   └── stream.py       # WebSocket 推送（组织 + 住户过滤）
│   └── static/
│       ├── index.html      # 内置控制台（单文件，登录 + 总览 + 设备登记/处置 + 事件 + 审计 + 家属开户 + 用户管理 + 组织与房间 + 模型 + 移动端 App + 通知中心）
│       ├── favicon.svg     # 站点图标（SVG，优先）
│       └── favicon.ico     # 站点图标（16/32/48/64，兼容直接请求 /favicon.ico 的客户端）
├── requirements.txt
└── .env.example
```

## 本地全流程联调

```bash
# 终端 1：后端
uvicorn app.main:app --port 8000

# 终端 2：持续模拟 4 台 Edge（Room101 SAFE / Room102 WARNING / Room103 CRITICAL / Room104 OFFLINE）
python ../simulator/simulator.py --rounds 20 --interval 1 --event-every 4

# 终端 3：模拟 PC —— 登录 + 查询 + 处置 + 下发 PING 并等回执
python ../simulator/mock_clients.py --mode pc

# 终端 3：模拟 Mobile —— 订阅 WebSocket 查看实时告警
python ../simulator/mock_clients.py --mode mobile --seconds 15

# 终端 3：模拟移动端接收通知（登录 -> 注册 Token -> 上报安装版本 -> 检查更新 -> 轮询 -> 可选自动点击）
python ../simulator/simulator.py --mobile-user staff --mobile-only --mobile-auto-click --mobile-poll 2 \
  --mobile-platform ANDROID --mobile-app-version 1.0.0 --mobile-build 1

# 权限验证：未认证 / 角色越权 / 跨组织 / 令牌轮换与登出
python ../simulator/mock_clients.py --mode rbac
```

已验证：`NEW→ASSIGNED→ACKNOWLEDGED→IN_PROGRESS→RESOLVED` 全链路放行；
命令 `PENDING→SENT→SUCCESS` 由 Edge 回执推进；RBAC 12 项检查全部通过
（401 无令牌、401 错误密码、403 角色越权 ×4、Refresh 轮换与复用识别、登出吊销、
审计拒绝留痕、trace_id 贯穿、CARE_STAFF 读审计 403、orgadmin 审计仅本组织）；
跨组织事件对 orgadmin 返回 404，对 admin 可见。

家属开户 23 项检查全部通过：邀请码注册、码复用/过期、弱密码 422、用户名占用 409、
事件与告警仅绑定住户、按其他住户筛选为空、设备与处置 403、bindings 自查、
申请提交/重复申请 409、审批发码、激活建号、激活码复用 401、非 PENDING 再审批 409、
驳回、CARE_STAFF 生成邀请码与查看申请 403。

住户档案 23 项检查全部通过：创建/详情/更新/停用、关键字与状态过滤、空更新与非法状态 422、
护理人员写入 403、跨组织详情 404、系统管理员按组织创建与全局可见、
家属仅见已绑定住户（未绑定 404、列表收敛）、`resident.create` / `resident.update` 审计留痕。

用户管理 28 项检查全部通过：列表（本组织、不含 SYSTEM_ADMIN、无密码哈希）、创建/重名 409/弱密码 422、
机构管理员授予 SYSTEM_ADMIN 403、FAMILY 走开户流程 422、非法角色 422、CARE_STAFF 访问 403、
改角色、停用后 Access/Refresh/登录全部失效、启用恢复、自我保护 409、空更新 422、
系统管理员跨组织创建与全局列表、机构管理员改他组织用户 404、关键字/角色过滤、`user.create` / `user.update` 审计留痕。

组织与房间 30 项检查全部通过：机构列表/创建（编码转大写）/重名 409/改名/非法状态 422/机构管理员越权 403、
跨机构详情 404；房间初始化、创建、同机构重名 409、护理人员 403、楼层越界 422、未知字段 422、
跨机构房间 404、关键字过滤、指定不存在机构 404；住户绑定本机构房间 200、绑定不存在或他机构房间 422、改绑 200；
`organization.create` / `room.create` / `room.update` 审计留痕。

设备与事件 37 项检查全部通过：登记（房间名回填、机构归属）、重复设备号 409、非法设备号 422、非法/跨机构房间 422、
护理人员写接口 403、机构管理员读改他组织设备 404、系统管理员指定机构登记与按机构过滤、
列表分页/房间/状态过滤/名称与状态排序/非法排序 422、改名/改绑房间/解绑/空更新 422/未知字段 422、
`device.create` / `device.update` 审计留痕；事件列表 `organization_id` 过滤与 `room_name`（摄入事件回填房间名）、
详情 `risk_curve`/`video` 空结构、时间线包含 `EVENT_CREATED` 与 `ALARM_*` 处置动作。

告警与处置 35 项检查全部通过：列表 `organization_id` 过滤与 `room_name`、分页与状态过滤、观察者只读/家属越权 404、
处置全流程状态机、`alarm_actions` 记录真实操作者、重复 Assign/Acknowledge/In Progress/Resolve 幂等返回且不重复记账、
不同处理人操作 409、处置结论不一致 409、非法结论 422、时间线顺序与 `response_ms`/`handle_ms`、四类处置审计留痕。

告警规则与升级 37 项检查全部通过：规则列表角色权限、按机构收敛、创建/重名 409/非法等级与风险值 422/未知字段 422、
空更新 422、启停与状态过滤、升级策略调整、系统管理员按机构创建与过滤、跨机构读写 404；
规则命中的 CRITICAL 事件创建告警、同设备冷却窗口内抑制重复、零时限规则触发 `ESCALATED` 动作并返回
`escalation_level`/`escalated_at`、升级审计 `alarm.escalate` 留痕、关闭升级后不再立即升级。

录像最小闭环 27 项检查全部通过：设备身份与事件不匹配 403、上传授权返回短期签名 PUT 地址、
未上传或已删除时申请播放 409、文件大小与摘要不一致 422、完成回调置 `UPLOADED` 并记录 sha256、
事件详情含录像、观察者可申请播放、签名地址返回原始字节且 `Content-Type` 为 `video/mp4`、
篡改签名 403、过期地址 410、护理人员删除 403、机构管理员软删除后元数据保留为 `DELETED`、
旧地址失效、删除后重传被拒、`recording.complete` / `video.playback` / `recording.delete` 审计留痕。

实时视频预览 27 项检查全部通过：申请会话返回 `preview_url` + 短期 token 与画质参数、
同设备共享会话复用同一 `session_id` 且后加入者不覆盖画质、`viewer_count` 1→2→1→0、
非法帧率 422、VIEWER 403、Edge ack 后置 `ACTIVE`、MJPEG 为 `multipart/x-mixed-replace`
且实际帧尺寸与所选 854×480 一致、一人离开仍 `ACTIVE`、最后一人离开 `ENDED / ALL_VIEWERS_LEFT`、
Edge 回传录像 `READY`（大小 / 时长 > 0）、录像地址可下载且内容为 JPEG 流、
`GET /devices/{id}/live-sessions` 返回本次会话与录像地址。控制台实测：选 720p / 15 fps / 高画质后画面为
1280×720 且标注一致；两账号加入同一设备均显示「观看 2 人」且后加入者的 480p 预设不覆盖会话参数；
一人关闭后仍「播放中 / 观看 1 人 / 录像留存中」，最后一人关闭才结束并回传录像；
设备详情「最近预览」列出各次会话、时长与大小并可下载录像。回放实测：720p / 15 fps 录像解析为 840 帧、
时长 56 秒，canvas 尺寸 1280×720，播放进度正常推进，拖动进度条跳转、2× 倍速与暂停均生效，
关闭回放自动回到设备详情；下载响应带 `Content-Disposition: falljepa-live-{sid8}.mjpg` 与跨源只读头。

设备增删改查 19 项检查全部通过：登记 / 列表 / 详情 / 改名、空名称 422、护理人员删除 403、
机构管理员逻辑删除后 `is_active=false` 且下线、默认列表隐藏且 `include_inactive` 可见、
已删设备详情 / 编辑 / 预览统一 404、重复登记 409 `DEVICE_EXISTS`、重复删除 404、
`device.delete` 审计留痕；控制台「删除」二次确认后列表即时刷新。

设备详情编辑已在控制台实测通过：管理员 / 机构管理员点击「详情」打开弹窗，
只读展示设备号、状态、最新风险、房间、所属机构、型号、Agent 版本、上报帧率、最后心跳，
可改名称（系统管理员还可改机构，切换机构后房间候选同步收敛）与绑定房间，保存后列表即时刷新；
护理人员 / 只读角色同样可看详情，但无编辑表单与保存按钮；设备接口新增 `organization_name` 便于展示机构名。

模型注册与 OTA 检查全部通过：登记（非语义化版本 422、非 64 位小写摘要 422、重复版本 409 `MODEL_VERSION_EXISTS`、
体积为 0 422）、列表按生命周期过滤与分页、非管理员登记 403；整包发布 3 台设备后回执 `SUCCESS 3/3`
且设备 `model_version` 同步，其它 `PRODUCTION` 版本自动置 `DEPRECATED`；灰度 50%（3 台取 2 台）只命中目标设备、
模型生命周期置 `CANARY`、非目标设备 pending 为空、回执后 `SUCCESS 2/2` 且目标设备升级、非目标设备保持原版本；
`min_edge_version=9.9.9` 发布返回 409 `MODEL_EDGE_VERSION_TOO_LOW`（消息带设备号与当前 Agent 版本）；
回滚任务全部成功后终态 `ROLLED_BACK`，当前版本置 `DEPRECATED`、目标版本恢复 `PRODUCTION`、设备版本回落；
`model.register` / `model.deploy` / `model.rollback` 审计留痕。控制台实测：登记 1.6.0 → 选在线设备发布 →
模拟器自动轮询、打印下载日志并回执 → 部署详情 3/3 成功、设备列表版本变为 1.6.0，
`DEPLOYMENT_UPDATED` 推送后模型页与部署记录自动刷新。

风险历史与运行状态检查全部通过：`RISK_UPDATE` 抽样后 `GET /devices/{id}/risk-history` 返回降采样点，
`TELEMETRY` 后设备详情 `cpu_percent` / `gpu_percent` / `memory_percent` / `disk_free_mb` / `queue_depth` / `runtime_at` 非空，
`GET /devices/{id}/status-history` 返回多序列趋势；构造 `inferred_at` 早 20 分钟的补传消息后，
`risk_state` 的风险值与推断时间均保持不变（乱序保护生效）；事件详情 `risk_curve` 由真实采样填充（原为空数组）；
插入 8 天前的采样后执行清理任务可被删除（保留期生效）。控制台实测：设备详情展示「风险历史（近 60 分钟）」折线与
CPU 65.2% / GPU 59.4% / 内存 40.6% / 磁盘 41.3 MB / 队列 4 / 帧率 22.9 fps，事件详情展示「风险曲线（事件前后 5 分钟）」及峰值图例；
内联脚本 `node --check` 通过。

设备类型区分已实测：Edge 模拟器心跳上报 `device_type=EDGE`、`platform=LINUX` 后，
`GET /devices` 对应在线设备返回 `device_type=EDGE` / `platform=LINUX`，未上报心跳的设备返回 `UNKNOWN`；
控制台设备列表新增「类型」列显示「Edge LINUX」，设备详情弹窗显示「接入类型」，未上报时显示「未上报」。
审计日志新增「客户端」列：带 `X-Client-Type` 的请求（如 `auth.login`、`audit.read`）记录
`console-pc` / `console-mobile` / `edge-agent`，非白名单取值留空；控制台按窄屏或触控主指针自动声明。

## 当前边界

- 建表 `Base.metadata.create_all`；本地对老库的新增列做轻量 ALTER 兼容（如 `devices.is_active`），正式迁移接 **Alembic**（S1）。
- 审计日志按 P-16 覆盖认证与授权拒绝，以及告警处置、命令下发、审计查询等关键写操作；
  列表查询（GET 事件/告警/设备）成功时暂不逐条留痕，避免日志量过大。
- 照护关系只有「授予」路径（邀请码 / 审批），撤销（`status=REVOKED`）暂无接口，需运维改库或后续补端点；
  同一家属绑定多个住户、同一住户多个家属已由唯一约束与列表结构支持。
- 住户档案停用仅置 `status=INACTIVE`，无删除接口；事件 / 告警的 `resident_id` 不做外键校验
  （设备先上报、档案后补录），孤儿引用由后续对账任务处理。
- 用户管理只覆盖员工账号：机构管理员不能授予或修改 `SYSTEM_ADMIN`，`FAMILY` 账号必须走家属开户流程；
  暂无重置密码、删除账号与跨组织迁移接口（停用替代删除）。
- 组织 / 房间均无删除接口，停用用 `status=INACTIVE`；机构编码创建后不可修改。
  房间停用不影响历史住户与事件的 `room_id` 引用，住户改绑时仅校验房间属于本机构、不校验房间状态。
- 设备登记与改绑时校验 `room_id` 属于目标机构，`device_id` 必须是 UUID（与摄入信封一致）；
  设备默认无心跳、状态为 `OFFLINE`，等 Edge 首次上报后转 `ONLINE`。
  摄入流程仍按 `device_id` 自动建号（默认归入 `BOOTSTRAP_ORGANIZATION_ID`），事件里的 `room_id` 为设备上报值，不做房间主数据校验。
- 邀请码 / 激活码的有效期与使用状态只在生成时校验，未提供「查询未使用邀请码」的列表接口。
- 新设备默认归入 `BOOTSTRAP_ORGANIZATION_ID`（摄入自动建号时），管理员登记可显式指定机构并绑定房间。
- 实时风险状态存 `risk_state` 表，接 **Redis** 时替换（`.env` 预留 `REDIS_URL`）。
- 推送为进程内广播（单实例可用），多实例需换 Redis Pub/Sub。
- 命令下行靠 Edge 轮询，接 **IoTDA/MQTT** 后替换传输层，业务逻辑不变。
- 告警规则按「等级下限 + 最小风险」匹配，支持同设备冷却抑制与单级超时升级；
  持续时长窗口（如连续 N 秒高风险）需要风险历史聚合，暂未纳入 P0。
- 升级只写 `ESCALATED` 时间线、审计与 WebSocket 推送，短信/电话/App 通知渠道属 S3；
  P0 每个告警最多升级一级，多级升级与「暂时无法处理」在 S3 扩展。
- 机构从未配置任何规则时按内置 CRITICAL 兜底建告警（避免历史机构升级后静默）；
  一旦存在规则（含全部停用），未命中即不建告警。
- 告警处置动作落 `alarm_actions` 表，只追加不修改；处置耗时按「创建→确认」「确认→关闭」计算。
- 录像为本地目录模拟对象存储（见下节），未接入云端 OBS/S3。
- 模型注册与 OTA 已形成「登记 → 发布 / 灰度 → 回执 → 回滚」闭环（见下节），模型与部署记录只追加不删除，
  版本下线用 `DEPRECATED` 表达；下行仍靠 Edge 轮询，接 IoTDA/MQTT 后替换传输层。
- OTA 超时（默认 10 分钟）为懒结算：查看部署、设备轮询与回执时统一刷新，没有独立调度器；
  设备端不上报 `IN_PROGRESS` 时任务会停留在 `SENT` 直到超时。
- 风险 / 运行状态历史落在 SQLite（`risk_samples` / `device_runtime_samples`），按 5s 抽样、7 天保留，
  查询时按 bucket 降采样；接 Redis / 时序库后替换 `history_service.py` 的存储实现即可。
- `risk_state` 仍只保留每设备最新一条；「持续 N 秒高风险」类告警规则可基于 `risk_samples` 聚合，暂未纳入 P0。

## 录像最小闭环（本地模拟 OBS）

真实部署由 OBS/S3 提供对象存储与预签名 URL；本地没有云凭据，用
「`backend/storage/recordings/` 目录 + HMAC 短期签名 URL」复刻同一套语义：

```text
Edge 生成事件录像
  → POST /events/{id}/recordings/upload-url   申请授权（设备令牌，事件必须属于该设备）
  → PUT  /storage/recordings/{rid}?token=...  凭签名 URL 直传（默认 15 分钟有效）
  → POST /recordings/{rid}/complete           完成回调（校验落盘、大小、可选 sha256）
  → GET  /events/{id}/video                   用户侧查询元数据（组织 + 照护范围）
  → POST /events/{id}/playback-url            签发播放地址（默认 5 分钟，写 video.playback 审计）
  → GET  /storage/recordings/{rid}?token=...  播放（只认签名，不再校验 JWT）
```

- 一个事件最多一段录像（`recordings.event_id` 唯一）；已上传/已删除时需先删除再重传。
- 状态流转 `PENDING_UPLOAD → UPLOADED`，删除后置 `DELETED` 并保留元数据。
- 签名 token 含 recording_id、用途（upload/playback）与过期时间；签名或用途不符返回
  `VIDEO_URL_INVALID`(403)，过期返回 `VIDEO_URL_EXPIRED`(410)。
- 配置项：`STORAGE_DIR`、`STORAGE_SECRET`、`UPLOAD_URL_TTL_SECONDS`、
  `PLAYBACK_URL_TTL_SECONDS`、`RECORDING_MAX_BYTES`（默认 50MB）。

## 实时视频预览（Cloud 鉴权 + Edge 供流）

真实部署由云端签发 Live Session Token、Edge/媒体网关供流、客户端直连；本地无 WebRTC，
用「Cloud 会话状态机 + HMAC 短期 token + Edge MJPEG」复刻同一套数据面分离语义：

```text
控制台 POST /devices/{id}/live-sessions     申请会话（可带画质预设），返回 preview_url 与短期 token
  → Edge   GET  /devices/{id}/live-sessions/pending   轮询待接入会话（设备令牌）
  → Edge   POST /live-sessions/{sid}/ack              确认接入，会话置 ACTIVE
  → 浏览器 GET  {live_stream_base_url}/live.mjpg?device_id=...&token=...  直连 Edge 拉流（可多人）
  → 控制台 POST /live-sessions/{sid}/leave            退出观看；最后一人离开时会话结束
  → Edge   POST /live-sessions/{sid}/recording        回传录像大小与时长（设备令牌）
  → 控制台 GET  {live_stream_base_url}/live-recordings/{sid}.mjpg?...      下载 / 回放留存录像
```

- 会话状态 `REQUESTED → ACTIVE → ENDED`，超时统一置 `TIMEOUT`（`end_reason=EXPIRED`）；
  后台每 `LIVE_SESSION_SWEEP_SECONDS` 扫描一次，查询时也会懒超时。
- 权限：`SYSTEM_ADMIN` 全局、`ORGANIZATION_ADMIN` / `CARE_STAFF` 本组织、
  `FAMILY` 仅已绑定住户所在房间的设备、`VIEWER` 无授权模型直接 403；离线设备 409 `DEVICE_OFFLINE`。
- 多人共享：同一设备只保留一个未结束会话，`live_session_viewers` 记录观看者；后来者复用会话与
  同一路流并计入 `viewer_count`，`leave` 只退出本人，最后一人离开才置 `ENDED / ALL_VIEWERS_LEFT`；
  Edge 侧按 `session_id` 复用 `StreamSession`，单渲染线程 + 最新帧广播，不重复出图。
- 分辨率 / 码率：创建时可选 `640x360 / 854x480 / 1280x720`、`5 / 8 / 15 fps`、
  JPEG 质量 `50 / 70 / 88`；参数写入签名 token（Edge 以 token 为准，防篡改），服务端对预设做白名单校验（非法 422）。
  参数为会话级，以首位申请者为准。
- 录像留存：Edge 供流期间同步写 MJPEG（`simulator/live_recordings/{sid}.mjpg`），最后一名观看者离开后
  关闭文件并通过设备令牌回传 `READY` / `FAILED`、大小与时长；设备详情「最近预览」与
  `GET /devices/{id}/live-sessions` 可查看并下载（下载地址同样带短期 token）。
- 录像回放：最近预览与预览结束面板均提供「回放」。MJPEG 无法被浏览器直接播放，控制台整体拉取录像
  （带进度）后按 JPEG 起止标记拆帧，用 `canvas` 按会话帧率逐帧播放，支持暂停 / 拖动进度 / 0.5×–2× 倍速；
  关闭回放自动停止计时器并回到设备详情。Edge 录像接口返回 `Access-Control-Allow-Origin` 以允许控制台跨源读取，
  下载响应带 `Content-Disposition`（`falljepa-live-{sid 前 8 位}.mjpg`）便于直接另存。
- token 含 `session_id` / `device_id` / 画质参数与过期时间，Edge 校验签名与设备一致性；
  篡改 403 `VIDEO_URL_INVALID`，过期 410 `VIDEO_URL_EXPIRED`。
- 供流由 `simulator/live_server.py` 提供（Pillow 绘制模拟画面，默认 8 fps，标注 `SIMULATED EDGE`），
  由 `simulator.py` 自动在 9100 端口拉起；`LIVE_SECRET` 必须与模拟器一致；
  模拟器通过 `--cloud-base-url`（默认取自身 `--host/--port`）与 `--device-token` 回传录像信息，
  也可用环境变量 `FALLJEPA_CLOUD_BASE_URL` / `DEVICE_TOKEN` 注入。
- 配置项：`LIVE_STREAM_BASE_URL`、`LIVE_SECRET`、`LIVE_SESSION_TTL_SECONDS`（默认 120）、
  `LIVE_TOKEN_TTL_SECONDS`（默认 180）、`LIVE_SESSION_SWEEP_SECONDS`（默认 15）。

## 模型注册与 OTA（本地闭环）

真实部署由云端下发 `MODEL_UPDATE`（MQTT/IoTDA），Edge 下载校验后回传 `UPDATE_RESULT`；
本地没有 MQTT，用「模型登记 + 部署任务 + Edge 轮询 + 回执」复刻同一套状态机与语义：

```text
管理员 POST /models                                登记版本（artifact_url / sha256 / size_bytes / min_edge_version）
  → POST /models/{id}/deploy                       整包或灰度发布，生成 deployment + 每台设备一条任务
  → Edge GET /devices/{id}/model-updates/pending   轮询待执行更新（PENDING → SENT）
  → Edge POST /ingest/device/{id}/messages         回传 UPDATE_RESULT（SUCCESS / FAILED）
  → 云端聚合任务状态，部署终态 SUCCESS / FAILED / TIMEOUT，SUCCESS 时同步设备 model_version
  → POST /models/{id}/rollback                     以更早版本为目标重新下发，全部成功终态 ROLLED_BACK
```

- 任务状态机：`PENDING → SENT → IN_PROGRESS → SUCCESS / FAILED / TIMEOUT`；部署状态由任务聚合，
  回滚部署全部成功时终态为 `ROLLED_BACK`。
- 超时：部署创建后 10 分钟（`DEPLOYMENT_TTL`）未收敛的任务置 `TIMEOUT`，属懒结算
  （查看部署 / 设备轮询 / 回执时刷新），没有独立调度器。
- 回执幂等：同一 `deployment_id` 的重复 `UPDATE_RESULT` 返回 `duplicate_update_result`，不重复计数；
  关联模型或任务不存在时返回 `effect`，不抛异常影响摄入。
- 灰度：`canary_percent < 100` 时按设备号排序取 `ceil(N×pct/100)`（至少 1 台），模型生命周期置 `CANARY`；
  整包（100%）发布时其它 `PRODUCTION` 版本自动置 `DEPRECATED`，本次版本置 `PRODUCTION`。
- 版本约束：`model_version` 必须 `x.y.z`；`sha256` 必须 64 位小写十六进制；`size_bytes ≥ 1`；版本全局唯一。
  设备 `agent_version` 低于 `min_edge_version` 时整批拒绝 409 `MODEL_EDGE_VERSION_TOO_LOW`（消息带设备号与当前版本）。
- 回滚目标：`created_at` 更早且生命周期为 `PRODUCTION` / `DEPRECATED` 的最新一版；找不到返回
  409 `MODEL_ROLLBACK_TARGET_NOT_FOUND`。`device_ids` 必填，回滚前同样做 Edge 版本兼容校验。
- 权限：登记 / 发布 / 回滚仅 `SYSTEM_ADMIN`；列表与部署记录对除 `FAMILY` 外的登录角色开放；
  `model-updates/pending` 走设备令牌（未配置 `INGEST_AUTH_TOKEN` 时放行）。
- 审计：`model.register` / `model.deploy` / `model.rollback`。
- 模拟器：`simulator.py` 的 `ModelUpdatePoller` 每 2s 轮询 pending，打印 `[OTA] … 下载中`，
  1.5s 后回执 `SUCCESS`，并更新心跳上报的 `model_version`（不再是写死的 1.3.0）。

## 移动端 App 版本与更新（本地闭环）

移动端与 Edge 不同：设备由用户持有，云端没有下行通道，采用「客户端主动检查 + 主动上报」：

```text
管理员 POST /app-releases                          登记版本（平台 / 渠道 / 版本 + 构建号 / 包地址 / SHA-256 / 大小 / 说明）
  → POST /app-releases/{id}/publish                发布：灰度比例、强制更新、最低支持版本；同平台同渠道旧版本自动下线
                                                   → 给仍在旧版本的安装用户写 APP_UPDATE 站内通知（Outbox 负责推送）
  → App GET /app-updates/check                     启动时检查：NEW_VERSION / FORCE_UPDATE / BELOW_MIN_SUPPORTED
                                                   / ROLLOUT_HOLD（灰度未命中）/ FORCED_DOWNGRADE / UP_TO_DATE
  → App POST /app-installs                         登录后上报安装版本（install_key 唯一），返回是否有更新
  → GET /app-installs                              安装明细（账号 / 设备 / 版本 / 最后上报）
  → GET /app-installs/stats  GET /app-installs/trend   覆盖率、待更新数量与近 N 天版本上报趋势
  → POST /app-releases/{id}/remind                 对旧版本用户再提醒一次（同一天去重）
  → POST /app-releases/{id}/withdraw               下线：不再对外提供更新，已安装用户不受影响
```

- 发布语义：`DRAFT → PUBLISHED → WITHDRAWN`。发布同一平台 + 渠道的新版本时，旧的 `PUBLISHED` 自动置
  `WITHDRAWN`；发布更早的版本即回滚，默认不会让高版本客户端降级，必须同时开启强制更新才会返回
  `FORCED_DOWNGRADE`。
- 灰度：`rollout_percent < 100` 时用 `sha256(platform|channel|install_key)` 稳定分桶，同一设备结果固定；
  未上报 `install_key` 时视为命中全量。强制更新与「低于最低支持版本」不受灰度限制。
- 强制更新：版本级 `force_update`，或客户端版本低于 `min_supported_version`；`min_os_version` 只随版本下发，
  由客户端判断系统兼容性。
- 安装台账：`install_key` 由客户端生成并保持稳定（重装换 key 即新安装），同一 key 重复上报只更新版本与
  `last_seen_at`；换账号登录会把归属用户改为最近登录者，统计对机构管理员按用户组织收敛。
- 覆盖率：`最新版本` 取各平台 + 渠道当前 `PUBLISHED` 版本；安装版本与它不一致即计入 `outdated_installs`；
  `active_7d` 按 `last_seen_at` 近 7 天统计。
- 更新触达：发布时自动筛选「同平台同渠道、版本低于新版本」的安装所属用户，写入 `APP_UPDATE` 站内通知
  （`dedupe_key` 按版本去重，推送由通知 Outbox 统一派发）；`/remind` 可按天再次提醒，
  回归同一批用户但不会重复轰炸。通知偏好里可单独静音 `APP_UPDATE`。
- 趋势与明细：每次上报会把「当日是否已上报」计入 `app_install_daily`（同一安装同一天只计一次），
  趋势接口按本地日期聚合；明细接口返回归属账号、系统版本、设备型号与最后上报时间，支持 `outdated=true` 只看待更新。
- 权限：登记 / 发布 / 下线 / 提醒仅 `SYSTEM_ADMIN`；版本列表、安装明细、覆盖率与趋势对
  `SYSTEM_ADMIN` / `ORGANIZATION_ADMIN` 开放；更新检查公开（登录前也能升级）；安装上报需登录。
- 审计：`app_release.register` / `app_release.publish` / `app_release.withdraw`。
- 控制台：左侧「移动端 App」页展示版本表（状态 / 灰度 / 强制更新 / 最低支持）与安装分布表，
  系统管理员可登记、发布（灰度与强制更新弹窗）与下线。
- 模拟器：`simulator.py --mobile-user staff --mobile-only --mobile-app-version 1.0.0` 会登录、注册 Token、
  上报安装版本并周期性调用更新检查，日志打印「安装上报 … 有更新」/「发现更新 … 强制=是」。

本地验证记录：

- 发布 9.0.0 后，8.0.0 客户端返回 `NEW_VERSION`；
- 灰度 10% 时未命中 key（bucket 27）返回 `ROLLOUT_HOLD`，命中 key（bucket 7）返回 `NEW_VERSION`；
- 开启强制更新后同一未命中 key 仍返回 `FORCE_UPDATE`；最低支持设为 9.1.0 后 9.0.0 返回 `BELOW_MIN_SUPPORTED`；
- 下线后返回 `NO_RELEASE`；重新发布旧版本默认 `UP_TO_DATE`，开启强制更新后返回 `FORCED_DOWNGRADE`；
- 3 台安装上报后统计 `total_installs=3`、`outdated_installs=2`、`active_7d=3`，护理人员访问统计 403；
- 发布新版本时自动通知 1 位旧版本用户（`notified_users=1`），站内通知为 `APP_UPDATE` 且推送 `ACCEPTED`；
  再次手动提醒当天去重（第二次 `notified_users=0`）；安装明细能按版本查到账号，趋势按天给出设备数与版本构成。

## 风险历史与设备运行状态

- 写入：`RISK_UPDATE` / `TELEMETRY` 除了更新最新状态，还会按设备抽样写历史
  （`RISK_SAMPLE_INTERVAL_SECONDS` / `RUNTIME_SAMPLE_INTERVAL_SECONDS`，默认 5s），避免把每帧推理结果写进业务库。
- 乱序保护：`RISK_UPDATE` 的 `inferred_at` 早于当前最新值时整条丢弃（`effect=risk_update_stale`），
  既不覆盖最新风险，也不写入历史采样。
- 存储：`risk_samples` / `device_runtime_samples` 均为带 `(device_id, 时间)` 复合索引的 SQLite 表；
  `Device` 另存一份最新运行状态快照（`cpu_percent` / `gpu_percent` / `memory_percent` / `disk_free_mb` / `queue_depth` / `runtime_at`）供列表与详情直接读取。
- 查询：
  - `GET /devices/{id}/risk-history?minutes=60&bucket_seconds=60`：每个 bucket 取风险峰值（跌倒风险关注局部最高点）；
  - `GET /devices/{id}/status-history?minutes=60&bucket_seconds=60`：每个 bucket 取窗口内最后一条遥测；
  - 两者单次最多 300 个点，样本过多时自动放大 `bucket_seconds` 并在响应中回显实际值。
- 事件曲线：事件表不冗余 `device_id`，详情按 `camera_id` → `resident_id` → `room_id` 反查设备，
  取事件前后各 5 分钟、10 秒峰值作为 `risk_curve`（原先固定返回空数组）。
- 保留：后台任务每小时清理超过 `HISTORY_RETENTION_DAYS`（默认 7 天）的采样；
  清理只影响历史曲线，不影响最新风险与设备快照。
- 控制台：设备详情弹窗展示风险折线与运行状态卡片（CPU / GPU / 内存带 85% 告警色，队列按 5 档换算），
  以及近 60 分钟 CPU / GPU / 内存三线趋势；事件详情展示事件窗口风险曲线。
- 模拟器：`--keep-alive` 现在持续按 `--interval` 上报心跳 / 遥测 / 风险（原先只等待预览请求），
  OTA 成功后遥测与风险也使用新版本号上报，保证曲线与在线状态持续可用。

## 通知与移动推送（本地闭环）

真实部署由云端推送服务商（APNs / FCM / 华为 Push）下发，本地没有外部依赖，
用「通知 Outbox + 同进程 Mock 服务商 + 延迟回执」复刻同一套状态机与语义：

```text
告警创建 / 升级 / 设备离线（业务事务内）
  → 写入 notifications（PENDING，按接收人逐条落库，dedupe_key 去重）
  → 后台 dispatch_loop（默认 2s）
  → 命中偏好静音 / 免打扰      → SKIPPED（channel=INAPP，站内仍可见）
  → 按当前账号所有 ACTIVE Token 扇出 notification_deliveries（每设备一行）
  → 无可用 Token              → SKIPPED
  → 逐台 POST /mock-push/send → 投递行 ACCEPTED + provider_message_id
  → Mock 延迟 2s 回调 /push/receipts → 投递行 DELIVERED，再聚合成通知状态
  → 用户点开通知 POST /notifications/{id}/click → CLICKED（同时已读）
```

- 接收人：按「角色 + 照护关系 + 告警等级」计算，写入时即固化到 `user_id`，家属天然按住户收敛。
  - `CRITICAL`：本机构 `ORGANIZATION_ADMIN` + `CARE_STAFF` + 绑定该住户且状态 `ACTIVE` 的 `FAMILY`
    + 全部 `SYSTEM_ADMIN`；
  - `WARNING`：本机构 `CARE_STAFF` + 绑定该住户的 `FAMILY`；
  - 设备离线：沿用 `WARNING` 规则（本机构 `CARE_STAFF`），且不带 `resident_id`，
    **不触达家属**（家属只关心人，不关心设备）。
  - `APP_UPDATE`：由移动端安装台账驱动，只发给同平台同渠道、版本低于新版本的安装用户；
    强制更新通知为 `CRITICAL`，且可在偏好里单独静音。
- 去重：`dedupe_key` 与 `(user_id, dedupe_key)` 唯一约束，重复写入直接跳过；
  设备离线按小时去重（`device-offline:{device_id}:{YYYYMMDDHH}`），持续离线每小时最多一条。
- 多设备：一条通知按当前全部 `ACTIVE` Token 扇出为多条 `notification_deliveries`，
  某一台失败不拖累其他设备；`(notification_id, token_id)` 唯一，重复物化不会重复推送。
- 状态机：投递行 `PENDING → ACCEPTED → DELIVERED`，失败 `FAILED`；
  通知上的 `delivery_status` 是聚合结果——任一设备送达即 `ACCEPTED`，全部送达才 `DELIVERED`，
  点击后为 `CLICKED`，全部失败为 `FAILED`，无 Token / 被偏好拦截为 `SKIPPED`。
  回执只前进不倒退（`ACCEPTED` 回执直接返回 `updated=false`），重复回执幂等。
- 偏好与免打扰：`GET/PUT /notification-preferences` 支持静音类型、静音等级与免打扰小时区间
  （默认 `Asia/Shanghai`，支持跨零点；Windows 无 tzdata 时按 `PUSH_UTC_OFFSET_HOURS` 固定偏移）。
  命中的通知降级为仅站内（`channel=INAPP`、`delivery_status=SKIPPED`），**不删除通知**，
  控制台仍可读、可标记已读，不影响告警业务。
- 站内已读与推送送达分离：`read_at` 只由用户标记已读 / 点击产生，`DELIVERED` 不代表已读；
  业务确认仍以告警处置动作（`alarm.acknowledge` 等）为准，通知不承担处置状态。
- 重试收敛：投递异常按 `PUSH_MAX_ATTEMPTS`（默认 3）与 `PUSH_RETRY_BACKOFF_SECONDS`（默认 5s）退避；
  耗尽后 `FAILED` 且 `next_retry_at` 置空表示终态，扫描条件不会再命中，避免无限重试。
  `PENDING` 行重启后继续投递，不丢通知。
- 失效 Token：服务商返回 400 / 404 / 410 时将该 Token 置 `INVALID` 并跳过，避免持续无效重试。
- 运维视图：`GET /push/stats` 按组织汇总通知 / 投递 / Token 计数与失败率；
  `POST /notifications/{id}/resend` 清空旧投递行并回到 `PENDING`，下一轮按当前设备重新扇出，
  仅 `SYSTEM_ADMIN` / `ORGANIZATION_ADMIN` 可用。
- 死锁规避：派发器用 `asyncio.to_thread` 执行同步 `httpx` 调用，避免同事件循环内 HTTP 自等待。
- Mock 服务：`POST /mock-push/send` 校验 `X-Push-Secret` 后延迟回调 `/push/receipts`；
  `GET /mock-push/messages` 可查看最近 20 条（Token 掩码），用于本地核对推送内容。
- 权限：Token 与通知接口只操作当前账号自己的数据，跨用户读取返回 404；
  回执与 Mock 端点只认共享密钥，不接受用户令牌。
- 审计：`push_token.register` / `push_token.revoke` / `notification.click` /
  `notification.resend` / `notification.preference.update`。
- 控制台：顶栏「通知」入口带未读角标，弹窗内展示推送健康度、偏好设置
  （静音类型 / 等级 / 免打扰小时）、类型 / 等级 / 正文 / 投递状态徽标，
  支持全部已读、单条点击（有 `alarm_id` 时直接打开告警详情）与失败重发；
  WebSocket 收到告警时刷新角标。
- 移动端模拟：`simulator.py --mobile-user staff --mobile-only` 会登录、注册独立 Token（便于验证多设备）、
  轮询通知并打印「收到 / 已点击」，首轮只记基线不误点历史通知。

本地验证记录（模拟器持续产生告警）：

- 同一账号注册 3 台设备后，一条通知扇出 3 条投递行，全部 `DELIVERED`，回执 ID 互不相同；
- 静音 `DEVICE_OFFLINE` 后该类型通知为 `SKIPPED`、`error=已静音该类型，仅站内`，投递行 0 条；
  免打扰覆盖当前小时时同样 `SKIPPED`，清空偏好后由管理员重发恢复投递；
- 重发后通知重新扇出 3 条投递行并 `ACCEPTED → DELIVERED`；
- `GET /push/stats` 对管理员返回分组计数与失败率，护理人员访问 403；
- 人为构造 `FAILED` 且 `next_retry_at=None` 的投递行，派发循环不再扫描（`attempts` 不增长）；
- 家属账号仅收到绑定住户的通知，未注册 Token 的为 `SKIPPED`，站内仍可读；
- 点击通知后 `CLICKED` 且 `read=true`，未读数 1→0，`read-all` 同样生效；
  移动端模拟器可收到新通知并自动点击（日志「收到 CRITICAL …」→「已点击并已读」）；
- 跨用户读取他人通知返回 404；设备离线同一小时内仅 1 条通知（去重生效）。
## 测试

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest -q
```

最小回归覆盖：认证 / RBAC / 跨组织 404、摄入幂等与风险乱序、告警状态机（顺序 / 跳级 / 幂等）、
通知 Outbox（无 Token 降级、投递聚合、回执幂等、静音）、App 灰度与强制更新、OTA 状态聚合与超时结算。
测试库按进程隔离（`test_falljepa_<pid>.db`），每个用例重建 schema 并 seed 演示账号。

## 数据库迁移（Alembic）

```bash
cd backend
alembic upgrade head                      # 新库建表 / 已有库升级
alembic revision --autogenerate -m "..."  # 修改 models 后生成迁移
```

- `alembic.ini` 不写数据库 URL，`migrations/env.py` 从 `app.config.settings` 读取 `DATABASE_URL`。
- 已有数据的旧库首次接入：先 `alembic stamp head` 标记基线，再执行 upgrade。
- 应用启动仍保留 `create_all` 作为开发期兜底；生产新增字段请走迁移，不要依赖
  `ensure_legacy_columns()`。
