# 守衡 · EquiGuard · Edge

Windows 边缘推理应用，当前版本为 **1.2.0**。Edge 从本地文件、USB 摄像头或 RTSP 流取帧，使用 Fall-JEPA F42 的因果 clip 模型与 SSDLite 人体状态在本机计算风险。PC Manager 可通过真实模式使用 PC 中继接收 Edge 视频、状态、事件和录像。Edge 也支持向已有 Cloud 发送 MQTT 消息以接入 PC Manager 和 Mobile。可执行文件使用 `Fall-JEPA-Edge.exe`，模型仍以 Fall-JEPA 标识。界面规则见 [设计规范](design.md)，逐项覆盖范围见 [Checklist Design 审阅报告](checklist-audit.md)。

## 启动

1. 从源码运行时，在工作区根目录安装 `python -m pip install -r edge/requirements.txt`，然后执行 `python -m edge`。打包后从 `edge\dist\Fall-JEPA-Edge` 目录打开 `Fall-JEPA-Edge.exe`。分发时复制整个目录，保留随包模型和运行依赖。
2. 使用用户名 `test11` 或 `test12` 登录，两者的测试密码均为 `123456`。首次使用可跟随三步导览。测试账户用于本机桌面会话。机构权限、设备登记和 Cloud 凭据由 PC 管理员与 Cloud 管理。
3. 在「实时监控」选择视频文件、USB 摄像头索引或 RTSP 地址，点击「启动监测」。「Pause preview」暂停预览刷新，推理和录像继续运行。关闭当前窗口会停止这个节点。左下角账户菜单的「退出登录」锁定工作台，已启动的监测继续运行。
4. 顶栏显示当前页面、实例或房间名及联通状态，底栏显示本机时钟。侧栏可以收起为图标，左下角可切换浅色或深色主题，选择保存在当前实例。「编辑账户」可修改本地账号的显示名，必填且最多 16 个 UTF-16 字符单位。登录用户名与设备 ID 保持原有身份关系。
5. 在「监测总览」点击「编辑资料」，可填写当前摄像头关联的房间、住户、责任护理员和备注。房间名与住户姓名必填。更改房间名后，PC 中继会在收到下一次心跳时更新通道名称。住户姓名、护理员和备注只保存在当前实例。事件详情按摄像头 ID 与住户 ID 匹配资料。

| 导航页面 | 用途 |
| --- | --- |
| 监测总览 | 本节点风险、监测状态、连接状态、事件及常用操作 |
| 实时监控 | 视频源选择、启停、实时画面、F42 轨迹和事件确认分 |
| 事件记录 | 搜索、录像状态筛选、排序、分页、详情、录像及当前页 CSV 导出 |
| 风险通知 | 按账户区分的阅读状态、详情、单条已读与未读切换、全部标为已读 |
| 事件统计 | 选择日期、查看按日事件与录像统计、导出 CSV |
| 节点接入 | 设备登记、PC 中继、MQTT 配置和节点身份 |
| 模型信息 | 当前版本、随包模型及本地留存的模型版本 |
| 监测设置 | 风险阈值、平滑系数、确认时长和本机声音 |
| 操作记录 | 按日期、类型和关键字查询本机操作，并导出当前记录 |
| 帮助与诊断 | 使用步骤、联调指导、运行日志和数据目录 |

首次启动会在 `%LOCALAPPDATA%\FallJEPA\Edge` 写入设备配置、SQLite 数据库和日志，事件录像保存在同目录的 `recordings` 下。复制 [配置模板](config.example.json) 后，可用 `--config` 指定配置文件，用 `--data-dir` 为联调指定数据目录。配置中的视频文件、证书与自选模型目录相对配置文件所在位置解析。以下例子从工作区根目录运行。

```powershell
$exe = (Resolve-Path .\edge\dist\Fall-JEPA-Edge\Fall-JEPA-Edge.exe).Path
Copy-Item .\edge\config.example.json .\edge\config.local.json
$config = (Resolve-Path .\edge\config.local.json).Path
& $exe --config $config --data-dir .\edge\.local-data
```

## 与 PC Manager 实际联通

1. 在 PC Manager 登录页选择「真实联通 · 本机 Edge 中继」，进入「设置与诊断」查看中继地址和 Edge 接入令牌。同机运行时使用 `http://127.0.0.1:8766`。两台机器联调时，通过 `EquiGuard.exe --relay-host 0.0.0.0` 启动 PC 桌面程序，然后使用 `http://<PC 局域网 IPv4>:8766`。按需允许该端口的 Windows 专用网络入站连接。
2. 在 Edge 登录后打开「节点接入」的「PC 中继」，输入该地址和 Edge 接入密钥，点击「保存中继设置」。上方运行状态显示「已连接」后，PC 可以看到该节点和摄像头。更换配置无需重启，清空地址并保存可断开中继。
3. 在 Edge「实时监控」启动 USB、RTSP 或本地视频回放。PC 显示 Edge 发送的 JPEG 实时帧及推理状态。本地文件回放的来源类型会传到 PC。Edge 推理进入严重风险时创建事件，中继据此生成关联告警。完成编码后的事件录像会另行上传，可在 PC 事件中回放已收到的短片。勾选或取消「F42 overlay」可在本机实时预览切换叠层与原始画面，PC 中继接收原始画面。
4. 用 PC 的「连通测试」验证命令回执。风险阈值更新和重启推理指令在目标 Edge 上实际执行。重启推理需要先启动目标节点的视频源。

可在 [配置模板](config.example.json) 中填写 `relay.url` 与 `relay.token`，供 `--headless` 或 `--autostart` 使用。把包含密钥的配置保存在本机，HTTP 中继适用于本机和可信的私有局域网。跨公网接入需使用 HTTPS 和合适的访问控制。中继未配置时仍可独立运行 Edge。事件元数据和录像按中继地址保留独立的补传状态，断网期间保存的事件在重新连接后补发。实时帧按当前输入采样，回放结束或断流时停止发送。

## 多开与 Cloud 管理

在登录后的顶栏点击「新开实例」，例如创建 `cam-a` 和 `cam-b`。各窗口独立登录并选择本地文件、RTSP 或 USB 视频源。新实例继承当前实例的中继、MQTT 设置和风险偏好，并获得独立的设备、摄像头与住户 ID。已有实例可按原名称打开。每个名称对应一个目录与可写进程，重复打开正在运行的实例会提示已占用。

```powershell
$exe = (Resolve-Path .\edge\dist\Fall-JEPA-Edge\Fall-JEPA-Edge.exe).Path
Start-Process -FilePath $exe -ArgumentList '--instance cam-a'
Start-Process -FilePath $exe -ArgumentList '--instance cam-b'
```

命名实例的数据在 `%LOCALAPPDATA%\FallJEPA\Edge\instances\<名称>`。使用 `--data-dir` 时相同目录结构位于指定目录下。部署时，多个节点分别使用自己的摄像头地址或索引。使用 PC 中继时按上一节设置。使用 Cloud 时按以下步骤登记。

1. 在 [PC Manager](../pc_manager/README.md) 用 Cloud 管理员账号登录，进入「跨端接入」。为每个 Edge 实例分别签发一次性接入码。
2. 在新 Edge 实例登录后打开「节点接入」，填写同一 Cloud REST 地址和该实例接入码，点击「注册节点」。建议在开始监测前注册，服务会守护已有事件的设备归属。注册完成后重新打开同一名称的实例。
3. 依据 Cloud 分配的信息配置 MQTT。端口、主机和 TLS 开关可在「节点接入」设置，客户端身份、密码环境变量名及证书可在配置文件设置。保存后重开实例。
4. PC 管理员在「设备管理」看到各节点的独立状态，选择某个设备进行连通测试或阈值管理。REST 请求由 Cloud 转发到目标 Edge，并通过 WebSocket 返回 Edge 命令结果。

### 本机模拟两个已登记节点

在同时安装 PC Manager 和 Edge 源码依赖的环境中，从项目根目录启动共享 Mock Cloud。以下回环地址仅供本机联调。

```powershell
python -m pc_manager.mock_cloud --port 8765 --mqtt-port 1883 --serve-broker
```

PC Manager 登录页选「Cloud」，设置 REST 为 `http://127.0.0.1:8765`，WebSocket 为 `ws://127.0.0.1:8765/api/v1/ws`。共享 Mock 管理员可使用 `test1` / `123456`。逐个签发 Edge 接入码，在每个 Edge 窗口向 `http://127.0.0.1:8765` 注册，将 Broker 设为 `127.0.0.1:1883` 并在本机测试中取消 TLS，然后重开节点并启动视频。可在 PC 管理端观察两路设备状态、事件和告警，用「连通测试」核对单个节点的命令回执。

## 模型、风险与录像

- F42 运行需要 `F42_clip.onnx` 与 `person_ssdlite320.pth`。模型目录内放置 clip，检测器可放在同目录或相邻的 `weights` 目录；构建时统一放入随包的模型目录。`F42_head.onnx` 可选，仅作为离线模型资产携带，实时监测不加载它。源码的模型版本为 `ICT-v1.0-F42_COMBO_LAST`，ONNX Runtime 与 SSDLite 均在 CPU 运行。
- 画面按 8 Hz 采样，首次模型调用需积累 8 帧。F42 clip 只读取已经观测到的历史画面与对应人体 motion8 状态，输出当前和预测未来风险；Edge 实时监测不使用整视频残差头或离线投票。Edge 将有效模型分数平滑后上报为 `risk`，再根据阈值和持续时长给出 `SAFE`、`WARNING`、`CRITICAL`。只有进入 `CRITICAL` 时生成本地事件。实机测试应以部署场景中采集的验证视频确定阈值与触发时长。达到阈值的时间与落地前提前量是不同指标，当前源码适配没有新增经部署验证的提前量。
- 英文预览面板与 F42 共用同一个 SSDLite 人体跟踪结果。锁定人体后即可显示跟踪外推，F42 预测就绪时切换到模型选中的轨迹。8 个点以 0.125 秒为间隔，覆盖未来 1 秒，正常监测和报警时均可查看。左上角同时显示预警原因、综合风险分、模型当前及未来概率和风险曲线。右侧 **Event risk** 显示用于事件确认与录像的业务评分。综合分反映当前显示策略中的动作证据和预测，本地提前提醒可以在事件确认前出现。模型分数经平滑和持续确认进入 `CRITICAL` 后，才建立事件与录像。未锁定人体或观测过期时会清除轨迹。设置 `vision_enabled: false` 可关闭预览叠层。
- 事件触发后从滚动缓存提取短片，录像目标窗口为触发前 5 秒至触发后 10 秒。窗口实际长度取决于输入已持续时长、源结束和断流情况。配置 PC 中继后，实时帧会转发至中继供 PC 预览，中继仅保存事件短片。配置外部 Cloud 的录像上传接口后，事件短片也会按对应授权上传至 OBS。
- 本地事件是模型的识别结果。PC 中继根据 Edge 的严重风险事件生成待处置告警。外部 Cloud 路径使用 Cloud 的规则与告警服务。告警通过 `event_id` 与对应的事件关联。

## Cloud、PC 和 Mobile 联调

对接 `To_PC.md` 对应的 Cloud 时，PC 使用 [云端连接配置](../pc_manager/connection.cloud.json)。云端设备列表可用于核对 Edge 的登记信息与在线状态。目标环境的 Edge 接入需要 Cloud 团队提供真实设备与通道映射、上报协议和设备凭据，以及实时供流和录像上传约定。下方 MQTT 与 OBS 字段适用于支持现有 Edge 协议的环境。接入其他协议时，以对应的设备侧接口规范为准。

### MQTT/TLS

Cloud 提供 MQTT 地址、TLS 信任材料及设备身份。设备、摄像头和住户的 UUID 必须与 Cloud 登记一致。本地无 TLS MQTT 用回环地址独立联调。若 Cloud 使用华为云 IoTDA，需在目标实例为设备配置匹配的非 `$oc` 自定义 Topic 策略，验证注册凭据、TLS、上行转发和下行消息投递。Cloud 可通过 `topic_full_name` 指定下行主题。[IoTDA 自定义 Topic](https://support.huaweicloud.com/usermanual-iothub/iot_02_9999.html) · [IoTDA 下发消息 API](https://support.huaweicloud.com/intl/en-us/api-iothub/iot_06_v5_0059.html)

| 配置字段 | 值与用途 |
| --- | --- |
| `device_id`、`camera_id`、`resident_id` | Cloud 测试环境登记的实体 UUID。配置模板中的 UUID 用于本机联调 |
| `source.type`、`source.value` | `file` 与视频路径、`rtsp` 与 RTSP URL、`webcam` 与摄像头索引字符串如 `"0"` |
| `mqtt.host`、`mqtt.port`、`mqtt.tls` | Broker 主机、端口与 TLS 开关。`host` 留空时独立运行，常用的 TLS 端口为 `8883` |
| `mqtt.username`、`mqtt.client_id` | 采用 Cloud 或 IoTDA 分配的接入身份。未指定 `client_id` 时使用 `device_id` |
| `mqtt.password_env` | 运行进程读取密码的环境变量名，默认为 `FALLJEPA_MQTT_PASSWORD`。配置文件只填变量名 |
| `mqtt.ca_file`、`mqtt.cert_file`、`mqtt.key_file` | 自定义 CA、客户端证书、私钥。按服务端接入要求填写 |
| `obs.signer_url`、`obs.finalizer_url`、`obs.token_env` | Cloud 的录像签名与关联接口，以及设备令牌环境变量名。详见录像接口 |

Topic 前缀统一为 `falljepa/v1/device/{device_id}/`。协议为 `1.0`，每条消息的 UTF-8 JSON Envelope 含 `protocol_version`、`message_id`、`message_type`、`device_id`、`trace_id`、`published_at`、`payload`。ID 使用 UUID，时间是 UTC Unix 毫秒，风险为 `[0,1]` 的数值。

| Topic 后缀 | 方向 | `message_type` | QoS |
| --- | --- | --- | --- |
| `heartbeat` | Edge → Cloud | `HEARTBEAT` | 0 |
| `status` | Edge → Cloud | `DEVICE_STATUS` | 0 |
| `telemetry` | Edge → Cloud | `TELEMETRY`、`RISK_UPDATE` | 0 |
| `event` | Edge → Cloud | `EVENT_CREATED` | 1 |
| `command` | Cloud → Edge | `COMMAND` | 1 |
| `command` | Edge → Cloud | `COMMAND_RESULT` | 1 |
| `ota` | Cloud → Edge | `MODEL_UPDATE` | 1 |
| `ota` | Edge → Cloud | `UPDATE_RESULT` | 1 |

Cloud 按 `event_id` 对事件入库去重，按 `message_id` 对重复投递去重。Edge 在 Broker 确认 QoS 1 后清除待发消息。收到事件后保留 Edge 生成的 `event_id`，Cloud 规则判断需要处置时再生成 `alarm_id`，分别向 PC 和 Mobile 推送。命令按 `command_id`、模型操作按 `deployment_id` 关联结果，回执携带原请求 `trace_id`。Cloud 下发命令和更新意图时使用 `retain=false`。

Edge 使用公共 [MQTT Envelope Schema](../common/contracts/json-schema/edge-mqtt-envelope.schema.json) 校验，主题与方向见 [AsyncAPI 草案](../common/contracts/asyncapi/asyncapi.yaml)。`HEARTBEAT`、`DEVICE_STATUS` 与 `TELEMETRY` 共用设备状态载荷。Cloud → PC 的 WebSocket 使用 [WebSocket Envelope](../common/contracts/json-schema/envelope.schema.json)。真实 Cloud 接入前由契约负责人冻结 Edge 专用消息载荷、命令与模型参数、上传授权及媒体信令。PC 和 Mobile 的 REST、WebSocket 路径见 [OpenAPI 草案](../common/contracts/openapi/openapi.yaml)，整体流程见 [跨端联调规范](../开发说明/Fall-JEPA_跨端通信_独立测试与联调规范_v1.0.md)。

### 命令与模型更新

- `COMMAND` 的 `payload` 包含 `command_id`、`command_type` 及按需提供的 `parameters`。`PING` 用于检查下发与回执。`RESTART_INFERENCE` 重启推理并保留视频源设置。`UPDATE_CONFIG` 支持 `parameters.risk` 内的 `warning`、`critical`、`smoothing`、`hold_seconds`、`recovery_seconds`。PC Manager 现有操作可通过 `parameters.warning_threshold` 或 `parameters.critical_threshold` 更新单一阈值。只传出需要变更的字段，配置在下一次有效预测时生效并保留当前风险状态。[命令载荷草案](../common/contracts/json-schema/edge-command-request.schema.json)
- `MODEL_UPDATE` 的 `payload` 使用 `deployment_id`、`model_id`、`model_version`、`url` 与 `sha256`，可附目标 `device_ids`、`size_bytes` 和 `min_edge_version`。下载 URL 必须是 HTTPS，ZIP 根目录必须包含 `F42_clip.onnx`、`person_ssdlite320.pth`，可以另外包含 `F42_head.onnx`，不得包含其它文件或目录；旧 B41 包及缺少检测器的包均拒绝安装。SHA256 与可选的字节数针对 ZIP 整体。更新先下载到临时目录，保留 HTTPS、版本、大小、SHA256 和推理自测校验，通过后原子切换；切换后检查失败恢复上一完整 F42 版本。[模型更新载荷草案](../common/contracts/json-schema/edge-model-update.schema.json)

### 事件录像与实时视频

事件录像从 Edge 走 HTTPS 上传到已授权的 OBS 对象。当前 Edge 的可配置上传接口约定如下，路径由 Cloud 团队提供。

1. Edge 向 `obs.signer_url` POST JSON `{"event_id":"<UUID>","content_type":"video/mp4","size_bytes":12345}`。Cloud 使用标准成功响应，`data` 包含 `upload_url`、`object_key` 及可选 `headers`。
2. Edge 用 `upload_url` 和指定的签名头执行 HTTPS `PUT` 上传该事件的 MP4。签名 URL 接收端只需要 OBS 签名授权。
3. 若配置 `obs.finalizer_url`，Edge 上传成功后向此地址 POST `{"event_id":"<UUID>","video_object_key":"<OBS object key>"}`，要求标准成功响应。Cloud 用 `event_id` 与对象键做幂等关联。签名与关联接口使用 `obs.token_env` 指定的 Bearer 凭据。
4. PC 或 Mobile 通过 `GET /api/v1/events/{id}/playback` 取得短时播放 URL。

Cloud 生产实时会话从 `POST /api/v1/live/sessions` 开始，Cloud 对当前用户和目标设备/摄像头授权。Edge 暴露 [LiveService](live.py) 供联调方接入。由 Cloud 验证器将 `LiveSessionTicket` 换成具有 `device_id`、`camera_id` 和期限的 `LiveSessionGrant`，`WebRtcProvider.open_session` 获取有效期内的 `latest_frame` 回调。返回的 `LivePeer.close()` 负责关闭会话并释放资源。配套的 SDP、ICE、信令鉴权格式和实际 WebRTC Provider 待与 Cloud、PC、Mobile 共定。当前 PC 中继路径使用本 README 中的 HTTP/JPEG 供流和事件录像上传。

### 端到端联调顺序

1. 在同一 Cloud 中登记设备、摄像头及住户，把三者的 UUID 写入 Edge 配置。PC 与 Mobile 连接该 Cloud 的测试环境。
2. 启动 Edge，确认 Cloud 收到心跳与设备状态。播放测试视频，检查 `RISK_UPDATE` 的 `camera_id` 和风险等级与 Edge 一致。
3. 使用可触发的已知测试片段，检查 Edge 创建事件、Cloud 生成告警以及 PC/Mobile 收到推送。由 Mobile 接手、PC 确认，验证两个终端状态同步。事件录像需验证 OBS 对象入库和授权播放。
4. 停掉 Broker 或断开 Edge 的网络，在 Edge 再触发一次事件。恢复连接后核对同一 `event_id` 的补传和去重。以本地与 Cloud 两端事件记录为准。
5. 通过 Cloud 发送 `PING` 并等待 `COMMAND_RESULT`。在单独测试设备上验证模型更新的哈希失败、加载失败和回滚结果。

## 源码、自检与构建

从工作区根目录运行。Edge 1.2.0 使用 Windows x64 Python 3.10、PyTorch 2.7.1+cpu 和 TorchVision 0.22.1+cpu 构建。F42 的人体状态依赖 TorchVision SSDLite。构建脚本会检查 CPU 推理依赖，在 PyInstaller 分析和 EXE 启动阶段先加载 `typing_extensions`，再由 Qt 初始化运行环境。

```powershell
py -3.10 -m venv .\edge\.venv
& .\edge\.venv\Scripts\python.exe -m pip install -r .\edge\requirements-dev.txt
& .\edge\.venv\Scripts\python.exe -m edge
& .\edge\.venv\Scripts\python.exe -m edge --self-test --report .\edge\self-test.json
& .\edge\build.ps1 -Python (Resolve-Path .\edge\.venv\Scripts\python.exe).Path
```

默认把构建结果写到 `edge\dist\Fall-JEPA-Edge`。重新构建需要保留与 `edge` 同级的 ICT 算法包及 `common` 契约目录，并先提供算法包 `models/F42_clip.onnx` 及 `models/person_ssdlite320.pth` 或 `weights/person_ssdlite320.pth`。缺少必需文件时构建会直接退出，存在 `F42_head.onnx` 时一并携带。用 `-OutputDirectory` 可指定独立发布目录。

若文件回放停在模型加载阶段，Edge 会自动重试。连续三次启动失败后，回放任务结束并在「节点接入 → 打开运行日志」中记录具体原因。可用自检确认随包文件和运行环境。

### 独立 MQTT 联调

将本地测试配置设置为 `mqtt.host="127.0.0.1"`、`mqtt.port=1883`、`mqtt.tls=false`，`source` 选择一个可播放的文件或摄像头。先在一个 PowerShell 窗口启动本地 Broker 和 Mock Cloud，再在另一个窗口启动 Edge。Mock Cloud 逐条输出通过 Schema 校验的消息，`--ping` 会在收到首个心跳后下发 `PING`。

```powershell
& .\edge\.venv\Scripts\python.exe -m edge.mock_cloud --serve-broker --port 1883 --ping
```

```powershell
$exe = (Resolve-Path .\edge\dist\Fall-JEPA-Edge\Fall-JEPA-Edge.exe).Path
& $exe --config .\edge\config.local.json --data-dir .\edge\.local-data
```

已有本机 MQTT Broker 时移除 `--serve-broker`。该 Mock 用于验证 Edge 的 MQTT 收发、命令和回执。PC Manager 的 Mock 使用独立的 REST/WS 和视频测试数据，四端联通时由 Cloud 实现 MQTT 入库及 WS/Push 转发。

### 发布版自检

打包完成后，用 EXE 的同一自检入口确认随包模型、运行依赖和本机测试链路。`--headless` 用于自动化部署与联调，按指定配置启动视频源。`--autostart` 在图形界面登录后启动预设源。EXE 的自检结果请查看报告文件。

```powershell
$exe = (Resolve-Path .\edge\dist\Fall-JEPA-Edge\Fall-JEPA-Edge.exe).Path
$report = Join-Path (Get-Location) 'edge\self-test-exe.json'
Start-Process -FilePath $exe -ArgumentList ('--self-test --report "{0}"' -f $report) -Wait
Get-Content -Encoding UTF8 -LiteralPath $report
```

`--self-test` 覆盖 F42 模型运行、Windows 推理子进程、文件解码、风险持续判定、约 15 秒事件录像、SQLite 待发队列、MQTT Schema 和 Qt 工作台。工作台自检使用临时配置，执行登录、十个页面切换、主题与侧栏切换及退出。PC 中继使用独立的双实例联通测试。正式 IoTDA、OBS、实体 RTSP/USB 摄像头、故障注入及比赛机器的并发与延迟仍需现场验收。每个运行实例接入一个视频源，部署人员管理本机录像保留周期。

## 产品设计参考

本机界面以工作区根目录的 [EquiGuard 设计参考包](../equiguard-codex-reference.zip) 为视觉依据，采用其浅深主题、可收起侧栏和底部账户菜单。功能页对应 Edge 实际的单节点监测、事件与接入流程。配色、字号、间距与组件规则收录于 [Edge 界面设计规范](design.md)。

- **Frigate NVR** 将视频采集、推理、事件录制和设备状态分开，并支持事件前后录像。Edge 沿用这一组织思路，将源健康、风险状态、Cloud 在线状态分别呈现，使用滚动帧缓存生成事件短片。[Frigate 录像](https://docs.frigate.video/configuration/record/) · [Frigate MQTT](https://docs.frigate.video/integrations/mqtt/)
- **KamiCare** 以设备本地运行视觉模型，并发送事件所需的短片供复看。Edge 将原始采集、推理和本地告警放在同一节点，联通 Cloud 后只按规则处理事件和授权录像。[KamiCare 安装指南](https://kami-ai.com/hubfs/k02_KamiCare%20Online%20PDF%2C%20Installation%20Guide%20v4.pdf?hsLang=en) · [KamiCare 隐私与事件短片](https://connect.kamivision.com/hubfs/A%2BComprehensive%2BComparison%2Bof%2BFall%2BDetection%2BTechnologies.pdf?hsLang=en)
- **SafelyYou** 允许护理人员查看触发前后的短片以评估和复盘。Edge 用同一事件 ID 关联本地记录与授权云端录像，便于 PC 或 Mobile 定位相关画面。[SafelyYou 家庭手册](https://www.safely-you.com/wp-content/uploads/2025/02/FAMILY-BROCHURE.pdf)
