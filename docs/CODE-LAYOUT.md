# Fall-JEPA 四端代码位置分布（Code Layout）

> 本文说明仓库内**云端 / PC 值班台 / 移动端 / EDGE 端**四端代码以及**共享契约、模拟器、部署脚本**的位置分布与关键入口，便于定位与交接。
> 约定：接口契约以后端（`common/contracts` + `backend` 实现）为准，PC/移动/EDGE 对齐后端。

## 0. 仓库总览

```
Fall-JEPA/
├─ backend/            # 云端服务（FastAPI + SQLAlchemy + Alembic）
├─ common/             # 共享契约（OpenAPI/AsyncAPI/错误码/枚举）与 Python SDK
├─ pc_manager/         # PC 值班台（PySide6 桌面端）
├─ mobile/             # 移动端（Android，Kotlin + Jetpack Compose）
├─ edge/               # EDGE 端（PySide6 + ONNX，采集/推理/上报/录像）
├─ ICT/                # 算法包（训练/推理/导出/模型/权重，A 组交付）
├─ simulator/          # EDGE 联调模拟器（MQTT 上报 + MJPEG 供流/会话录像）
├─ deploy/             # 部署与联调校验脚本、nginx/mosquitto 配置
├─ docs/               # 设计/交接文档
├─ scripts/            # 工具脚本（如 check_schema.py 契约校验）
├─ To_PC/ 、To_Mobile/  # 对外接口文档（另见 mobile/docs/）
├─ Dockerfile          # 后端镜像（含启动自动迁移）
├─ docker-compose*.yml # 本地/容器/生产编排
├─ DEPLOY.md / DEPLOY-CHECKLIST.md
└─ README.md / LICENSE
```

## 1. 云端 backend/（FastAPI）

| 类别 | 位置 |
|---|---|
| 应用入口 | `backend/app/main.py` |
| 配置 | `backend/app/config.py` |
| 数据模型（ORM） | `backend/app/models.py` |
| HTTP 路由 | `backend/app/routers/`（`auth / devices / alarms / alarm_rules / events / live_sessions / recordings / family / residents / organizations / users / commands / models / app_releases / notifications / audit_logs / metrics / health / ingest / stream / enrollments / mock_push`） |
| 业务服务 | `alarm_rules_service.py`、`history_service.py`、`notification_service.py`、`email_provider.py`（163 SMTP）、`smn_provider.py`、`push_provider.py`（FCM，网络受限）、`ota_service.py`、`retention_service.py`、`storage.py`（OBS）、`live_session.py`（会话/令牌/预览地址）、`message_handler.py`、`mqtt_consumer.py`、`mqtt_downlink.py`、`events_bus.py`、`audit.py`、`distributed_lock.py`、`seed.py` |
| 序列化 | `backend/app/serializers.py`、`response.py`、`errors.py` |
| 内置控制台 | `backend/app/static/`（`index.html` 等，原生 JS 单页） |
| 数据库迁移 | `backend/migrations/versions/`（Alembic，head `c4d5e6f7a8b9`） |
| 测试 | `backend/tests/`（pytest，SQLite 隔离） |
| 依赖/配置 | `backend/requirements.txt`、`requirements-dev.txt`、`alembic.ini`、`pytest.ini` |

> 容器启动执行 `python -m app.migrate`（`alembic upgrade head`，`MIGRATE_ON_START` 可关）。

## 2. 共享契约 common/ 与对外文档

| 内容 | 位置 |
|---|---|
| REST 契约 | `common/contracts/openapi/openapi.yaml` |
| WebSocket 消息契约 | `common/contracts/asyncapi/asyncapi.yaml` |
| 错误码 | `common/contracts/errors/error_codes.yaml` |
| 枚举 | `common/contracts/enums/enums.yaml` |
| Python SDK | `common/sdk/python/falljepa_contracts/`（`models.py`、`enums.py`、`generate.py`） |
| 对外接口文档 | 根目录 `To_PC/`、`To_Mobile/`；`mobile/docs/To_PC.md`、`mobile/docs/To_Mobile(1).md`、`mobile/docs/integration-v1.0/` |
| 契约校验 | `scripts/check_schema.py` |

## 3. PC 值班台 pc_manager/（PySide6）

| 类别 | 位置 |
|---|---|
| 入口 | `pc_manager/launch.py`、`pc_manager/__main__.py` |
| 主窗口/页面 | `pc_manager/ui/window.py`（主窗与调度）、`ui/pages.py`（各业务页）、`ui/dialogs.py`、`ui/widgets.py`、`ui/media.py`（视频面板）、`ui/theme.py`、`ui/notifications.py`、`ui/analytics.py`、`ui/workspace.py`、`ui/enrollment.py` |
| 网络/数据 | `pc_manager/client.py`（CloudClient REST/WebSocket）、`service_api.py`、`edge_relay.py`（本机中继 MJPEG 服务） |
| 模拟/演示 | `pc_manager/mock_cloud.py`、`mock_data.py`、`mock_mqtt.py` |
| 自测/测试 | `self_test.py`；`pc_manager/tests/` |
| 打包 | `build.ps1`（PyInstaller，产物 `dist/<ver>/EquiGuard.exe`）、`build-installer.ps1`（Inno Setup，`EquiGuard-Setup.exe`；1.5.0 起品牌改为「守衡·EquiGuard」） |

## 4. 移动端 mobile/（Android · Kotlin + Compose）

| 类别 | 位置 |
|---|---|
| 工程 | `mobile/android/`（`settings.gradle.kts`、`build.gradle.kts`、`app/`；`local.properties` 填 SDK 与云端地址） |
| 入口/导航 | `mobile/android/app/src/main/java/com/falljepa/mobile/MainActivity.kt` |
| 网络层 | `.../network/`：`Dtos.kt`、`FallJepaApi.kt`（Retrofit）、`CloudClient.kt`、`TokenAuthenticator.kt`、`LocalDemoApi.kt` |
| 数据/状态 | `.../data/`：`Models.kt`（领域模型）、`MainViewModel.kt`、`FallJepaRepository.kt`、`SnapshotStore.kt`、`AppInstallReporter.kt` |
| 页面 | `.../ui/screens/`：`AlertsScreen`、`AlarmDetailScreen`、`HistoryScreen`、`PlaybackScreen`、`LoginScreen`、`AccountScreen`、`DeviceScreen` |
| 组件/主题 | `.../ui/components/`、`.../ui/theme/`、`.../ui/icons/` |
| 实时预览 | `.../live/`：`MjpegPlayerController`、`LivePlayerController`、`LiveVideoPanel`、`VideoSource`、`LiveSessionCoordinator`、`WebRtcClient`、`CloudSignaling` |
| 推送 | `.../push/AlarmNotifier.kt`；FCM 变体在 `app/src/fcm/` 与 `app/src/noFcm/`（`BackgroundPush.kt`） |
| 测试 | `mobile/android/app/src/test/`（`DtoConversionTest`、`SnapshotStoreTest` 等） |
| 演示/模拟 | `mobile/mockcloud/`（Node 服务、`启动演示.bat`、`edge_webrtc.py`） |
| 接口文档 | `mobile/docs/To_PC.md`、`mobile/docs/To_Mobile(1).md` |
| 构建 | `./gradlew :app:assembleDebug` → `app/build/outputs/apk/debug/app-debug.apk`；离线演示包 `-PfjOfflineDemo=true`（包名 `com.falljepa.mobile.preview`） |

## 5. EDGE 端 edge/（PySide6 + ONNX）

| 类别 | 位置 |
|---|---|
| 入口/编排 | `edge/launch.py`、`edge/__main__.py`、`edge/app.py`（`EdgeService`：采集/推理/上报/录像编排） |
| 采集/推理 | `edge/video.py`（`VideoSource`、`EventRecorder`）、`edge/runtime.py`（`InferenceWorker`）、`edge/vision.py`、`edge/risk.py` |
| 上云通信 | `edge/cloud.py`（MQTT `CloudBridge`、OBS 上传）、`edge/relay.py`（本机中继逐帧上报）、`edge/enrollment.py`（接入码兑换） |
| 实时预览 | `edge/live.py`（WebRTC 接口骨架，实际 WebRTC 待定） |
| 运维 | `edge/ota.py`（模型 OTA）、`edge/store.py`（本地 SQLite）、`edge/config.py`（配置）、`edge/ui.py`/`ui_records.py`（本地 UI）、`self_test.py` |
| 配置/模型 | `edge/config.example.json`（演示 ID 全 0 占位）、`edge/models/`（运行时模型目录）、`edge/requirements.txt` |
| 测试/打包 | `edge/tests/`；`build.ps1`（PyInstaller，产物 `dist/`） |
| 算法包（A 组） | `ICT/`：`train.py`、`infer.py`、`export.py`、`fall_jepa/`、`models/`、`weights/`、`requirements.txt` |

## 6. 模拟器 simulator/（联调）

| 文件 | 作用 |
|---|---|
| `simulator/simulator.py` | 模拟 EDGE 的 MQTT 遥测/风险/事件上报 |
| `simulator/live_server.py` | 模拟 EDGE 的 MJPEG 供流 + 会话录像（`/live.mjpg`、`/live-recordings/{sid}__{camera}.mjpg`，默认端口 9100） |
| `simulator/mock_clients.py`、`simulator/tests/test_live_camera.py` | 辅助与测试 |

## 7. 部署 deploy/ 与编排

| 类别 | 位置 |
|---|---|
| 镜像/编排 | 根 `Dockerfile`；`docker-compose.yml`（基础）、`docker-compose.ip.yml`（生产/云主机）、`docker-compose.local.yml`、`docker-compose.override.yml` |
| 反向代理/MQTT | `deploy/nginx/`、`deploy/mosquitto/` |
| 启停/发布 | `deploy/cloud-up.sh`、`cloud-down.sh`、`push-swr.sh`、`release-1.1.1.sh`、`server-release-1.1.1.sh`、`init-letsencrypt.sh`、`init-selfsigned-cert.sh`、`local-init-cert.sh`、`notify-on.sh`、`notify-off.sh` |
| 数据/演示 | `deploy/seed-edge-devices.py`、`demo-clean-today.py`、`demo-plan-today.py`、`reset-demo-data.py`、`fix-unknown-room-alarms.py`、`set-user-email.py`、`gen-secrets.py`、`make-bundle.py` |
| 联调校验 | `deploy/verify-*.py`（cloud-services / e2e / edge / enrollment / live-camera / multi-edge / obs / pc-actions / pc-client / recording-e2e / smn / mqtt-downlink） |
| 部署文档 | 根 `DEPLOY.md`、`DEPLOY-CHECKLIST.md`；`docs/EDGE-DEPLOY-CONFIG.md` 等 |

## 8. 视频数据流（四端速记）

- **实时预览**：客户端 →`POST /devices/{id}/live-sessions{camera_id}`→ 云端签 `preview_url`(MJPEG) → 客户端**直连 Edge** 拉流（云端不转发）；记录详见 `docs/MULTI-EDGE-UPSTREAM-DESIGN.md` 第 8 节。
- **事件录像**：Edge `EventRecorder` 生成 MP4 → 直传 **OBS** → 云端仅存元数据；客户端经 `events/{id}/playback` 拿 OBS 短时 URL 回放。
- 三套协议现状：MJPEG（在用）、事件 MP4/OBS（在用）、WebRTC（仅契约，未落地）。

## 9. 版本控制约定（简述）

- **不入库**（`.gitignore`）：`backend/.env*`、`*.db`、`pc_manager/dist/`、`edge/dist/`、`mobile/**/build/`、APK、`*.build/`、`__pycache__` 等构建产物与本地产物。
- **脱敏保留本地、不入公开仓库**：`docs/HANDOVER.md`、`docs/DEVELOPER-HANDOVER.md` 等内部交接文档。
- **凭据**：仓库根目录的 `.env`、`credentials-*.csv` 等为敏感文件，**切勿提交**；服务器地址在文档中用 `<server-host>` 占位。