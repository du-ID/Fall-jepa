# 守衡 · EquiGuard

Windows 跌倒预警值班台。默认使用随 PC 启动的本机 Edge 中继。中继接收 Edge 实际上报的设备状态、视频帧、风险分数、事件和录像，并把设备命令转交 Edge。Event 记录 AI 检测结果，Alarm 记录需要值班人员响应的事项。两类记录通过 `event_id` 关联。

## 使用 1.5.0 工作台

直接运行 [EquiGuard.exe](dist/1.5.0/EquiGuard.exe)，或使用 [EquiGuard-Setup.exe](dist/1.5.0/EquiGuard-Setup.exe) 安装到当前用户。工作台采用 16:9 横屏，默认浅色、图标侧栏。左上角按钮展开栏目名称，左下角切换深色模式。左下角头像可编辑显示名或退出登录。

打开后默认连接本机 Edge 中继。实际设备尚未上报时，总览显示空状态。若要查看四房间演示，可点右上角插头图标选择「演示模式」，或在 PowerShell 中运行 `.\pc_manager\dist\1.5.0\EquiGuard.exe --demo`。要用登录页进入 Cloud，请使用 `--cloud` 或点击「设置与诊断 → 切换连接」。

- **资料编辑**  在「人员与住户」或房间详情中打开「编辑资料」。房间名最多 24 个 UTF-16 单位，住户、护理员、账户名各 16 个，备注 80 个。未保存即取消或切页会丢弃草稿。资料保存在当前 Windows 用户的工作区，按服务、机构及账号隔离。显示名沿用稳定通道 ID 关联，不改变 Cloud 的登录名、角色或原始事件。
- **告警处置**  在总览选「接手告警」查看详情，再选「确认接手」。接手后的告警继续计入活跃数，后续操作由「更多处置」进入。当前结果以中继或 Cloud 返回的状态为准。打开「事件历史 → 详情 → 录像、曲线与复核」可查看授权录像。
- **更多工具**  「设备管理」可打开设备详情与命令、跨端接入。「告警中心」包含处置看板和全部处置记录。「处置统计」可进入报告中心和分析导出。原生工具页面点「返回工作台」返回。快捷键 `Ctrl+K` 搜索，`F1` 打开帮助。
- **演示重置**  在演示模式右下角点「重置演示」，4 秒内再次点击确认。按 `Esc` 或等待倒计时结束可取消。重置会重新创建本机演示服务，复位告警、通知和筛选，保留已保存的资料与偏好。左下方的同步按钮可在当前环境手动刷新。

界面资源和 Lucide 图标随 EXE 离线打包，主页面使用 PySide6 的 Qt WebEngine 和 WebChannel，网络、身份凭据、视频解码及存储由原有 Qt 客户端处理。[图标许可证](resources/equiguard/LICENSE-lucide.txt)

### 1.5.0 组件操作

| 位置 | 操作 |
|---|---|
| 值班总览 | 五项指标均可点击。选「今日高危」会打开当天的高危事件，选「在线设备」可查看在线通道。房间详情可置顶或取消置顶，排序限本次会话。 |
| 告警、事件、设备 | `Ctrl+F` 聚焦当前表格搜索，多词用空格分隔。点击列标题依次升序、降序、恢复原序。换列时原排序作为第二排序条件，表头显示标记 2。 |
| 导航 | 按住 `Alt` 查看快捷键，`Alt+1` 到 `Alt+9` 及 `Alt+0` 顺序打开十个主页面。在筛选栏中用左右方向键切换，在表头中用左右键选择列、回车或空格排序。 |
| 资料表单 | 计数环显示已用长度和上限，修改过的字段单独显示「还原」。未保存状态和逐字段校验保留在当前表单内。 |
| 值班通知 | 点击通知正文切换已读状态，「只看未读」过滤通知，右侧箭头打开关联告警。 |
| 视频 | 单通道右上角可放大画面，`Esc` 还原。事件回放悬停显示时间，拖动松开后定位，左右键跳 5 秒，Page Up/Down 跳 10 秒，Home/End 跳至开头或结尾。 |
| 动效 | 「设置与诊断 → 减少动效」按本机账户保存偏好。Windows 已要求减少动画时自动遵循系统设置。 |

交互取材于 [DawnUI 组件库](https://dawnuix.vercel.app/components/) 的弹性切换、排序表头、意图提示、字数环、快捷键提示与状态反馈等示例。守衡使用本地 HTML、CSS、JavaScript 和原生 Qt 实现，组件状态来自当前会话、表单和播放器。

## 连接实际 Edge

1. 打开新版守衡，检查右上角显示「Edge 中继」。首次启动时，设备、事件和告警页面等待 Edge 上报。
2. 在 PC 的「设置与诊断」中打开「连接 Edge 与更多设置」，复制中继地址及 Edge 接入令牌。同一台电脑上运行 Edge 时，默认地址为 `http://127.0.0.1:8766`。
3. 在 Edge 的中继配置中填入该地址和令牌，保存后选择相机、RTSP 或本地视频作为输入并启动监控。每台实例使用独立的设备与摄像头 ID。配置及操作见 [Edge 使用说明](../edge/README.md)。
4. PC 会显示 Edge 上报的设备状态和风险，并在「多画面」与「实时监控」显示对应的最新视频帧。Edge 检测到事件时，「事件历史」接收检测记录。高危事件同时进入「告警中心」，录像上传完成后可从事件详情查看。手动确认、关闭及人工反馈保存在中继。可从「设备管理」发起连通测试并核对 Edge 回执。
5. 从右上角的连接信息或设置页切换演示模式。切换过程中，Edge 中继继续接收数据。重新打开工作台后，中继使用此前保存的事件、告警及录像。设备和实时画面需要当前在线上报。

跨电脑使用时，先退出 PC，然后从 PowerShell 以 PC 的局域网 IPv4 地址启动程序，例如 `./EquiGuard.exe --relay-host 192.168.1.23`。也可使用 `--relay-host 0.0.0.0` 监听所有 IPv4 接口。Edge 填 `http://192.168.1.23:8766` 并使用同一个接入令牌，局域网需允许 Edge 访问 PC 的 TCP 8766 端口。中继入口使用带令牌的 HTTP，适用于可信局域网，PC 的操作员接口只接受本机连接。可用 `--relay-port` 自定义端口。

中继记录及录像默认位于 `%LOCALAPPDATA%\FallJEPA\Edge Relay`，可用 `--relay-data-dir` 指定目录。关闭 PC 程序会停止内置中继。源码命令 `python -m pc_manager --edge-relay` 可启动单独的中继进程，供终端调试。同一端口只能由一个进程监听，使用工作台时直接启动 PC 程序即可。切换到「真实联通 · Cloud」可以使用团队 Cloud 的账号及接口地址，WebRTC、OBS、人员与模型部署由相应团队服务提供。

## 演示模式

1. 使用连接信息中的「演示模式」，或通过 `EquiGuard.exe --demo` 启动。模式内的机构、推送和录像使用本机示例数据。
2. 在「值班总览」查看高危待办和房间状态。Demo 固定为 Room101 安全、Room102 预警、Room103 高危、Room104 离线。打开「多画面」浏览房间卡片，点击通道进入「实时监控」。实时监控页一次播放一个通道。
3. 在「告警中心」打开 Room103 的「接手告警」，点「确认接手」后回到「处置统计」核对进度。要依次手动分派、确认、赶往现场和关闭，可从「更多处置」打开完整流程。通过关联事件查看风险曲线、处置时间线和录像，也可在「事件历史」打开详情并提交人工反馈。
4. 打开「设备管理 → 设备详情与命令」选择在线设备并调整风险阈值，或在「AI 模型管理 → 版本管理与部署」选择版本与目标设备进行部署、回滚。提交后先显示 Cloud 受理结果，随后通过 WebSocket 接收处理回执。Demo 的回执由 Mock 模拟。
5. 在「设置与诊断」验证 REST、WebSocket 和视频服务。进入「连接 Edge 与更多设置」后，用 Demo 场景控制触发新告警、WebSocket 断开、视频不可用、401、403、404、500、超时或 Cloud 离线。选「恢复正常」恢复后，刷新数据并观察实时连接重新建立。
6. 顶栏「值班通知」显示本次会话内的告警和状态变化。可打开通知跳到对应告警，或批量标记为已读。通知的已读状态在 PC 当前会话内生效，告警处置状态由 Cloud 管理。
7. 「处置统计」支持按本地日期与房间筛选，显示事件趋势和上一个等长时段的对比。导出的 CSV 仅含当前范围的房间与汇总计数。列表支持按表头排序、调整列宽与顺序、显示或隐藏列、分页和 `Ctrl+C` 复制当前单元格。
8. 「处置看板」按状态分列，打开卡片进入现有告警处置流程。「交接记录」汇总可见的告警时间线和本次会话的命令、部署回执，可按类型、日期及关键词筛选并导出。该视图来自当前授权快照，完整机构审计由 Cloud 提供。
9. 在「处置统计」点「生成本机报告」，可在「报告中心」回看指定日期与房间的汇总，并再次导出。使用 `Ctrl+K` 跨告警、事件、设备和住户搜索，按 `F1` 打开可搜索的帮助中心。

顶部「连接信息 → 连接设置」可选择本机 Edge 中继、Cloud 或演示模式。退出登录会返回登录窗口。Cloud 机构 PC 账号的开通和回收由 Cloud 机构管理员负责。PC 的注册功能仅用于移动端和 Edge 接入。

Windows x64 安装向导默认目录为 `%LOCALAPPDATA%\Programs\EquiGuard`，并添加开始菜单入口。可在 Windows「已安装的应用」中卸载。

| 账号 | 角色 | PC 操作 |
| --- | --- | --- |
| `test1` | `ORGANIZATION_ADMIN` | 临时本地测试账号，密码 `123456`，可体验跨端接入与值班操作 |
| `caregiver` | `CARE_STAFF` | Mock 权限测试账号，密码 `demo123`，可处置告警与提交事件反馈 |
| `viewer` | `VIEWER` | Mock 权限测试账号，密码 `demo123`，可查看授权数据 |

通知偏好、总览的最近事件显示开关、入门引导以及报告目录存储在本机用户配置目录下的 `workspace` 子目录，按 Cloud、机构和账号隔离。总览待处置队列与房间风险卡片固定显示，高危通知始终保留。

## 移动端和 Edge 接入与注册

1. 以机构管理员或系统管理员登录，打开「跨端接入」。
2. 点「生成接入码」，选择移动端或 Edge，填写名称和有效期。移动端还需选择允许的移动端角色。
3. 接入码仅在签发时展示。对应客户端调用 `POST /api/v1/enrollments/redeem`，提交 `target`（`MOBILE` 或 `EDGE`）与 `enrollment_code`，Cloud 执行一次性兑换。
4. 点击「刷新接入状态」，检查已登记的移动端用户 ID 或 Edge 设备 ID。待使用的码可撤销。已登记账号或设备的后续撤权由 Cloud 处理。

真实联调时由 Cloud 提供登录或设备凭据，接入码的兑换回执包含关联 ID。内置 Mock 支持发码、查询、兑换、撤销及过期验证，数据随该 Mock 实例结束而清除。Edge 兑换后会出现在设备列表并标为离线，等待设备连接。

### 使用旧版 Mock Cloud 测试 MQTT 接入

使用支持设备连通测试的 [PC Manager 联调版 EXE](dist/edge-integration/EquiGuard.exe)。在项目根目录安装 Edge 开发依赖，启动启用 MQTT 的独立 Mock Cloud。服务和 Broker 均绑定 `127.0.0.1`，Mock 数据在进程退出时清除。

```powershell
python -m pip install -r .\pc_manager\requirements.txt -r .\edge\requirements-dev.txt
python -m pc_manager.mock_cloud --port 8765 --mqtt-port 1883 --serve-broker
```

1. 在 PC Manager 选择「Cloud」，填写 REST `http://127.0.0.1:8765`、WebSocket `ws://127.0.0.1:8765/api/v1/ws`，使用 Mock 管理员 `test1` / `123456` 登录。「本地测试」会启动独立的 Mock 实例。
2. 在「跨端接入」为每个 Edge 实例签发各自的接入码。各实例连接同一 Cloud 并兑换后，使用 Cloud 返回的独立设备 UUID 接入 `127.0.0.1:1883`，`mqtt.tls=false` 仅用于此回环测试环境。
3. 到「设备管理」按设备选择，在有心跳的设备上执行「连通测试」或「调整设备配置」。检查回执中的设备和状态。每个 Edge 发来的风险与高危事件可在授权组织内查看，Cloud 为高危事件生成告警。

该 Mock 对登记设备提供状态、风险、事件及真实 Edge 命令回执。WebRTC、OBS 和模型包投递需要团队 Cloud 的实时信令、存储授权及模型部署服务。

## 连接 Cloud 测试环境

本次联调的云端地址已写入 [connection.cloud.json](connection.cloud.json)。从项目根目录用新版 PC Manager 打开该配置。

```powershell
.\pc_manager\dist\1.5.0\EquiGuard.exe --cloud --connection-config .\pc_manager\connection.cloud.json
```

从源码启动可在安装 PC 依赖的 Python 环境运行 `python -m pc_manager --cloud --connection-config .\pc_manager\connection.cloud.json`。也可在「切换连接」选择「Cloud」并填写以下地址。账号由 Cloud 团队分配。

| 设置 | 示例 | 说明 |
| --- | --- | --- |
| REST 地址 | `https://<server-host>:8443` | 业务请求使用 `/api/v1`，健康检查使用 `/health` |
| WebSocket 地址 | `wss://<server-host>:8443/api/v1/ws/stream` | 从 REST 地址推导。连接时自动附加临时令牌和告警订阅类型 |
| 账号、密码 | Cloud 提供 | 通过 PC 登录窗口输入 |

云端采用自签证书时，从 Cloud 团队取得信任证书并核对指纹，由部署人员导入 Windows 当前用户的受信任根。服务证书的 SAN 须覆盖实际连接的 IP 或主机名。原生 PC Manager 直接使用 HTTPS/WSS。浏览器控制台使用 Cloud 提供的同源入口。

登录成功后，连接地址保存到 `%LOCALAPPDATA%\Fall-JEPA\PC Manager\connection.json`，密码与会话令牌仅在当前进程使用。设备在线后可在「实时监控」申请 MJPEG 预览，离开或结束视频时释放会话。告警走 WebSocket，设备状态和事件列表可在工作台刷新。事件详情通过云端签名 URL 播放授权录像。

### 本机中继和旧版 Mock 的接口

本机中继和旧版 Mock 使用 `/api/v1/ws`、Bearer 握手和 [OpenAPI 3.1 草案](../common/contracts/openapi/openapi.yaml)。实时消息见 [Envelope Schema](../common/contracts/json-schema/envelope.schema.json)，示例见 [Golden Messages](../common/examples/golden_messages)。

| 链路 | 接口或消息 | 对接要求 |
| --- | --- | --- |
| 登录与续期 | `POST /api/v1/auth/login`、`POST /api/v1/auth/refresh` | 分别提交 `username/password` 和 `refresh_token`，返回 `access_token`、`refresh_token`、`expires_in`、`user` |
| 首次同步与重连 | `GET /api/v1/{devices,events,alarms,models,users,residents}` | 分页 `page` 从 1 开始，`page_size` 为 1–100，返回 `data.items/page/page_size/total`。用户、住户和模型列表受角色范围限制 |
| 详情 | `GET /api/v1/{devices,events,alarms}/{id}` | 返回当前记录。事件详情可附带录像状态、风险曲线、处理时间线和人工标签 |
| 告警操作 | `POST /api/v1/alarms/{id}/{assign,acknowledge,resolve}` | 分派提交 `handler_user_id` 或 `{"action":"ON_MY_WAY"}`。确认提交空对象。关闭提交 `result` 与可选 `notes` |
| 人工反馈 | `POST /api/v1/events/{id}/feedback` | 提交 `result` 与可选 `notes`，用于事件复核 |
| 录像 | `GET /api/v1/events/{id}/playback` | Cloud 校验授权后返回 `url`、`expires_at`。PC 从该短时 OBS URL 读取事件视频 |
| 实时会话 | `POST /api/v1/live/sessions` | 提交 `device_id`、`camera_id`。生产环境返回 `session_id`、`signaling_url`、`access_token`、`expires_at` |
| 设备控制 | `POST /api/v1/devices/{id}/commands` | 提交 `command_type`、`parameters`。Cloud 返回 HTTP 202 和 `command_id`，后续发布 `COMMAND_RESULT` |
| 模型下发 | `POST /api/v1/models/{id}/{deploy,rollback}` | 提交 `device_ids`。Cloud 返回 HTTP 202 和 `deployment_id`，后续发布 `UPDATE_RESULT` |
| 跨端接入管理 | `GET/POST /api/v1/enrollments`、`GET /api/v1/enrollments/{id}`、`POST /api/v1/enrollments/{id}/revoke` | Cloud 按机构与角色授权，列表和详情返回接入登记元数据。仅签发响应包含明文接入码 |
| 移动端 / Edge 兑换 | `POST /api/v1/enrollments/redeem` | 接收目标类型与一次性接入码，返回 `REDEEMED` 状态和相应关联 ID。已用、过期、撤销或目标端不匹配的码统一返回 404 |
| 实时推送 | `GET /api/v1/ws` 升级至 WebSocket | 单帧一个 UTF-8 JSON Envelope，使用 `protocol_version: "1.0"` |
| 连接诊断 | `GET /health`、`GET /ready` | Cloud 可通过该接口报告在线和就绪状态 |

成功响应使用 `{"success":true,"data":{...},"trace_id":"..."}`。标准错误使用 `{"code":"...","message":"...","trace_id":"..."}`，PC 同时兼容分工说明中的嵌套 `error`。时间使用 UTC Unix 毫秒，`expires_in` 是秒数。跨端实体用不可变 UUID，风险为 0 到 1。风险等级 `SAFE / WARNING / CRITICAL` 与设备在线状态分别传输。

### Mobile 与 Edge 的联通

- **双端处置同步。** Mobile「赶往现场」通过 Cloud 的 assign 接口提交 `{"action":"ON_MY_WAY"}`。对 `NEW` 或 `ASSIGNED` 告警，该操作将状态设为 `ASSIGNED` 并写入当前用户的 `handler_user_id`。对 `ACKNOWLEDGED` 告警，当前草案用同一操作进入 `IN_PROGRESS`。Cloud 向 PC 和在线 Mobile 发布 `ALARM_UPDATED`，确认和关闭也通过该消息同步。重复消息用 `message_id` 识别，同一告警以 `alarm_id` 更新。WebSocket 重连后，PC 重新读取 REST 快照以补齐断线期间的变更。
- **设备上报和下发。** Edge 的风险、设备状态和命令回执经 MQTT/TLS 上报 Cloud，Cloud 再推送 `RISK_UPDATE`、`DEVICE_STATUS`、`COMMAND_RESULT`、`UPDATE_RESULT` 给 PC。Cloud 创建 Event 和 Alarm 后，分别使用 `EVENT_CREATED` 和 `ALARM_CREATED`。设备配置与模型任务由 PC 提交 Cloud，由 Cloud 鉴权、记录并转发给目标 Edge。
- **本机中继视频。** PC 根据中继签发的 `jpeg_snapshot` 票据拉取 Edge 实时帧，通过事件回放票据播放 Edge 上传的 MP4。演示模式使用独立的示例视频。
- **团队 Cloud 视频。** PC 保留 Cloud 会话票据入口。团队确定 SDP、ICE、信令鉴权后，可在源码启动器注入 `Window(live_receiver=receiver)`。回调签名为 `receiver(media, ticket)`，其中 `media` 是实时监控页的 `VideoPanel`，`ticket` 是 Cloud 会话对象。回调可返回清理函数，切换通道、退出页面或关闭应用时执行。团队 Cloud WebRTC 的信令和解码适配有待接入。

建议首轮端到端验证选一个测试房间，依次核对 **Edge 上报高危 → Cloud 建立 Event 和 Alarm → PC 与 Mobile 收到推送 → Mobile 接手 → PC 确认 → 双端状态一致 → PC 播放 OBS 录像**。记录 `trace_id`、`event_id`、`alarm_id` 及各端版本，便于定位差异。

## 手机与 PC 同 Wi‑Fi 联调

手机和 PC 加入同一可信 Wi‑Fi。通过 `ipconfig` 确认 PC 的 WLAN IPv4，从工作区根目录启动单房间模拟服务。下面的 `192.168.31.97` 请按当次联调的地址填写。

```powershell
python -m pc_manager.mock_cloud --mobile-test-host 192.168.31.97 --port 8765
```

1. 将终端显示的手机 REST、WebSocket 地址和临时护理员账号发给手机同学。密码每次启动生成。手机可先在浏览器打开 REST 地址加 `/health` 确认能访问。HTTP 和 WS 用于本轮同 Wi‑Fi 的模拟数据，手机调试版本需允许访问这个测试地址。
2. PC Manager 选择「Cloud」，填写本机 REST `http://127.0.0.1:8765`、WebSocket `ws://127.0.0.1:8765/api/v1/ws`，用本机模拟管理员 `test1`／`123456` 登录。PC 和手机应看到同一个 `Room101`。
3. 手机 WebSocket 连上后，在 PC 的另一个 PowerShell 窗口触发一条模拟跌倒。

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/_mock/scenario' -ContentType 'application/json' -Body '{"scenario":"new_alarm"}'
```

4. 手机收到 `ALARM_CREATED` 后，通过 `event_id` 获取并播放测试录像。手机确认告警后提交处置结果，PC 应收到同一 `alarm_id` 的 `ALARM_UPDATED` 并显示 `RESOLVED`。

该模式启动时只有一个房间和一台模拟摄像头。测试录像为随包 MP4，模拟告警保存在当前进程。正式 Cloud、真实 Edge、多摄像头和实时画面可在首轮通过后另行接入。结束测试时在启动终端按 Ctrl+C 停止服务。

## 源码运行、测试与构建

从包含 `pc_manager` 和 `common` 的工作区根目录，在 Windows PowerShell 中运行下列命令。源码环境使用 Python 3.10 或更新的兼容版本。

```powershell
python -m venv .\pc_manager\.venv
.\pc_manager\.venv\Scripts\python.exe -m pip install -r .\pc_manager\requirements-dev.txt
.\pc_manager\.venv\Scripts\python.exe -m pc_manager
```

默认 Mock Cloud 绑定回环地址，提供 REST、WebSocket 和合成录像。同 Wi‑Fi 手机测试可使用上一节的显式启动选项。

```powershell
.\pc_manager\.venv\Scripts\python.exe -m pc_manager.mock_cloud --port 8765
```

```powershell
.\pc_manager\.venv\Scripts\python.exe -m unittest discover -s pc_manager/tests -v
.\pc_manager\.venv\Scripts\python.exe -m pc_manager --self-test --report .\pc_manager\self-test.json
```

在已安装开发依赖的 Python 环境中打包。构建完成后由 EXE 运行同一自检入口。

```powershell
powershell -ExecutionPolicy Bypass -File .\pc_manager\build.ps1 -Python .\pc_manager\.venv\Scripts\python.exe
$exe = (Resolve-Path .\pc_manager\dist\1.5.0\EquiGuard.exe).Path
Start-Process -FilePath $exe -ArgumentList '--self-test --report ".\pc_manager\self-test-exe.json"' -WindowStyle Hidden -Wait
```

安装包通过 Inno Setup 6.7 或 7 生成。若编译器未安装到默认位置，可传入 `-CompilerPath <ISCC.exe>`。启用简体中文需要编译器目录下的 `Languages\ChineseSimplified.isl`。[Inno Setup 语言包](https://jrsoftware.org/inno-setup/translations)

```powershell
powershell -ExecutionPolicy Bypass -File .\pc_manager\build-installer.ps1
```

### 1.5.0 组件验收

2026-12-12 在 Windows 上完成 45 项源码回归。独立 EXE 和安装后的 EXE 各通过 12 项自测，其中桌面渲染检查实际触发总览指标、两列排序和单个字段还原。安装验证使用项目临时目录，跳过开始菜单快捷方式，已完成卸载。[EXE 自测报告](dist/1.5.0/self-test-report.json)

另用 Qt WebEngine 验证了 10 个主页面、两种主题和侧栏宽度、快捷键与减少动效。使用测试推送检查输入法组合输入、光标选区、表格和通知滚动、弹窗焦点、视频节点、退出时丢弃旧数据。两路合成 JPEG 通过本机中继进入监控页面，播放器定位使用合成 MP4。团队 Cloud 与实际摄像头联调需在对应环境执行。

[浅色总览](dist/1.5.0/preview/overview-light.png) · [深色总览](dist/1.5.0/preview/overview-dark.png) · [表格搜索](dist/1.5.0/preview/history-search.png) · [编辑与还原](dist/1.5.0/preview/editor-changes.png) · [通知](dist/1.5.0/preview/notice.png) · [放大画面](dist/1.5.0/preview/full-monitor.png)

### 1.4.0 界面与联通验收

2026-12-12 在 Windows 上完成 39 项源码回归，包含加载 Edge 开发依赖后的 MQTT 测试。独立 EXE 和安装后的 EXE 各通过 12 项自测，其中包含对桌面渲染进程、四个演示房间、十个主导航入口和五项指标的检查。安装包在临时目录完成静默安装、自测及卸载，验证时跳过了开始菜单快捷方式。[EXE 自测报告](dist/1.4.0/self-test-report.json)

使用隔离的本机资料目录，在系统窗口检查浅色与深色、侧栏两种宽度、十个主页面、736×414、1024×576 和 1280×720 画布，验证了改名同步、重名校验、取消、空护理员、特殊字符、长文本、已读状态、演示接手与退出再登录。通过本机中继上传两路合成 JPEG，验证「多画面」到「实时监控」的取帧和通道切换。真实 Cloud、物理摄像头及多机环境仍需联合验收。

[浅色总览](dist/1.4.0/preview/overview-light.png) · [深色总览](dist/1.4.0/preview/overview-dark.png) · [图标侧栏](dist/1.4.0/preview/collapsed.png) · [编辑资料](dist/1.4.0/preview/room-editor.png) · [退出登录](dist/1.4.0/preview/logout.png)

### 1.3.0 验收记录

Windows 独立 EXE 自测 11 项通过，包含真实中继空库启动、演示数据隔离、WebSocket 断线恢复及 Qt 视频解码。[EXE 自测报告](dist/1.3.0/self-test-report.json)

在单台 Windows 电脑上，用新版 Edge EXE 读取 CAUCAFall 跌倒视频并通过 PC 的局域网 IPv4 地址接入。PC 接收到实际 JPEG 帧与风险变化、Edge 的 `PING` 回执、高危事件和录像。验收还检查了 Edge 离线后画面和当前风险清除，以及中继重启后恢复历史告警和回放。物理摄像头及两台独立电脑需在实际部署环境验收。[端到端验收记录](dist/1.3.0/real-edge-acceptance.json)

### 1.2.0 验收记录

Windows x64 源码回归 25 项通过，覆盖先登录后进入工作台、退出回跳、跨端接入、告警工作流、报表归档、列表分页和列控制。独立 EXE 自测包含 Qt 解码 640 × 360 的合成 H.264 视频，以及本地测试账号签发和兑换 Mobile、Edge 接入码。[EXE 自测报告](dist/1.2.0/self-test-report.json)

独立 EXE 自测 10 项通过。安装包已在工作区指定目录完成安装、运行安装版自测（10 项通过）与卸载，并检查了应用文件及卸载登记的清理。该次验证使用静默安装并跳过开始菜单快捷方式。

版本组合为 Manager 1.2.0、API v1、WebSocket 协议 1.0 和 [共享契约草案](../common/contracts/openapi/openapi.yaml)。当前工作区无 Git 提交号。真实 Cloud、Mobile、Edge、OBS 及其性能表现待在团队测试环境验收。Cloud 账号生命周期、SSO、双因素、组织审计和跨工作站报告调度需要相应服务。人员与住户页面读取 Cloud 名单，训练与模型审批由 MLOps 按团队分工接入。

## 产品设计参考

- 从 Milestone XProtect Smart Client 参考多通道视图、告警列表和关联证据的组织方式。PC 将「值班总览」「多画面」「告警中心」作为主要路径，值班员可从待处置队列直接打开事件详情。[XProtect 告警列表](https://doc.milestonesys.com/xprotect/xprotect-smart-client/2025r3/en/add-an-alarm-list-to-a-view)
- 从 Nobi Insights 参考面向护理团队的事件复盘思路。事件详情把风险曲线、录像、处置时间线和人工标签放在同一处，便于回顾一次事件的识别和响应过程。[Nobi Insights](https://www.nobi.life/insights)
- 1.2.0 继续对照 Checklist Design 的 Web App 目录逐条核查。适用情况、界面落点和接口依赖见 [Checklist Design 逐条核对表](CHECKLIST_DESIGN.md)。
