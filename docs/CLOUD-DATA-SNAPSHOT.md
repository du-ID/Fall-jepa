# 云端数据快照（脱敏存档）

> 采集方式：只读（`deploy/demo-counts.py` + 只读 API + `docker ps`/`curl`），未改动任何数据。
> 采集时间：2026-12-03　|　代码版本：`04163f7`（`main`）
> 本文件为**脱敏版**：服务器地址用 `<server-host>` / `<internal-host>`，不含密钥与口令。
> 数据为**联调/演示态**，含历史迁移与多轮联调产物，非生产真实数据。

---

## 1. 运行环境

| 项 | 值 |
|---|---|
| 云平台 | 华为云 Flexus L（华北-北京四） |
| 规格 | 2C2G / 40GiB / 2Mbit/s |
| 公网 / 内网 | `<server-host>` / `<internal-host>` |
| 编排 | Docker Compose（`falljepa-cloud` + `falljepa-mqtt` + `falljepa-nginx`） |
| 容器 | `falljepa-cloud` Up (healthy)、`falljepa-mqtt` Up (1883)、`falljepa-nginx` Up (8443→443) |
| 健康检查 | `GET /health` → 200 |
| TLS | 自签 `CN=<server-host>`，有效期 2026-11-16 → 2029-02-18（未换正式域名证书，客户端用三处兜底信任） |

---

## 2. 数据规模（各表行数）

| 表 | 行数 | 表 | 行数 |
|---|---|---|---|
| organizations | 1 | devices | 6 |
| users | 6 | models | 2 |
| rooms | 2 | deployments | 3 |
| residents | 1 | deployment_tasks | 3 |
| care_relationships | 1 | enrollments | 2 |
| alarm_rules | 1 | app_releases | 1 |
| alarms | 693 | app_installs / daily | 1 / 1 |
| alarm_actions | 1390 | refresh_tokens / revoked | 59 / 2 |
| events | 4559 | recordings | 21 |
| notifications | 2771 | live_sessions / viewers | 22 / 22 |
| audit_logs | 4007 | device_runtime_samples | 22323 |
| risk_samples | 22312 | risk_state | 4 |
| commands | 0 | push_tokens / deliveries / prefs | 0 / 0 / 0 |
| invite_codes / family_applications | 0 / 0 | | |

> `audit_logs` 含一次性迁移的 3748 条历史审计。

---

## 3. 已发布版本 / 模型 OTA（端到端跑通）

- **App 版本** `1.0.1 (build 2)`：`PUBLISHED`、灰度 `100%`、平台 `ANDROID`、渠道 `STABLE`；下载地址 `https://<server-host>:8443/static/app-debug.apk`（演示用）；
  `GET /app-updates/check?version=1.0.0&build_number=1` → `update_available=true, reason=NEW_VERSION`。
- **模型版本** `1.0.1` / `1.0.2`：经部署任务下发到 Edge 设备，Edge `models/current.json = {"model_version":"1.0.2"}`，对应 deployment `SUCCESS`。

## 4. 家属绑定与安装上报

- 家属账号 `family01`（role `FAMILY`）↔ 住户「张奶奶」绑定 `ACTIVE`（`care_relationships=1`）
- 真机安装上报已生效（`app_installs=1`，`install_key` 为设备 UUID）

## 5. 设备（6 台，4 在线）

| 设备 | 状态 | 模型 |
|---|---|---|
| Edge Room101 / Room102 / Room103 | ONLINE | 1.3.0 |
| Edge 实机 Room104 B | ONLINE | 1.0.2（OTA 后） |
| Edge 实机 Room104 / Edge Room104 | OFFLINE | — |

> 在线设备由云端 `falljepa-edge` 模拟器与源码 Edge 上报；模拟器持续发 EVENT 会增加告警。

---

## 6. 复核与复位（只读/按需）

```bash
# 只读统计
ssh -tt <server-host> "docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-counts.py"
ssh -tt <server-host> "docker ps --format '{{.Names}} {{.Status}}'; curl -k -s -o /dev/null -w '%{http_code}' https://127.0.0.1:8443/health"

# 演示前复位（清当日数据，保留 seed/历史/设备接入）
ssh -tt <server-host> "docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-plan-today.py"          # 只读预览
ssh -tt <server-host> "docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-clean-today.py --apply"  # 执行清理
```