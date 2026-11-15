# Common Contract

> 版本：v0.1（草案）
> 状态：待 A / C 评审，**未冻结**
> 日期：2026-11-10
> Owner：B（Cloud Owner + Contract Owner）
> 依据：《跨端通信、独立测试与联调规范 v1.0》、《B 角色完整工作清单 v1.0》

## 1. 本目录的定位

`common/contracts/` 是全项目**唯一真相源**。所有跨端字段、接口、消息、枚举、错误码必须先进入本目录，再进入各端实现。

强制规则（来自《跨端通信规范》第 3 节）：

1. 跨端字段必须先进入 Contract。
2. 各端不得自行定义同义字段、修改字段类型、新增 Enum 值。
3. Contract 优先级高于任何单端实现。
4. Contract 变更必须走接口变更流程（见第 5 节）。
5. 示例 JSON 只用于说明，正式约束以 Schema / OpenAPI 为准。

## 2. 目录结构

```text
common/contracts/
├── README.md                        # 本文件：索引与变更规则
├── docs/
│   ├── cloud_information_flow.md    # 云端接收/发送/管理的信息（信息流契约）
│   └── permission_model.md          # 认证、RBAC、资源归属、全链路授权
├── openapi/
│   └── openapi.yaml                 # REST 接口定义（OpenAPI 3.1）
├── asyncapi/
│   └── asyncapi.yaml                # MQTT Topic 与消息（AsyncAPI 3.0）
├── json-schema/
│   ├── _common.schema.json          # 共享 $defs：UUID / 时间 / 枚举 / 信封
│   ├── heartbeat.schema.json
│   ├── device_status.schema.json
│   ├── telemetry.schema.json
│   ├── risk_update.schema.json
│   ├── event.schema.json
│   ├── alarm.schema.json
│   ├── command.schema.json
│   ├── command_result.schema.json
│   ├── ota.schema.json
│   └── update_result.schema.json
├── enums/
│   └── enums.yaml                   # 公共枚举 + 状态机迁移表
├── errors/
│   └── error_codes.yaml             # 统一错误码与 HTTP 状态映射
└── examples/
    └── golden_messages/             # 12 条有效样例，逐条通过 Schema 校验
```

## 3. 当前交付状态

| 交付物 | 文件 | 状态 | 说明 |
|---|---|---|---|
| 信息流契约 | `docs/cloud_information_flow.md` | 草案 | 接收/发送/管理三类信息 + 边界规则 + 待确认项 |
| 权限模型 | `docs/permission_model.md` | 草案 | 五层模型 + 权限矩阵 + 越权测试用例 |
| Enum | `enums/enums.yaml` | 草案 | 含 Alarm 状态机迁移表与冻结标记 |
| Error Code | `errors/error_codes.yaml` | 草案 | 覆盖 AUTH / DEVICE / EVENT / ALARM / EDGE / OTA / CLOUD / VIDEO / TRAINING |
| JSON Schema | `json-schema/*.json` | 草案 | 10 个消息 Schema + 1 个共享定义，Draft 2020-12 |
| AsyncAPI / MQTT | `asyncapi/asyncapi.yaml` | 草案 | 9 个 Topic，含 QoS 与 retained 约定 |
| OpenAPI | `openapi/openapi.yaml` | 草案 | 21 个接口，含 health/ready 与 4 个告警处置动作 |
| Golden Message | `examples/golden_messages/` | 已校验 | 12 条有效样例 + 7 条反例全部符合预期 |
| SDK / DTO | `sdk/python/` | 已生成 | Pydantic v2 模型，14 个枚举 + 10 组 Message/Payload |

**落地顺序（已全部完成）**：enums → error_codes → json-schema → asyncapi → openapi → golden_messages → 生成 SDK。

契约校验已执行：YAML 全部可解析，12 条 Golden Message 全部通过 Schema，7 条反例（risk 越界、缺 device_id、非 UUID、非法枚举、时间非毫秒、未知 message_type、缺 payload）全部被正确拒绝。SDK 已通过端到端验证：12 条 golden message 均可用生成的 Pydantic 模型解析并 round-trip，4 条反例均被拒收。

SDK 生成脚本与说明见 `sdk/python/`（`generate.py` 为工具链入口，`README.md` 为使用说明）。

## 4. 角色分工与待决决策

角色分工（以《三人分工 v1.0》为准）：**成员 A = Cloud、成员 B = Mobile、成员 C = PC + Edge**。

以下事项已按最新分工文档与团队决策落地：

| 事项 | 结论 |
|---|---|
| 命令类型 | `UPDATE_CONFIG` / `RESTART_INFERENCE` / `PING` |
| On My Way 映射 | Assign 与 On My Way → `ASSIGNED`；Acknowledge → `ACKNOWLEDGED` |
| REST 响应包装 | 成功 `{success:true, data, trace_id}`；失败 `{success:false, error:{code,message}, trace_id}` |
| 告警状态机 | `NEW→ASSIGNED→ACKNOWLEDGED→IN_PROGRESS→RESOLVED`，不跳级不回退 |

仍待确认（需与 Edge / Mobile 对齐后冻结）：

| 编号 | 待决事项 | 临时方案 | 待谁确认 |
|---|---|---|---|
| Q1 | `RISK_UPDATE` 的 MQTT Topic 未定义 | 新增 `.../{device_id}/risk` | A(Cloud) + C(Edge) |
| Q2 | `COMMAND_RESULT` / `UPDATE_RESULT` 上行 Topic | 新增 `.../command/result`、`.../ota/result` | A + C |
| Q3 | IoTDA 业务 Topic 可用性 | 暂按直连，实测后补映射表 | A 实测 |
| Q6 | Organization Admin 模型发布/训练权限 | 暂设无 | A + C |

## 5. 变更流程

禁止用「改了字段群里通知一下」的方式变更接口。标准流程：

```text
Interface Change Request
 ↓ Reason
 ↓ Affected Components
 ↓ Compatibility Analysis
 ↓ Contract Owner Review
 ↓ 更新 Contract
 ↓ 更新 Golden Message
 ↓ 更新 Mock
 ↓ 更新 Test
 ↓ 版本号变更
 ↓ 各端实现
```

任何 PR 必须通过：Lint → Unit Test → Schema Validation → OpenAPI Test → MQTT Contract Test → Generated SDK Build → Mock Component Test。任一失败禁止合并。

## 6. 命名与字段约定（摘要）

| 项 | 约定 |
|---|---|
| 字段命名 | `snake_case`，禁止 `deviceId` / `riskScore` 混用 |
| ID | UUID，如 `550e8400-e29b-41d4-a716-446655440000`；`Edge-001` 仅作展示，不作主键 |
| 时间 | UTC Unix 毫秒整数；按语义分字段（`captured_at` / `inferred_at` / `published_at` / `received_at` / `created_at` / `acknowledged_at` / `resolved_at`），禁止统一叫 `timestamp` |
| 风险值 | `risk` 固定 float，范围 `[0,1]`；禁止 `91`、`91%`、`"high"`；百分比由客户端转换 |
| 消息信封 | `protocol_version`、`message_id`、`message_type`、`device_id`、`trace_id`、`published_at`、`payload` |
| REST 前缀 | `/api/v1/` |
| 契约版本 | `Protocol 1.0` / `API v1` / `Schema 1.0` 分别独立维护，破坏性变更升主版本 |
