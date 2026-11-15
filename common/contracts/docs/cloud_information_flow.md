# 云端信息流契约

> 版本：v0.1（草案）
> 状态：待 A / C 评审，**未冻结**
> 日期：2026-11-10
> Owner：B
> 依据：《跨端通信、独立测试与联调规范 v1.0》第 9~15、26、34 节；《B 角色完整工作清单 v1.0》第 3、6、7、9 节

## 1. 云端在系统中的定位

```text
Camera / Demo Video
        ↓
      Edge  (A)
        ↓  MQTT / IoTDA
  ┌─────────────┐
  │    Cloud    │  ← B：信息汇聚 → 规则判定 → 授权分发
  └─────────────┘
      ↙     ↘
    PC     Mobile   (C)
```

云端不是媒体转发通道，也不是算法执行者。它承担三件事：

1. **汇聚**：接收 Edge 上行消息、C 端操作、华为云服务回调。
2. **判定**：按规则把风险转成事件、把事件转成告警。
3. **分发**：按权限把状态推给 PC / Mobile，把命令下发给 Edge。

明确不做：摄像头固件、Edge 推理与录像程序、手机解码器、PC 界面；默认不建设全天连续原始视频上传归档。

---

## 2. 云端接收的信息

### 2.1 来自 Edge（MQTT over TLS，经 IoTDA）

Topic 前缀：`falljepa/v1/device/{device_id}/`

| 消息类型 | Topic 后缀 | 用途 | 关键字段 |
|---|---|---|---|
| `HEARTBEAT` | `heartbeat` | 心跳保活，判定在线 | `device_id`、`published_at` |
| `DEVICE_STATUS` | `status` | 主动上报状态变化 | `device_status`（ONLINE/OFFLINE/DEGRADED/ERROR） |
| `TELEMETRY` | `telemetry` | 运行遥测 | `fps`、`cpu`、`gpu`、`disk`、`queue_depth`、`agent_version`、`model_version` |
| `RISK_UPDATE` | **未定义，见 6.1** | 平滑后的风险值 | `risk`、`risk_level`、`model_version`、`inferred_at`、`resident_id`、`camera_id` |
| `EVENT_CREATED` | `event` | Edge 侧已判定的事件 | `event_id`、`risk`、`risk_level`、`model_version`、`created_at` |
| `COMMAND_RESULT` | **未定义，见 6.2** | 命令执行回执 | `command_id`、`result`、`finished_at` |
| `UPDATE_RESULT` | **未定义，见 6.2** | 模型升级结果 | `deployment_id`、`result`、`from_version`、`to_version` |

接收侧必须校验：

- 设备身份与 `device_id` 归属是否匹配（拒绝伪造身份）。
- 消息信封完整性与 `protocol_version` 兼容性。
- Schema 合规性；不合规直接拒收并记录，不进入业务表。

### 2.2 来自 PC / Mobile（REST / WebSocket）

| 业务域 | 操作 |
|---|---|
| 认证 | 登录、刷新 Token、退出 / 失效 |
| 组织与人员 | 组织/部门/房间查询、用户与被照护人维护、照护关系维护 |
| 告警处置 | `assign`、`acknowledge`、开始处理（On my way）、`resolve` |
| 设备 | 配置命令下发请求、命令结果查询 |
| 模型 | 部署 / 回滚 / 暂停 rollout（AI Center，C 实现界面） |
| 人工反馈 | 提交 `CONFIRMED_FALL` / `FALSE_ALARM` / `NEAR_FALL` / `NO_PERSON` / `DEVICE_ERROR` / `UNKNOWN` |
| 查询 | 设备、事件、告警、风险曲线、历史、统计、时间线 |
| 视频 | 申请观看、结束会话、回放授权申请 |
| 训练 | 任务提交 / 查询 / 结果查看（仅受限角色） |
| 推送 Token | 绑定、刷新、解绑 |

### 2.3 来自华为云服务（回调 / 回执）

| 来源 | 内容 |
|---|---|
| OBS | 上传完成通知、对象元数据 |
| ModelArts | 训练任务状态、评估结果、产物引用 |
| Push 服务 | 服务商接受回执、送达回执 |

云服务回调必须做身份校验、对象归属校验与幂等校验。**不能仅凭回调声明就认为操作已完成**（如上传完成需核实对象存在与大小/校验值）。

---

## 3. 云端发送的信息

### 3.1 下发给 Edge（MQTT）

| 消息类型 | 内容 | 约束 |
|---|---|---|
| `COMMAND` | 配置下发、参数调整、重启等运维命令 | 必须带 `command_id`；设备侧需按 `command_id` 去重执行 |
| `MODEL_UPDATE` | 升级意图 + 模型元数据 + OBS 下载授权 | **只发意图与元数据**；模型文件由 Edge 经 HTTPS 从 OBS 拉取，不经 MQTT |

云端发出命令 ≠ 升级完成。必须区分：未收到回执 / 超时 / 明确失败 / 成功。

### 3.2 返回给 PC / Mobile（REST 响应）

令牌、组织与人员数据、设备列表与详情、事件与告警列表/详情、风险曲线、操作时间线、统计指标、模型与部署信息、录像元数据与短时播放地址。

### 3.3 推送（WebSocket）

| 推送内容 |
|---|
| 风险变化 |
| 设备状态变化 |
| 告警创建 / 更新 |
| 命令与升级任务进度 |

断线恢复不能依赖 WebSocket 缓存消息：客户端需通过增量游标或 REST 重拉补齐当前状态。

### 3.4 推送（Mobile 系统通知）

告警通知携带 `alarm_id` / `event_id` 与 Deep Link 参数。系统通知栏不暴露多余敏感信息，进入详情页后仍需鉴权。

区分四种发送状态，不可混为一谈：服务商接受 → 设备送达 → 用户点击 → 业务确认。

### 3.5 出向调用华为云

OBS 预签名上传/播放授权、ModelArts 训练任务提交与查询、Push 发送请求。

---

## 4. 云端管理的信息

| 数据域 | 主要实体 | 生命周期 / 状态要点 |
|---|---|---|
| 身份与权限 | `User`、Token、角色 | 启用 / 停用；Token 签发、刷新、失效 |
| 组织结构 | `Organization`、`Community`、`Department`、`Room` | 层级归属；停用 |
| 人员 | `Resident`、`CareRelationship` | 照护关系有效期；一台 Camera 关联多人时的未知身份表达 |
| 设备 | `EdgeNode`、`Camera` | 注册、绑定、在线状态（ONLINE/OFFLINE/DEGRADED/ERROR）、版本 |
| 风险 | `Prediction` | 实时值进 Redis；历史采样按约定留存，不逐帧入业务库 |
| 事件 | `RiskEvent` | 按 `event_id` 幂等入库；保留发生时间与云端接收时间 |
| 告警 | `Alarm` | `NEW → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → RESOLVED`；并发抢单 |
| 处置 | `AlarmAction` | 动作、操作人、时间、结果；构成完整时间线 |
| 录像 | `EventVideo` | 待上传 / 上传完成 / 失败 / 已删除；确认后标记可播放；保留与清理策略 |
| 通知 | `Notification`、Push Token | 发送任务、重试、去重、发送记录；Token 会变化，不作永久设备 ID |
| 反馈 | `HumanFeedback` | 标签、来源、反馈人、待复核 / 已复核、修订记录 |
| 模型 | `Model`、`ModelArtifact`、`Deployment` | Candidate → Validated → Canary → Production → Deprecated；审批记录、灰度与回滚 |
| 训练 | `Dataset`、`TrainingJob`、`Evaluation` | 仅存业务元数据；与 A 的训练系统共享 ID，不重复建库 |
| 规则 | 告警规则配置 | 阈值、持续时间、抑制/冷却、恢复规则；带版本 |
| 审计 | `AuditLog` | 操作者、时间、资源、动作、结果、`trace_id` |

存储分工：

- **PostgreSQL**：需要长期保留的业务数据（上述除实时态外全部）。
- **Redis**：实时风险、在线状态、会话与缓存。必须定义 key 命名、过期与恢复策略；不承担唯一持久化职责。

---

## 5. 统一字段与信封

所有 MQTT / WebSocket 消息使用统一信封：

```json
{
  "protocol_version": "1.0",
  "message_id": "550e8400-e29b-41d4-a716-446655440000",
  "message_type": "RISK_UPDATE",
  "device_id": "a-device-uuid",
  "trace_id": "a-trace-uuid",
  "published_at": 1793703212123,
  "payload": {}
}
```

`trace_id` 必须能贯穿 Edge → Cloud → PC → Mobile，全链路日志可按其检索。

枚举取值以 `enums/enums.yaml` 为准，各端不得自行扩展。

---

## 6. 关键边界规则

### 6.1 `RISK_UPDATE` 缺 Topic（待确认）

规范第 9 节列出的 Topic 为 `heartbeat`、`status`、`telemetry`、`event`、`alarm`、`command`、`ota`，**未包含风险更新的独立 Topic**。而第 11 节又给出了 `RISK_UPDATE` 示例消息。

待选方案（需 A/B 共同确认）：

- 方案一：新增 `falljepa/v1/device/{device_id}/risk`。
- 方案二：复用 `telemetry`，以 `message_type` 区分。
- 方案三：风险只走 `event` Topic 的 `message_type` 分流。

### 6.2 上行回执 Topic 未定义

`COMMAND_RESULT` / `UPDATE_RESULT` 属上行消息，但规范只定义了 `command` / `ota` 两个下行 Topic。需补充上行结果 Topic，或明确复用规则。

### 6.3 IoTDA Topic 适配

若 IoTDA 不允许直接使用 `falljepa/v1/...` 业务 Topic，必须在契约中明确「业务 Topic ↔ 平台物模型/服务消息」的映射表，并实现适配层。**这一项需在 S0 实测验证**，结论写入本节。

### 6.4 Prediction / RiskEvent / Alarm 三层

| 层 | 含义 | 是否入业务库 |
|---|---|---|
| `Prediction` | 模型逐帧输出与平滑结果 | 否（实时进 Redis，按采样留存） |
| `RiskEvent` | 满足事件条件的业务事件 | 是 |
| `Alarm` | 满足告警规则后需人工处置的告警 | 是 |

**风险值不自动等于告警。** 不能把每条 `RISK_UPDATE` 都创建为新告警。

### 6.5 Event ≠ Alarm

| 输入情形 | 处理 |
|---|---|
| Edge 已提交 `EVENT_CREATED` | 按 `event_id` 入库 |
| 云端从风险流派生事件 | 按约定的关联/去重规则处理 |

两种情况必须避免双重创建事件与告警。去重依据：`message_id` / `event_id` / 业务唯一键。

### 6.6 职责划分：Edge 风险 vs Cloud 告警

- Edge 负责风险平滑与本地风险规则（A 主责）。
- Cloud 负责告警的阈值、持续时间、抑制/冷却与恢复规则（B 主责）。
- 两侧规则各自带配置来源与版本，防止阈值或持续时间判断冲突。

### 6.7 时间与乱序

- 保留 `captured_at` / `inferred_at`（事件发生）与 `received_at`（云端接收）两组时间。
- 延迟、乱序、补传的历史样本**不得覆盖**较新的实时状态。
- 历史补传的心跳**不得**让离线设备错误上线。

### 6.8 设备离线 vs 跌倒风险

设备离线/故障与跌倒风险属于**不同分类**，契约上必须是两类独立信号，避免客户端混为同一告警。

### 6.9 可靠性约束

- 消息入库成功但通知失败时，需可靠任务机制（事务 outbox 或等价方案），不得依赖内存回调。
- 非幂等命令的重试必须带 `command_id`，由设备侧去重。
- 数据库 / Redis / IoTDA / OBS / Push / 媒体服务不可用时，输出明确错误、保留可恢复任务、避免无界堆积。

---

## 7. 待 A / C 评审确认项

| 编号 | 事项 | 影响方 | 需要谁拍板 |
|---|---|---|---|
| Q1 | `RISK_UPDATE` 的 Topic 方案（6.1） | A、B、C | A + B |
| Q2 | 上行回执 Topic（6.2） | A、B | A + B |
| Q3 | IoTDA 业务 Topic 是否可用及映射方案（6.3） | A、B | B 实测后公告 |
| Q4 | Edge 本地风险规则与 Cloud 告警规则的阈值/持续时间分工 | A、B | A + B |
| Q5 | 风险历史采样频率与留存口径 | A、B、C | A + B |
| Q6 | 模型升级进度上报粒度 | A、B、C | A + B |
| Q7 | Push payload 与 Deep Link 参数约定 | B、C | B + C |
| Q8 | 实时视频输入编码、分辨率、延迟目标 | A、B、C | A + B + C |

确认后本文件升级为 v1.0 冻结版，并同步落地到 `asyncapi/asyncapi.yaml` 与 `json-schema/`。
