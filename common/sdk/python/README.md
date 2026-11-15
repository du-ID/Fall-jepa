# Fall-JEPA 契约 SDK（Python / Pydantic v2）

从 `common/contracts` 生成的跨端 DTO。**生成产物不手改**，改契约后重跑 `generate.py` 即可。

## 目录

```text
common/sdk/python/
├── generate.py              # 生成脚本（工具链入口）
├── pyproject.toml           # 包定义（falljepa-contracts）
└── falljepa_contracts/      # 生成的包，不手改
    ├── __init__.py
    ├── enums.py             # 14 个 Python Enum（含 AlarmStatus 状态机取值）
    └── models.py            # MessageEnvelope + 10 个 Message/Payload 模型
```

## 生成

```bash
cd common/sdk/python
python generate.py
```

依赖：`pydantic>=2.5`、`pyyaml`。

生成器从两个单一数据源读取：

- `common/contracts/enums/enums.yaml` → `enums.py`
- `common/contracts/json-schema/*.schema.json` → `models.py`

改契约后必须重跑并提交，CI 会校验「生成产物 == 契约」的一致性（一致性校验脚本见 `common/contracts` 校验工具）。

## 使用

```python
from falljepa_contracts import RiskUpdateMessage, RiskLevel

msg = RiskUpdateMessage.model_validate(raw_dict)
if msg.payload.risk_level is RiskLevel.CRITICAL:
    ...
```

关键约定：

- 所有 Message 继承 `MessageEnvelope`（`extra="forbid"`，多余字段报错）。
- 每个 `message_type` 对应一个 `Literal` 约束，反序列化会按 `message_type` 路由到正确模型。
- `risk` 为 `float` 且强制 `ge=0, le=1`；UUID 字段为 `UUID` 类型。
- 未填写的可选字段默认 `None`，用 `model_dump(exclude_none=True)` 可得到与契约一致的 JSON。

## 消费方

- **B（云端 FastAPI）**：直接依赖本包做请求体 / MQTT 消息校验与类型安全。
- **A（Edge）**：Python 栈可复用；若 Edge 非 Python，需按其语言从同一契约生成（规范要求各端不手写模型）。
- **C（PC / Mobile）**：按其框架从 `openapi.yaml` / `json-schema/` 生成对应语言 DTO。
