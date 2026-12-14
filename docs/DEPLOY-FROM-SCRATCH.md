# 从零迁移部署手册（换一台服务器 / 换一套华为云）

> 适用：把本项目部署到**另一台 ECS + 新 RDS/DCS/OBS**，或恢复一套演示环境。
> 本手册只说"做什么、填什么、怎么验"，逐步可照做；命令在**服务器**上执行，标注「本机」的除外。
> 依赖版本以仓库为准：后端 Python 3.12（容器内）、uvicorn **单 worker**、PostgreSQL 16、Redis 5.0（`protocol=2`）。

---

## 0. 交付包构成（`deploy/make-bundle.py` 生成）

| 包 | 内容 | 大小量级 | 是否需要 |
|---|---|---|---|
| `Fall-JEPA-deploy-core-<date>.zip` | 全部源码（backend / edge / pc_manager / mobile / common / deploy / docs）+ 配置模板 + 校验清单 | ~8 MB | **必须** |
| `Fall-JEPA-deploy-models-<date>.zip` | `Fall-JEPA-designed for ICT-v1.0-powered by V4.1/models/*.onnx`（F42_clip + F42_head）+ `weights/person_ssdlite320.pth`（F42 人体检测）+ `weights/F42_head.pt` | ~260 MB | 仅**源码跑 Edge 1.2.0(F42)** 需要；纯云端部署不需要 |
| `Fall-JEPA-deploy-apk-<date>.zip` | `app-debug.apk`（50MB） | ~49 MB | 演示 Android 端需要；也可用 Android Studio 自行构建 |
| `Fall-JEPA-deploy-clients-<date>.zip` | `pc_manager/dist`（1.5.0 `EquiGuard.exe` 与 `EquiGuard-Setup.exe`）+ `edge/dist/Fall-JEPA-Edge`（1.2.0 F42 构建） | ~940 MB | 想**免构建直接双击**客户端时需要；Edge 也可用源码方式（见 7.3） |

> 也可直接用 `git clone https://github.com/du-ID/Fall-jepa.git` 取 core 内容，等价。

---

## 1. 准备云资源（华为云控制台）

| 资源 | 规格建议 | 备注 |
|---|---|---|
| ECS（Flexus 或其他） | 2C2G / 40GiB / 公网 IP | 2C2G 构建镜像必须先加 **2G swap** |
| RDS for PostgreSQL | 16，库名 `falljepa` | 内网域名连接；放行 ECS 内网 IP（`/32` 白名单） |
| DCS for Redis | 5.0 | 内网域名；客户端必须 `protocol=2`（RESP2） |
| OBS | 任意桶 | 用 **virtual-hosted** 风格；需要 AK/SK |
| SMN | 主题（可选） | 只有邮件升级通知用；可留空复用 S3 AK/SK |
| 安全组 | 入方向 22 / 8443（或 443）/ 1883 | 1883 仅供 Edge 上行 MQTT |

---

## 2. 服务器初始化

```bash
# swap（2C2G 构建必需）
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Docker + Compose 插件
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
docker version && docker compose version
```

---

## 3. 上传与解压

```bash
sudo mkdir -p /opt/falljepa && sudo chown $USER:$USER /opt/falljepa
unzip Fall-JEPA-deploy-core-<date>.zip -d /opt/falljepa
cd /opt/falljepa
```

若 Edge 要跑在这台（或在另一台机器跑源码 Edge），再解压模型：

```bash
unzip Fall-JEPA-deploy-models-<date>.zip -d /opt/falljepa     # 得到 Fall-JEPA-designed for ICT-v1.0-powered by V4.1/{models,weights}
```

---

## 4. 配置（**必改项集中在这里**）

### 4.1 顶层 `.env`（Nginx 用）

```bash
cp .env.production.example .env
```

| 变量 | 填什么 |
|---|---|
| `DOMAIN` | 域名；没有域名就填**服务器 IP**（自签证书场景） |
| `LETSENCRYPT_EMAIL` | 邮箱（仅用 certbot 时） |
| `EDGE_UPSTREAM` | Edge MJPEG 上游，形如 `<edge-host>:9100`；不接实时预览可留空 |

### 4.2 后端 `backend/.env.docker`

```bash
python3 deploy/gen-secrets.py          # 由 example 生成，自动填 JWT_SECRET / INGEST_AUTH_TOKEN / LIVE_SECRET / METRICS_TOKEN 等
```

再按新环境改这几项（其余保持默认）：

| 变量 | 填什么 |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://<用户>:<密码>@<RDS内网域名>:5432/falljepa` |
| `REDIS_URL` | `redis://:<密码>@<DCS内网域名>:6379/0` |
| `S3_ENDPOINT` / `S3_BUCKET` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` | OBS 桶与 AK/SK |
| `SMN_TOPIC_URN` | SMN 主题 URN（可选；AK/SK 留空则复用 S3） |
| `LIVE_STREAM_BASE_URL` | `https://<域名或IP>:8443/edge`（无域名时与 Nginx 入口一致） |
| `PUSH_PROVIDER` | 保持 `mock`（未接 FCM/APNs） |
| `BOOTSTRAP_DEMO_USERS` | 首次启动设 `true` 建演示账号，**建完改回 `false` 再重启** |

> `backend/.env.docker` 含密钥，**不要提交、不要随包外发**；`gen-secrets.py` 只在部署机本地跑。

### 4.3 证书

- 有域名：`sh deploy/init-letsencrypt.sh`（certbot webroot，自动续期）；
- 无域名：`sh deploy/init-selfsigned-cert.sh`（自签，客户端需信任该 CA）。

---

## 5. 启动与建库

```bash
cd /opt/falljepa
docker compose up -d --build          # 首次构建约 5–10 分钟（有 swap 才稳）
docker compose ps                     # 期望 falljepa-cloud / falljepa-mqtt / falljepa-nginx 均 Up
```

- 容器启动命令内置 `python -m app.migrate && exec uvicorn ...`，**迁移失败则容器不启动**；
- 多实例部署时全部设 `MIGRATE_ON_START=false`，并先单独跑一次 `docker compose run --rm falljepa python -m app.migrate`。

---

## 6. 验收（按顺序）

```bash
curl -k https://127.0.0.1:8443/health          # → 200

# 校验脚本都在容器内跑：先拷进容器，再带 PYTHONPATH 执行
for f in verify-cloud-services verify-obs verify-smn verify-recording-e2e verify-edge; do
  docker cp deploy/$f.py falljepa-cloud:/app/$f.py
  docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/$f.py
done
```

预期依次看到：全部通过 → `OBS_OK` → `SMN_OK` → `RECORDING_E2E_OK` → `EDGE_E2E_OK`。
（`verify-smn.py` 需要 SMN 已配置并绑定邮箱；未配置可跳过。）

演示数据复位与"在线设备"开关见 `DEPLOY-CHECKLIST.md` **第 12 节**。

---

## 7. 各客户端指向新环境

### 7.0 免构建：直接用打包好的客户端

| 产物 | 位置（clients 包内） | 用法 |
|---|---|---|
| PC 值班台 | `pc_manager/dist/1.5.0/EquiGuard.exe` | 双击运行；自签证书需先设环境变量 `FALLJEPA_PC_INSECURE_TLS=1` |
| PC 安装包 | `pc_manager/dist/1.5.0/EquiGuard-Setup.exe` | 安装后从开始菜单启动 |
| Edge（旧包） | `edge/dist/Fall-JEPA-Edge/Fall-JEPA-Edge.exe` | ⚠️ 该 dist 未随源码重打包，telemetry 字段仍是旧的 `cpu/memory/gpu`，会被云端 422 拒绝 → **Edge 请用 7.3 源码方式** |
| Android | `apk` 包内 `app-debug.apk` | `adb install -r app-debug.apk` |

### 7.1 PC 值班台

```powershell
# 有 Python 3.13 环境时（PySide6 需 3.13）
$env:FALLJEPA_PC_INSECURE_TLS="1"   # 仅自签证书时需要
py -3.13 -m pc_manager --cloud
```

在「切换连接 → 数据来源：真实联通 · Cloud」填 `https://<域名或IP>:8443`、`wss://<域名或IP>:8443/api/v1/ws/stream` 与机构账号。
或直接改 `%LOCALAPPDATA%\Fall-JEPA\PC Manager\connection.json` 的 `base_url` / `ws_url`。

### 7.2 Android

在 `mobile/android/local.properties` 设 `FJ_CLOUD_BASE=https://<域名或IP>:8443`，`sdk.dir=<Android SDK 路径>`；
自签证书需把 CA 放进 `app/src/main/res/raw/`（或导出 `.crt` 交给 `network_security_config.xml`），然后：

```bash
cd mobile/android && ./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### 7.3 Edge（源码运行 / 实机接入）

```bash
cd /opt/falljepa
python3 -m venv edge/.venv && edge/.venv/bin/pip install -r edge/requirements.txt
edge/.venv/bin/pip install "opencv-python-headless>=4.10,<5"   # 5.x 删了 HOGDescriptor，必装 4.x
export PYTHONPATH=ICT REQUESTS_CA_BUNDLE=/opt/falljepa/certs/ca.crt INGEST_AUTH_TOKEN=<第 4.2 步生成的值>
edge/.venv/bin/python -m edge --headless --autostart
```

设备需先在云端用**接入码**注册；注册成功后 `device_id` 写入 `config.json`。Windows 上路径同理，`server_ca.crt` 换成自签 CA。

---

## 8. 常见坑（均已踩过）

| 现象 | 原因 / 处理 |
|---|---|
| 容器起不来、日志无 DB 连接 | RDS 白名单未放行 ECS 内网 IP，或实例未运行（`/dev/tcp/<ip>/5432` 报 No route to host） |
| Redis 连接报协议错误 | DCS 5.0 需 `protocol=2`（RESP2），仓库默认已配 |
| 录像上传一直 pending | Edge 的 `_open_https` 只认系统根证书；`REQUESTS_CA_BUNDLE` 会在系统根**之上追加**，已修复（勿改成"替换"） |
| PC 登录报「云端 TLS 验证失败」 | 自签证书需 `FALLJEPA_PC_INSECURE_TLS=1` |
| App 提示证书不受信 | 需 `network_security_config` + 内置 trust anchor |
| Edge 启动 `AttributeError: HOGDescriptor` | OpenCV 装成 5.x，降回 4.x |
| Edge 上报 422 telemetry | 用了旧 dist exe（`cpu/memory/gpu` 字段）；源码 Edge 的 `cpu_percent` 才合规 |
| 画面 404 / 实时预览不可用 | Edge 端点应为 `POST /api/v1/devices/{id}/live-sessions`，App 走 MJPEG（不是 WebRTC） |
| 演示数据被"刷爆" | 模拟 Edge 每几秒发 EVENT，挂 5 分钟≈+39 条告警，演示完立刻 `docker stop falljepa-edge` |
| `git push` 报 `Recv failure: Connection was aborted` | HTTP/2 被中间网络重置，改 `git config http.version HTTP/1.1` |
| 2C2G 构建 OOM | 必须先加 swap，或改用 SWR 远程镜像（`FALLJEPA_IMAGE=...` + `docker compose pull`） |

---

## 9. 迁移检查单（打完勾就算部署完成）

- [ ] `docker compose ps` 三个容器 Up
- [ ] `curl -k https://<host>:8443/health` = 200
- [ ] `verify-cloud-services.py` 全通过、`verify-obs.py` = OBS_OK
- [ ] 浏览器打开 `https://<host>:8443/` 能登录（`seed.py` 里的机构账号）
- [ ] PC 值班台能拉到告警与在线设备
- [ ] App 能登录并看到告警列表（含房间名）
- [ ] Edge 注册成功、设备显示"在线"、跌倒视频能产生 CRITICAL 事件
- [ ] 录像可回放（App 或 PC）
- [ ] 演示前数据复位脚本已备份（`deploy/demo-plan-today.py` + `demo-clean-today.py`）