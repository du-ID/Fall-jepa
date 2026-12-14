# 实机联调清单（四端 → 云端）

> 目标：PC 值班台 / Edge 边缘端 / 移动端 App 在各自真机上连**同一套云端**跑通。
> 云端地址统一记作 `<server-host>`（自签证书 `https://<server-host>:8443`）。
> 本文档已脱敏（不写死公网 IP），交付/开源时可直接保留。

---

## 0. 前置条件

| 项 | 要求 |
|---|---|
| 云端镜像 | `falljepa-cloud:1.1.0`，`/health` 返回 200 |
| 依赖云服务 | RDS PostgreSQL、DCS Redis **处于运行中**（否则后端不健康） |
| MQTT Broker | `falljepa-mqtt` 运行，宿主 `1883` 映射（Edge 上行） |
| 安全组入方向 | `TCP:8443`（各端 HTTPS）、`TCP:1883`（Edge MQTT，**建议限源 IP**） |
| 证书 | 自签证书，各端需信任或临时忽略校验 |

云端自检（服务器执行）：

```bash
docker ps --format '{{.Names}} | {{.Status}}'
curl -k -s https://127.0.0.1:8443/health
```

---

## 1. PC 值班台联调（Windows）

### 1.1 准备
- 安装依赖：`pip install -r pc_manager/requirements.txt`（PySide6 / httpx / websocket-client / aiohttp 等）
- 连接配置：复制 `pc_manager/connection.cloud.example.json` 为 `pc_manager/connection.cloud.json`，填：

```json
{
  "base_url": "https://<server-host>:8443",
  "ws_url": "wss://<server-host>:8443/api/v1/ws/stream",
  "timeout": 8
}
```

- 自签证书：若 httpx 校验失败，临时 `verify=False` 或把证书导入系统信任库。

### 1.2 启动与验收

```bash
python -m pc_manager
```

选择「Cloud / 云端」连接，用 `orgadmin`（口令见 `backend/app/seed.py`；或 `admin`）登录，逐项验收：

| 验收项 | 期望 |
|---|---|
| 登录 | 成功进入主界面 |
| 设备列表 | 显示设备（含 `cameras` 通道；`devices` 已返回 cameras 字段） |
| 告警列表 | 拉取成功；`assign → acknowledge → in_progress → resolve` 流转正常（缺 in_progress 会 409） |
| 实时预览 | 申请会话 → ACTIVE → 播放 MJPEG（`preview_url` 同源 `/edge/`） |
| 事件详情 | `timeline`（由 `actions` 归一化）有内容 |
| 事件结论 | 调 `POST /events/{id}/feedback` 成功 |
| 跨端接入 | 「接入管理」签发 EDGE / MOBILE 接入码（`/enrollments`） |

---

## 2. Edge 边缘端联调（Windows）

### 2.1 准备
- 算法环境：安装 `edge/requirements.txt`（含 torch/torchvision），并准备 `Fall-JEPA-designed for ICT-v1.0-powered by V4.1` 算法包（F42：`models/F42_clip.onnx` + `weights/person_ssdlite320.pth`；`model_dir` 指向其 models 目录，runtime 默认自动定位）
- 配置：复制 `edge/config.example.json` 为 `edge/config.json`，关键项：

```jsonc
{
  "device_id": "<接入码兑换后得到，见 2.2>",
  "mqtt": { "host": "<server-host>", "port": 1883, "tls": false, "username": "", "password_env": "FALLJEPA_MQTT_PASSWORD" },
  "obs":  { "cloud_base_url": "https://<server-host>:8443", "ingest_token_env": "INGEST_AUTH_TOKEN" },
  "vision_enabled": true
}
```

- 环境变量：`INGEST_AUTH_TOKEN=<后端 INGEST_AUTH_TOKEN 值>`

### 2.2 接入码登记（换 device_id）
1. PC 值班台签发 **EDGE** 接入码；
2. Edge 用「接入码登记」（`enroll`）兑换 → 写入本地 device_id，并重启实例。

### 2.3 启动与验收

```bash
python -m edge
```

| 验收项 | 期望 |
|---|---|
| MQTT 连接 | 日志出现已连接；无 401 |
| 设备上线 | 控制台设备状态变 **ONLINE**，遥测 `cpu_percent/memory_percent` 有值 |
| 事件上报 | 产生风险事件（`EVENT_CREATED`），云端事件列表可见 |
| 实时预览 | 值班台/App 显示 Edge 画面（MJPEG） |
| 录像 | 事件录像上传 OBS → `complete` → 可 `playback-url` 回放 |
| OTA | 云端下发模型 → Edge 下载（`artifact_url`）→ 回执 `UPDATE_RESULT` |

---

## 3. 移动端联调（Android）

### 3.1 准备
- Android Studio 打开 `mobile/android`；
- 云端地址：在模块 Gradle 的 `BuildConfig`/常量中指向 `https://<server-host>:8443`（参考 `network/CloudClient.kt` 的 host 来源）；
- 自签证书：在 `res/xml/network_security_config.xml` 信任该证书，或 debug 包允许明文/自签；
- 编译：`./gradlew assembleDebug`（首次需下载 Gradle/SDK）。

### 3.2 验收

| 验收项 | 期望 |
|---|---|
| 登录 | `orgadmin`/`family` 可登录（`user.display_name` 映射昵称） |
| 列表 | 住户/设备/告警/事件按 `data.items` 解析并展示 |
| 告警处置 | `assign → acknowledge → in_progress → resolve` |
| 通知 | 站内通知列表/未读数正常 |
| 实时视频 | App 已统一走后端 MJPEG：`POST /devices/{id}/live-sessions` 的 `preview_url` → `MjpegPlayerController` 渲染（M11 已完成，原 WebRTC 信令实现已废弃） |

---

## 4. 端到端串联演示顺序（建议）

```
1) 云端自检（health / docker ps）
2) PC 值班台登录 → 设备在线情况
3) PC 签发 EDGE 接入码 → Edge 登记 → 设备上线
4) Edge 产生事件 → 云端事件/告警
5) PC 告警处置（assign→ack→in_progress→resolve）
6) PC/App 实时预览（MJPEG）
7) 事件录像 → OBS → 回放
8) 告警升级 → SMN（短信/邮件兜底，需 SMN_ENABLED=true + 订阅已确认）
```

---

## 5. 常见问题

| 现象 | 排查 |
|---|---|
| 各端连不上 8443 | 安全组未放行 8443；或自签证书被拒（信任/忽略） |
| Edge 设备不上线 | 1883 未放行；`INGEST_AUTH_TOKEN` 不匹配；未完成接入码登记 |
| 实时预览黑屏 | 会话未 ACTIVE（Edge 未 ack）；`LIVE_STREAM_BASE_URL`/`EDGE_UPSTREAM` 不一致 |
| 录像不回放 | OBS 未配置；`complete` 未成功（看 Edge 日志 `OBS sync pending`） |
| 告警 resolve 报 409 | 未先 `in_progress`（Mobile M9 未改时会出现） |
| 收不到邮件 | `SMN_ENABLED=false`；或 SMN 订阅未确认 |

---

## 6. 验证脚本索引（服务器可跑）

```
deploy/verify-cloud-services.py   # RDS + Redis
deploy/verify-obs.py              # OBS 列举/上传/回读/删除
deploy/verify-smn.py              # SMN 投递
deploy/verify-recording-e2e.py    # 录像上传→完成→播放
deploy/verify-enrollment.py       # 接入码签发→兑换→设备
deploy/verify-edge-mqtt.py        # MQTT 上行→设备 ONLINE
deploy/cloud-up.sh / cloud-down.sh        # 应用启停
deploy/notify-on.sh / notify-off.sh       # 邮件通知开关
```