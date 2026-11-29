# Edge 实机联调：缺失文件清单（已解决，附源码上线记录）

> 状态：2026-11-27 **已解决**（ICT 算法包已提供，源码 Edge 实机已上线）；本文保留作来源与踩坑记录。
> 依据：`edge/README.md`（第 59、136 行指出源码运行依赖「与 `edge` 同级的 ICT 算法包」；第 126 行指出发布版/源码建议 Python 3.10）。
> 说明：服务器地址用 `<server-host>`；演示口令见 `backend/app/seed.py`。

## 一、原阻塞项：ICT 算法包（已解决 2026-11-27）

### 1. ICT 算法包（含 `fall_jepa`）—— **已提供并跑通**
- 用户提供 `Fall-JEPA-designed for ICT-v1.0-powered by V4.1.zip`，已解压为仓库根 **`ICT/`**（与 `edge` 同级，含 `fall_jepa/` 源码 + `models/B41_clip.onnx`/`B41_head.onnx` + `weights/B41_head.pt`）。
- 已确认 `fall_jepa/video_io.py` 含 `estimate_motion_states_iter`；`PYTHONPATH=ICT` 下 `import edge.runtime` 成功。
- `ICT/`、`*.onnx`、`*.pt`、`*.zip` 均已加入 `.gitignore`（大模型/第三方算法不入库）。

### 2. 源码 Edge 实机上线（2026-11-27 实测通过）
- 环境：`edge/.venv`（Python 3.13，装 `edge/requirements.txt`）。
- **坑：`opencv-python-headless` 最新 5.x 移除了 `cv2.HOGDescriptor`**（`edge/vision.py:146` 需要），启动报 `AttributeError`；需装 **OpenCV 4.x**：`pip install "opencv-python-headless>=4.10,<5"`。
- **坑：录像上传的 HTTPS 走 `urllib`，只认系统根证书**（`edge/cloud.py` 的 `_open_https`），不会读 `REQUESTS_CA_BUNDLE`。云端 8443 是自签证书 → 事件/告警能到（MQTT），但录像一到 OBS 就 `OBS sync pending (RuntimeError)`。已修：`_trusted_context()` 在系统根之外**追加**加载 `REQUESTS_CA_BUNDLE`/`SSL_CERT_FILE` 指定的 CA（不能替换系统根，否则真正走 OBS 公网证书的 PUT 会失败）。
- **坑：`INGEST_AUTH_TOKEN` 取回时勿带换行**。用 `ssh -tt ... | tr -d '\r'` 会把 `Connection to <host> closed.` 一并写进变量，token 尾部混入文本 → 请求头非法，报 `OBS sync pending (ValueError)`；取值后按 64 位十六进制截取。
- 启动（源码，headless）：
  ```bash
  PYTHONPATH=ICT REQUESTS_CA_BUNDLE=<导出的CA.crt> INGEST_AUTH_TOKEN=<env> \
    edge/.venv/Scripts/python.exe -m edge --headless --autostart
  ```
- 结果：设备 `6c985da1` 在云端 **ONLINE**、上报 `risk≈0.0003 (SAFE)`、`model=1.0.0`（源码 telemetry 字段为合规的 `cpu_percent`，绕过了旧 exe 的 `cpu/memory/gpu` 被拒问题）。
- 注：`mock_room.mp4` 很短（39K），回放结束后持续上报会停；持续在线需更长视频 / RTSP / USB 摄像头。

### 3. 端到端验证成功（跌倒视频，2026-11-27）
- 用 8.2MB 跌倒视频（英文名 `fall_demo.mp4`，规避 OpenCV 中文路径）作为持续源，源码 Edge 检测到跌倒 → **CRITICAL 事件**（Edge 日志 `Local critical event …`）。
- 云端：事件/告警归属 `device=6c985da1`（本机源码 Edge），`trigger=EVENT`、`risk_level=CRITICAL`。
- **手机 App（orgadmin）显示对应「危险 / CRITICAL」告警**（约 17:01–17:02），且 **App 内录像回放与本地上传的跌倒视频一致** → 证明 Edge 事件录像 → 云端 → App playback 回放链路也通。
- 结论：`视频源 → Edge 视觉推理 → 事件+录像 → 云端事件/告警 → Mobile 显示+回放` 全链路闭环。
- **PC 端确认（2026-11-27）**：PC 值班台同一套 `CloudClient`（Python 3.13 venv + `FALLJEPA_PC_INSECURE_TLS=1` 连自签云端）登录 `orgadmin` 后拉取告警 670 条，其中 `device=6c985da1` 命中 **2 条**（`600920a3`、`40f8fe7b`，`trigger=EVENT`）→ **PC 端可见**；四端（Edge 实机 / 云端 / PC / Mobile）闭环齐备。注：该新设备未绑定房间，`room/room_name` 为空。
- **PC GUI 可视化复核（2026-11-29）**：在值班台图形界面「切换连接 → 数据来源：真实联通 · Cloud」登录 `orgadmin` 后，顶部显示「● 真实联通 · Cloud / 实时连接」，值班总览为 **活跃告警 684、在线设备 4/6**；进入「告警中心」按设备号搜索 `6c985da1` 命中 **2 条**（`11-27 17:01:52`、`11-27 17:03:07`，高危 / 待分派 / 未接手）→ 实机告警在 **PC GUI 界面内直接可见**，不再只是脚本结论。
  - 注意 1：启动 GUI 的进程必须带 `FALLJEPA_PC_INSECURE_TLS=1`，否则登录报「云端 TLS 验证失败（TLS_ERROR）」（自签证书）。
  - 注意 2：实机设备未绑定房间，搜索框按 `Room104` 搜不到；应按**设备号**或**告警编号**检索。
- **活的联调复验（2026-11-29）**：重启本机源码 Edge（跌倒视频）后，边缘日志逐条 `Local critical event`，云端活跃告警由 684 → 691，值班总览「待处置队列」实时出现 `6c985da1` 的新告警（19:40–19:43），设备管理页「Edge 实机 Room104 B」为 **在线 · model 1.0.0**，房间卡显示「安全 8%」；本地 `events` 表 `media_synced=0` 计数归零 → 录像上传链路同样打通。

## 二、已在仓库内、**无需外找**（可直接取用/复制）
2. **B41 模型**：`B41_clip.onnx`、`B41_head.onnx`
   - 现成位置：`edge/dist/Fall-JEPA-Edge/_internal/edge/models/`（另有 `.build/Fall-JEPA-Edge-Debug-old/_internal/edge/models/`）。
   - 源码运行需放到：`edge/models/`（源码 `resolve_model_dir` 默认查找；当前 `edge/models` 为空/不存在）。**可由我复制，不必你找。**
3. **common 契约目录**：仓库根 `common/`（README 重构建需要），**已存在**。
4. **Edge 源码**：本仓库 `edge/`，**已存在**。

## 三、环境/依赖（不是"文件"，但需准备）
5. **Python 3.10**：README 第 126 行指明发布版与源码建议 **Python 3.10**；本机当前为 3.13/3.14，如无 3.10 需安装（python.org 或 `py -3.10`）。
6. **Edge Python 依赖**：`edge/requirements-dev.txt`（PySide6、onnxruntime、opencv、paho-mqtt、psutil 等），联网 `pip install -r` 即可，非"缺失文件"。
7. **MQTT 认证**：当前 Broker 匿名 1883 可用；若走 IoTDA/TLS，需要 `FALLJEPA_MQTT_PASSWORD` 及 CA/客户端证书（由 Cloud 提供）。
8. **OBS 录像上传凭据/接口**：仅"验证事件录像上传"时需要；云端 `.env` 已有 OBS AK/SK 与 signer/finalizer 接口，**非缺失**。

## 四、可选（视联调范围）
9. **PC 中继接入密钥**：仅走 PC 中继时需要；走 Cloud 不需要。
10. **正式 CA 证书链**：当前可用「自签证书 + `REQUESTS_CA_BUNDLE=<导出的 CA.crt>`」联调；若换正式证书则无需自签信任配置。

## 五、最小获取清单（你去找这些）
- [ ] **ICT 算法包**（与 `edge` 同级；含 `fall_jepa`）—— 唯一真正阻塞源码 Edge 的文件。
- [ ] **Python 3.10** 安装包（若本机没有）。
- [ ] （仅需要时）MQTT 密码 / OBS 上传凭据 / PC 中继密钥。

## 六、若拿不到 ICT 算法包
源码 Edge 无法运行；只能改用：
- **A**：改后端契约，兼容旧 exe 的 `cpu/memory/gpu` telemetry 字段（需重建 `falljepa-cloud` 镜像）；
- **C**：临时 `docker cp` hot-patch 容器内契约包 + 重启，先验证上线（临时）。

> 备注：dist 打包 exe 已内含算法与模型，能直接运行；其唯一阻塞是**旧 exe 的 telemetry 字段**（`cpu/memory/gpu`）被后端新 schema（`cpu_percent/...` + `extra_forbid`）拒绝。当前云端模拟器（Room101-103）不受影响，仍在线上报。