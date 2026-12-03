# Edge 现场部署配置指南

> 目的：把 Edge 从"演示常量"切换到"现场真实配置"，避免沿用 `22000000… / 33000000… / 44000000…` 等演示 UUID 导致云端匹配不到（表现为"未知房间""告警无家属"）。
> 运行方式见 `docs/EDGE-MISSING-FILES.md`（ICT 模型 + Python 3.13 venv + OpenCV 4.x）。

## 1. config.json 关键字段与来源

Edge 的 `edge/config.py` 会把 `device_id / camera_id / resident_id` 强制解析为 UUID，因此**必须是合法 UUID**（不能留空字符串）。现场取值来源：

| 字段 | 现场取值来源 | 说明 |
|---|---|---|
| `device_id` | **接入码注册结果**：`POST /api/v1/enrollments/redeem`（或控制台生成接入码后联网注册）返回的 `device_id` | 每个 Edge 唯一；**切勿沿用演示的 `22000000…`** |
| `camera_id` | 该设备的摄像头 UUID（云端设备/摄像头记录） | 单摄像头场景可用设备关联的默认摄像头 ID；无则用该设备自身可识别的固定 UUID |
| `resident_id` | **建议留空由云端决定**（见下）；如需固定住户填真实住户 UUID | 后端 `_event_created` 已支持"Edge 未带 resident → 按设备绑定房间回退住户" |
| `source` | 现场视频源：`{"type":"rtsp","value":"rtsp://..."}` / `"file"` / `"webcam"` | 演示用本地 mp4 |
| `mqtt` | 云端 MQTT 地址（`<server-host>:1883`，生产建议 8883+TLS） | 与后端 `falljepa-mqtt` 对应 |
| `obs` | `cloud_base_url=https://<server-host>:8443`、`ingest_token_env=INGEST_AUTH_TOKEN` | 录像上传 |
| `model_dir` | `ICT/models`（含 `B41_clip.onnx`、`B41_head.onnx`） | 由 models 包提供 |

## 2. 推荐的"最少配置"现场流程

1. 用接入码注册设备，拿到 `device_id`；
2. 在云端把该设备 `PATCH /api/v1/devices/{device_id}` 绑定到**房间**（`room_id`）；
3. 房间下有住户（`residents` 表 `room_id` 指向该房间）；
4. Edge `config.json` 的 `resident_id` 填**该房间住户的真实 UUID**（用 `GET /residents` 查）；注意 Edge 端 `config.py` 会强制把它解析为 UUID，**不能留空**。
5. 这样现场只需配置 device_id + 视频源 + 服务器地址 + 该住户 resident_id；更彻底的"Edge 不填住户、完全由云端按房间回退"需要后续让 Edge 支持**省略 resident_id**（见 §5）。

## 3. 查询填值用到的接口（管理员令牌）

```bash
# 设备列表（拿 device_id / room_id / room_name）
curl -k -H "Authorization: Bearer <token>" "https://<server-host>:8443/api/v1/devices?page=1&page_size=100"
# 住户列表（找某房间的住户 resident_id）
curl -k -H "Authorization: Bearer <token>" "https://<server-host>:8443/api/v1/residents?page=1&page_size=100"
# 绑定设备到房间
curl -k -X PATCH -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
     -d '{"room_id":"<room_id>"}' "https://<server-host>:8443/api/v1/devices/<device_id>"
```

## 4. 常见坑

- **演示常量**：`22000000-…0003 / 33000000-…0003 / 44000000-…0003` 云端都不存在 → 事件变成"未知房间"、告警 `resident_id` 悬空 → 家属收不到通知。**部署前务必替换**。
- `camera_id/resident_id` 若填了云端的真实 UUID 但**不属于本机构**，会被后端拒绝/忽略，按无效处理。
- 修改 `config.json` 后需重启 Edge 进程生效；Edge 运行中会锁配置（`exclusive_profile`），先停再改。
- Edge 长时间运行会持续产生告警/录像，演示后应停止，避免污染数据。

## 5. 与"按房间回退住户"的配合

后端 `message_handler._event_created`：当 Edge 上报事件**未携带** `resident_id` 时，用 `device.room_id`（或事件 `room_id`）查该房间的住户并回填。

⚠️ 当前限制：Edge `config.py` 把 `resident_id` 强制解析为 UUID、并总在事件里带上 `camera_id/resident_id`，所以**现状下 Edge 一定是"带 resident"上报**，后端回退逻辑不会触发。要做到"Edge 完全不填住户、只靠云端房间绑定"，需后续让 Edge 支持**省略/空 `resident_id`**（并在事件 payload 里不带该键）。当前现场部署请按 §1/§2 填**真实住户 UUID**。