# Edge 实机联调：缺失文件清单（待寻找）

> 用途：列出**源码方式运行 Edge** 时，当前仓库中**未找到**、需要你另行提供的文件/依赖。
> 依据：`edge/README.md`（第 59、136 行指出源码运行依赖「与 `edge` 同级的 ICT 算法包」；第 126 行指出发布版/源码建议 Python 3.10）。
> 说明：服务器地址用 `<server-host>`；演示口令见 `backend/app/seed.py`。

## 一、阻塞项（必需，当前仓库完全没有）

### 1. ICT 算法包（含 `fall_jepa`）—— **最关键缺失**
- **用途**：`edge/runtime.py` 顶层 `from fall_jepa.video_io import estimate_motion_states_iter`，源码 Edge 的视觉推理必需。
- **README 依据**：`edge/README.md` 第 59 行「从源码运行时，默认查找**工作区算法包**」；第 136 行「重构建需要保留**与 `edge` 同级的 ICT 算法包**及 `common` 契约目录」。
- **期望位置（任选其一）**：
  - 仓库根放 **`ICT/`**（与 `edge` 同级），内部含 `fall_jepa` 包；
  - 或提供可 `pip install` 的 **`fall_jepa` wheel（.whl）**。
- **必须包含**：`fall_jepa/video_io.py`（函数 `estimate_motion_states_iter`）及其推理依赖模块。
- **验证**：`python -c "import fall_jepa.video_io"` 成功。
- **现状证据**：全仓 `find` 无 `ICT` / `fall_jepa`；`edge/dist/Fall-JEPA-Edge/_internal` 里的算法是 **PyInstaller 冻结产物**（PYZ），不能给源码 `import`，也不能反推出源码。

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