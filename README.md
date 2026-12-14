# Fall-JEPA

面向养老 / 康养场景的**跌倒风险监测与告警处置平台**，由**四端一云**组成：Edge 边缘推理端（Windows 桌面）、PC 值班台（Windows 桌面）、移动端 App（Android）、云端服务。

- 云端后端：Python 3.12 + FastAPI + SQLAlchemy + Alembic
- 云端控制台：浏览器单页（原生 JS，无构建步骤）
- Edge 端：PySide6 桌面 + ONNX 推理（`edge/`）；另有命令行模拟器 `simulator/` 用于云上联调
- PC 值班台：PySide6 桌面（`pc_manager/`），支持 Edge 中继 / Cloud / 演示三种连接
- 移动端：Android（Kotlin + Jetpack Compose，`mobile/`）
- 部署：Docker Compose（backend + Nginx，可选 certbot）；桌面端与安卓端各自打包

---

## 功能

| 模块 | 能力 |
|---|---|
| 风险监测 | Edge 上报风险曲线与事件，云端按阈值判定 `WARNING` / `CRITICAL` |
| 告警处置 | `NEW → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → RESOLVED`，支持延后升级与恢复 |
| 告警规则 | 最小风险阈值、冷却时间、持续 N 秒、分级升级到指定角色 |
| 家属端 | 机构管理员代开户并绑定住户；家属在 App 查看绑定住户的事件、告警、录像与实时预览 |
| 设备运维 | 心跳、运行指标（CPU/GPU/内存/帧率/队列）、在线状态、风险历史 |
| 模型 OTA | 模型注册、灰度发布、按设备下发、回滚 |
| App 版本 | 灰度发布、强制更新、组织定向、安装统计（Android / iOS / HarmonyOS） |
| 实时预览 | 云端只签发短时 token，视频流由 Edge 直供（MJPEG），不经云端转发 |
| 审计与指标 | 关键操作与越权拒绝留痕；Prometheus `/metrics` |

## 架构

```
                 ┌────────── 四端 ──────────┐
 PC 浏览器(控制台) │  PC 值班台   移动端 App     Edge 边缘端
                 │  (Windows)  (Android)     (Windows/ONNX)
                 └────┬──────────┬──────────────┬────┘
                      │ HTTPS    │ HTTPS        │ MQTT / REST 摄入
                      ▼          ▼              ▼
                 ┌──────────────── Nginx :8443 ─────────────────┐
                 │              FastAPI（uvicorn 1 worker）        │
                 │  REST / WS / 静态 ──► RDS PostgreSQL           │
                 │                   ──► DCS Redis（广播 + 锁）     │
                 │                   ──► OBS（录像）/ SMN（告警兜底） │
                 │  /edge/* ──► Edge 供流（MJPEG，同域反代）        │
                 └─────────────────────────────────────────────────┘

 PC 值班台 ⇄ Edge：本机中继（HTTP :8766），无云直连联调用
 实时画面/事件录像：Edge →（中继或云）→ PC / App；视频不落云端存储
```

### 三类身份与鉴权

| 身份 | 凭证 | 用途 |
|---|---|---|
| 控制台 / App 用户 | JWT（access 30 分钟，refresh 7 天） | 管理、查看、处置 |
| Edge / 设备 | `INGEST_AUTH_TOKEN` | 上报心跳、事件、接收命令与模型 |
| 录像播放 | 短期签名 URL（300 秒） | 直接播放对象存储或本地文件 |

## 目录结构

```
backend/            FastAPI 云服务、迁移、测试、控制台静态资源
common/             共享契约（OpenAPI、enums、Python SDK）
edge/               Edge 边缘端（PySide6 + ONNX，含 design.md / tests）
pc_manager/         PC 值班台（PySide6，含 installer.iss / mock_cloud）
mobile/             移动端 Android 源码（Kotlin + Compose，含 docs/、mockcloud/）
Fall-JEPA-designed for ICT-v1.0-powered by V4.1/   Fall-JEPA 算法包源码（V4.1 / F42；fall_jepa + 训练/导出脚本）；F42 模型/权重体积大不入库，需另行提供（见 docs/EDGE-MISSING-FILES.md）
simulator/          命令行 Edge 模拟器（云上联调/演示用）
deploy/             Nginx 模板、证书脚本、cloud-up/down、联调校验脚本
scripts/            CI 与辅助脚本
To_PC/              控制台 / PC 接口文档
To_Mobile/          移动端接口文档
DEPLOY.md           云服务器部署手册
DEPLOY-CHECKLIST.md 部署与验收清单（含各云服务验收命令）
```

## 各端运行方式

| 端 | 位置 | 启动 |
|---|---|---|
| 云端（backend + nginx） | `backend/` | 见下方「快速开始」与 `DEPLOY.md` |
| Edge 边缘端 | `edge/` | Windows：`python -m edge`（依赖 `edge/requirements.txt`），或 `build.ps1` 打包 EXE |
| PC 值班台 | `pc_manager/` | Windows：`python -m pc_manager`（依赖 `pc_manager/requirements.txt`），或 `build-installer.ps1` |
| 移动端 App | `mobile/android/` | Android Studio 打开 Gradle 工程，或 `./gradlew assembleDebug` |
| 命令行 Edge 模拟器 | `simulator/` | `python simulator/simulator.py --keep-alive --host <cloud-host> --port 8000` |

> Windows 桌面端需 Python 3.10+ 与各自 requirements；打包产物在各自 `dist/`（已 gitignore，不入库）。
> Edge 源码运行依赖 Fall-JEPA V4.1 算法包（F42：`F42_clip.onnx` + `person_ssdlite320.pth`，另需 `torch`/`torchvision` 人体检测依赖），runtime 自动定位；模型/权重体积大未入库，获取与放置方式见 `docs/EDGE-MISSING-FILES.md`。
> 四端与云端的接口约定见 `To_PC/`、`To_Mobile/`，联调与验收见 `DEPLOY-CHECKLIST.md`。

## 快速开始（本机 Docker）

前置：Docker 24+、Docker Compose v2、Python 3.12（仅用于生成配置）。

```bash
# 1. 生成本地配置与随机密钥
cp backend/.env.docker.example backend/.env.local
python3 deploy/gen-secrets.py        # 生成 backend/.env.docker；本地可复制同名项到 .env.local

# 2. 生成本机自签证书
PROJECT=falljepa-local DOMAIN=localhost sh deploy/local-init-cert.sh

# 3. 启动（backend + nginx，含容器内 Edge 供流）
docker compose -p falljepa-local \
  -f docker-compose.yml -f docker-compose.override.yml -f docker-compose.local.yml \
  up -d --build falljepa nginx

# 4. 访问
#   https://localhost:10443/     控制台（自签证书需手动信任）
#   首次启动会创建演示账号，密码见 backend/app/seed.py
```

本地端口特意与常见的 8000/443 错开（后端 `18000`、HTTP `10080`、HTTPS `10443`、Redis `16379`）。

## 本地开发与测试

```bash
# 依赖
python -m pip install -r backend/requirements-dev.txt
python -m pip install -e common/sdk/python

# 全量测试（后端，pytest）
cd backend && python -m pytest -q

# CI 同款检查（lint + test）
bash scripts/ci.sh
```

CI 配置见 `.github/workflows/ci.yml`：Python 3.12 上跑 `scripts/ci.sh`，另有一个 Docker 构建任务。

## 部署到云服务器

完整步骤（含 Nginx、TLS、IP 过渡方案、SWR 镜像分发）见 **[DEPLOY.md](DEPLOY.md)**。要点：

1. **证书**：有域名且已备案时用 Let's Encrypt；未备案阶段可用 `IP:8443 + 自签证书`，配置见 DEPLOY.md 第 13 节。
2. **镜像分发**：服务器内存/带宽紧张时，本地构建后推华为云 SWR，服务器同区域内网拉取（第 14 节）。
3. **单实例约束**：`uvicorn --workers 1`。事件总线与派发锁在单进程内实现，接 Redis 后才支持多实例广播。

```bash
# 服务器侧（示例，镜像地址按实际填写）
cd /opt/falljepa
export COMPOSE_FILE=docker-compose.yml:docker-compose.ip.yml
docker compose up -d --no-build
curl -kI https://<server-host>:8443/health
```

## 接口文档

| 文档 | 面向 |
|---|---|
| [To_PC/To_PC.md](To_PC/To_PC.md) | PC 控制台（管理端），含告警状态机、模型 OTA、审计、WebSocket |
| [To_Mobile/To_Mobile.md](To_Mobile/To_Mobile.md) | 移动端 App，含家属开户流程、推送、App 更新、实时视频 |

契约源文件：`common/contracts/openapi/openapi.yaml`。运行后也可访问 `https://<server-host>:8443/docs` 查看 Swagger。

## 角色与数据范围

| 角色 | 范围 | 典型职责 |
|---|---|---|
| `SYSTEM_ADMIN` | 全部机构 | 建机构、建机构管理员、全局审计 |
| `ORGANIZATION_ADMIN` | 本机构 | 房间/住户/设备、家属开户、告警规则 |
| `CARE_STAFF` | 本机构 | 查看与处置告警 |
| `VIEWER` | 本机构 | 只读 |
| `FAMILY` | 绑定住户 | 查看事件、告警、录像、实时预览（不可处置） |

演示账号由 `backend/app/seed.py` 在空库时创建，账号与密码以该文件为准；生产环境请把 `BOOTSTRAP_DEMO_USERS` 设为 `false` 并修改初始密码。

## 已知限制

| 项 | 说明 |
|---|---|
| 推送 | 默认 `PUSH_PROVIDER=mock`。真实推送需受信任 HTTPS 证书 + 华为 AGC / FCM / APNs 配置 |
| 实时预览 | 视频由 Edge 直供。Edge 与观看端网络不可达时无法出图 |
| 多 Edge | 当前 `LIVE_STREAM_BASE_URL` 为单值，多机构多 Edge 需按设备路由 |
| 录像存储 | 默认本地目录；长期录像建议 OBS/对象存储并加数据盘 |
| 通知房间名 | 未建立 Camera→Room 主数据时，通知里可能显示「未知房间」 |

## 文档与演示物料

- 部署与运维：[DEPLOY.md](DEPLOY.md)
- 后端说明：`backend/README.md`
- 模拟器说明：`simulator/README.md`
- 演示截图 / 录屏：放置在 `docs/screenshots/`（待补充）

## 许可证

本项目基于 [MIT License](LICENSE) 开源。

## 免责声明

本项目用于技术验证与演示，不构成医疗器械，不可用于临床诊断或替代人工监护。涉及真实人员安全时，请结合专业设备与人工值守。