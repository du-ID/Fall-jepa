# Fall-JEPA 云端上云执行清单

> 适用：单台 Linux 云服务器（推荐 Ubuntu 22.04/24.04）+ Docker Compose。
> 目标：完成域名/证书、部署、建号、验收与基本运维配置。
> 本文命令默认项目目录为 `/opt/falljepa`，按实际路径替换。

---

## 0. 前置条件（缺一不可）

| 项 | 要求 |
|---|---|
| 服务器 | 2C4G 起步，磁盘按录像量规划；开放 22/80/443 |
| 域名 | 已完成实名；A 记录指向服务器公网 IP |
| 备案 | 服务器在中国大陆时，80/443 对外服务必须先完成 ICP 备案 |
| Edge | 能从公网访问（`EDGE_UPSTREAM` 指向它），且 `LIVE_SECRET` 与云端一致 |
| 邮箱 | 用于 Let's Encrypt 到期通知 |
| 代码 | 本仓库（含 `Dockerfile`、`docker-compose*.yml`、`deploy/`） |

> 没有域名或未完成 ICP 备案：跳过 §3，直接看 **§13 纯 IP 过渡部署**。
> 服务器内存/带宽吃紧：镜像不要在本机构建，看 **§14 SWR 内网分发**。

---

## 1. 服务器初始化

```bash
# 1) 安装 Docker 与 Compose 插件（Ubuntu）
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
newgrp docker

# 2) 验证
docker version
docker compose version

# 3) 放置代码
sudo mkdir -p /opt/falljepa && sudo chown "$USER":"$USER" /opt/falljepa
# 方式 A：git clone（若已有远端仓库）
# 方式 B：本地打包上传，排除运行时数据
#   rsync -av --exclude backend/falljepa.db* --exclude backend/storage \
#     --exclude simulator/live_recordings --exclude .git ./ user@server:/opt/falljepa/
cd /opt/falljepa
```

> 服务器无法直连 Docker Hub 时，先配置 `/etc/docker/daemon.json` 的 `registry-mirrors`，再 `sudo systemctl restart docker`。

---

## 2. 生成配置（密钥不落仓库）

```bash
cd /opt/falljepa

# 2.1 compose 变量
cp .env.production.example .env
# 编辑 .env：
#   DOMAIN=你的域名
#   LETSENCRYPT_EMAIL=运维邮箱
#   EDGE_UPSTREAM=Edge 公网IP:9100

# 2.2 后端业务配置（随机密钥）
python3 deploy/gen-secrets.py
# 生成 backend/.env.docker，内含随机 JWT/INGEST/STORAGE/LIVE/PUSH 密钥与 admin 口令

# 2.3 必改项
#   LIVE_STREAM_BASE_URL=https://你的域名/edge
#   BOOTSTRAP_DEMO_USERS=true        # 首次启动建号用，收尾后改 false
#   DEBUG=false
#   PUSH_PROVIDER=huawei             # 真实推送：再填 HUAWEI_PUSH_APP_ID / HUAWEI_PUSH_APP_SECRET
#   多实例：REDIS_URL=redis://<redis-host>:6379/0（事件广播 + 派发锁）
#   检查 INGEST_AUTH_TOKEN 非空（公网必须鉴权）
```

关键提醒：

- `LIVE_SECRET` 必须同步到 Edge，否则实时预览返回 403。
- `backend/.env.docker` 含真实密钥，权限设为 `chmod 600`，不要提交、不要走明文聊天工具传输。
- 记录 `BOOTSTRAP_ADMIN_PASSWORD`，首次登录后立即更换。

```bash
chmod 600 backend/.env.docker
```

---

## 3. 首次签发证书

```bash
cd /opt/falljepa

# 先用 Let's Encrypt staging 验证链路（不会消耗正式配额）
STAGING=1 bash deploy/init-letsencrypt.sh

# 浏览器/curl 验证证书生效（staging 证书会告警，能握手即可）
curl -kI https://$DOMAIN/

# 删除 staging 证书后正式签发
docker compose run --rm --entrypoint certbot certbot delete --cert-name "$DOMAIN" --non-interactive
bash deploy/init-letsencrypt.sh
```

验收：

```bash
docker compose ps                      # nginx / falljepa / certbot 均 Up
docker compose exec nginx nginx -t     # 语法通过
docker compose exec certbot certbot certificates
curl -fsS https://$DOMAIN/health
```

常见失败：

- nginx 起不来：证书文件不存在，先跑初始化脚本。
- 80/443 不通：安全组未放行，或 80 被其他服务占用。
- `init-letsencrypt.sh` 报 403：DNS 未解析到本机，或备案未生效。

---

## 4. 首次建号与安全收尾

1. 用 `backend/.env.docker` 里的 `BOOTSTRAP_ADMIN_PASSWORD` 登录 `https://$DOMAIN/`，账号 `admin`。
2. 在「用户管理」创建真实账号（系统管理员 / 机构管理员 / 护理人员 / 观察者）。
3. 在「组织与房间」创建真实机构、房间、住户；建立家属照护关系。
4. 禁用演示账号（`orgadmin` / `staff` / `viewer` / `family`），或至少改掉演示默认口令（见 `backend/app/seed.py`）。
5. 修改 `backend/.env.docker`：`BOOTSTRAP_DEMO_USERS=false`，然后重建后端：

```bash
docker compose up -d --force-recreate falljepa
```

> seed 只在用户表为空时执行；改成 `false` 不会删除已有账号，演示账号必须手动禁用。

---

## 5. 验收清单

### 5.1 基础

- [ ] `GET /health`、`GET /ready` 返回成功
- [ ] `http://域名` 301 到 `https://域名`
- [ ] 控制台页面 200，静态资源无 404
- [ ] 真实账号按角色登录成功；越权接口返回 403 / 跨组织 404
- [ ] 管理员重置密码后旧密码与 Refresh Token 立即失效
- [ ] 撤销照护关系后家属立即失去该住户的数据范围
- [ ] 跨组织迁移后账号仅在新组织可见，旧 Refresh Token 失效

### 5.2 设备与告警

- [ ] Edge（或模拟器指向服务器）心跳上线，设备列表可见
- [ ] 提交 `EVENT_CREATED` 后事件落库，CRITICAL 事件生成告警
- [ ] 告警处置链：assign → acknowledge → in_progress → resolve
- [ ] 超时未确认触发升级（机构管理员收到升级通知）
- [ ] 多级升级：规则配置 `escalation_levels`，超时后逐级升级，通知目标角色随级别变化
- [ ] 暂时无法处理：`POST /alarms/{id}/defer` 后延后期内不升级，`resume` 后恢复升级
- [ ] 持续 N 秒：规则设置 `sustained_seconds`，持续高风险只生成一条 `SUSTAINED_RISK` 告警（无 `event_id`）

### 5.3 通知与推送

- [ ] 移动端注册 Token 后，告警通知状态 `PENDING → ACCEPTED → DELIVERED`
- [ ] 华为 AGC 已配置送达回执地址：`https://域名/api/v1/push/huawei/receipts?token=<PUSH_SECRET>`
- [ ] 华为回执 `status=0` 后通知变为 `DELIVERED`；重复或失败回执幂等、不倒退
- [ ] 回执重复上报幂等，状态不倒退
- [ ] 真实推送服务商已切换为 `huawei` / `fcm` / `apns`，并完成一条测试推送
- [ ] 免打扰/静音命中时降级为站内通知（`SKIPPED`）
- [ ] `GET /push/stats` 管理员可用、护理人员 403

### 5.4 实时视频

- [ ] 申请预览后拿到 `https://域名/edge/live.mjpg?...`
- [ ] 控制台能播放 MJPEG（同域无混合内容告警）
- [ ] `LIVE_SECRET` 不一致时返回 403（用于确认配置已生效）
- [ ] 多人观看复用同一路流，最后一人离开后录像回传

### 5.5 OTA 与 App

- [ ] 登记模型 → 发布 → Edge 轮询 → `UPDATE_RESULT` → 部署状态聚合
- [ ] 超时未回执的部署懒结算为 `TIMEOUT`
- [ ] App 版本登记/发布 → `/app-updates/check` 返回 `NEW_VERSION` / `FORCE_UPDATE`
- [ ] 灰度分桶对同一 `install_key` 结果稳定
- [ ] 组织定向：仅目标组织客户端收到更新，其他组织返回 `ORGANIZATION_EXCLUDED`
- [ ] 定时扩量：`rollout_plan` 按天递增，`/app-updates/check` 返回 effective `rollout_percent`
- [ ] 版本对比：`GET /app-releases/{id}/compare?with_id=...` 返回字段差异

### 5.6 契约与回归

```bash
# 在服务器上（需 Python 3）或本地执行
bash scripts/ci.sh
```

- [ ] `compileall` 通过
- [ ] `generate.py` 后无产物差异
- [ ] pytest 全绿
- [ ] `alembic upgrade head` 通过
- [ ] 初始库 → `python -m app.migrate` → 新列校验通过（重复执行幂等）

---

## 6. 日常运维

### 6.1 备份

SQLite 数据库（命名卷 `falljepa-data`）：

```bash
mkdir -p /opt/falljepa/backups
docker run --rm \
  -v falljepa-data:/data:ro \
  -v /opt/falljepa/backups:/backup \
  falljepa-cloud:1.0.0 \
  python -c "import sqlite3,datetime; s=sqlite3.connect('/data/falljepa.db'); d=sqlite3.connect('/backup/falljepa-'+datetime.date.today().isoformat()+'.db'); s.backup(d); d.close(); s.close()"
```

- 录像在 `/data/storage`，需单独备份；当前**没有自动清理**，要配 cron 或磁盘配额。
- 切换 PostgreSQL 后改用 `pg_dump`。

### 6.2 证书续期

- certbot 容器每 12h 自动 `renew`，nginx 每 6h reload。
- 每月检查：`docker compose exec certbot certbot certificates`。
- 手动续期：`docker compose run --rm --entrypoint certbot certbot renew`。

### 6.3 日志与健康

- `docker compose logs -f falljepa nginx`
- 日志为 json-file，单文件 10MB × 3（compose 已配置）
- 外部监控探测 `GET /health`；关键错误关注 `AUTH_*`、`ALARM_*`、`PUSH_*`

### 6.4 数据迁移与启动

- 默认启动时自动执行 `alembic upgrade head`（`MIGRATE_ON_START=true`，适合单实例）。
- 空库直接建表；历史库（有业务表但无 `alembic_version`）自动 `stamp` 初始基线后升级。
- 多实例部署：所有实例设 `MIGRATE_ON_START=false`，部署前执行一次：

```bash
docker compose run --rm falljepa python -m app.migrate
```

- 手动执行与排障：

```bash
docker compose run --rm falljepa python -m app.migrate
docker compose exec falljepa python -m alembic current
```

---

## 7. 回滚与排障

| 现象 | 排查 |
|---|---|
| 启动即退出 | `docker compose logs falljepa`；确认 `backend/.env.docker` 无 CRLF、无缺失 |
| 502 | 后端未起来或 `falljepa` 服务名解析失败；`docker compose ps` |
| `/edge/` 502 | `EDGE_UPSTREAM` 不可达，或 Edge 未启动 |
| 预览 403 | `LIVE_SECRET` 与 Edge 不一致 |
| 通知一直 PENDING | 无 Token、被静音、或 `PUSH_MOCK_URL` 指向错误 |
| 证书未生效 | `certbot certificates` + `nginx -t` + 强制 reload |
| 数据“消失” | 检查是否误删卷；SQLite 备份需用 `.backup`，不能只拷主文件 |

回滚版本：

```bash
# 保留数据卷的回滚
docker compose down
git checkout <上一版本>
docker compose up -d --build
```

---

## 8. 安全收尾（上线前逐项确认）

- [ ] `DEBUG=false`
- [ ] `JWT_SECRET` / `STORAGE_SECRET` / `LIVE_SECRET` / `PUSH_SECRET` / `INGEST_AUTH_TOKEN` 均为随机值
- [ ] `BOOTSTRAP_ADMIN_PASSWORD` 已更换，演示账号已禁用
- [ ] 8000 端口未对外暴露（compose 用 `expose`，公网只走 nginx）
- [ ] 防火墙/安全组仅放行 22/80/443
- [ ] `/api/v1/mock-push/` 公网被 nginx 拒绝（配置已内置）
- [ ] 数据库与备份目录权限最小化
- [ ] `.env`、`backend/.env.docker` 权限 600，且不在 Git 仓库中
---

## 9. 多实例部署（可选）

单机单实例不需要本节；需要水平扩展时逐项确认：

- [ ] 配置 `REDIS_URL`：事件总线通过 Redis Pub/Sub 跨实例广播，通知派发用 Redis 锁保证同一轮只有一个实例投递
- [ ] 未配置 Redis 时：WebSocket 只能收到本实例产生的事件，通知派发会重复（服务商侧可能收到重复推送）
- [ ] 数据库换成 PostgreSQL（SQLite 多实例写并发不可靠）：`DATABASE_URL=postgresql+psycopg://...`（驱动已内置），并执行 `docker compose run --rm falljepa alembic upgrade head`
- [ ] 移除或参数化 `container_name`（compose 不允许同名容器扩展）
- [ ] 启动多个副本：

```bash
docker compose up -d --scale falljepa=2
docker compose ps
```

- [ ] nginx 已使用变量 `proxy_pass` + Docker 内置 DNS（`127.0.0.11`），后端容器重建换 IP 后会自动恢复，不需要手动 reload
- [ ] 验证：实例 A 摄入事件，连接实例 B 的 WebSocket 能收到 `ALARM_CREATED`；`/push/stats` 不出现同一条通知重复投递
- [ ] Redis 故障时事件总线自动回退进程内广播并每 5 秒重连；派发锁降级为放行（宁可重复，不可静默失效），需监控 Redis 可用性
---

## 10. MQTT / IoTDA 接入（可选）

- [ ] Broker：华为云 IoTDA（mqtts 8883）或自建 Mosquitto
- [ ] 配置 `MQTT_ENABLED=true`、`MQTT_HOST/PORT/USERNAME/PASSWORD`、`MQTT_TLS`
- [ ] 订阅 Topic：`falljepa/v1/device/+/#`；支持 heartbeat / status / telemetry / risk / event / command/result / ota/result
- [ ] Topic 中的 device_id 必须与消息信封一致，不一致直接丢弃
- [ ] 验证：MQTT 发布 heartbeat 后设备上线；发布 EVENT_CREATED 生成事件与告警
- [ ] 当前下行命令 / OTA 仍走 REST 轮询；MQTT 下行发布尚未接入，后续可复用同一客户端
---

## 11. 对象存储（OBS / S3，可选）

- [ ] `STORAGE_BACKEND=s3`，配置 `S3_ENDPOINT_URL` / `S3_BUCKET` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_REGION`
- [ ] 华为 OBS 使用 S3 兼容 endpoint；bucket 需允许预签名 PUT / GET
- [ ] 上传返回预签名 PUT URL；完成后 `head_object` 校验存在与大小，并流式计算 sha256
- [ ] 播放返回预签名 GET URL；删除走 `delete_object`
- [ ] 本地模式（`STORAGE_BACKEND=local`）保持原有签名 URL 行为；S3 模式下本地上传 / 播放端点返回 404
- [ ] 验证：申请上传 URL → PUT 对象 → complete 回调成功 → 申请播放 URL 可下载
---

## 12. 监控与保留期

- [ ] 设置 `METRICS_TOKEN`；`curl -H "X-Metrics-Token: <token>" https://域名/metrics` 返回文本指标
- [ ] 指标包含 devices_online / devices_total、alarms_open / alarms_total、events_total、notifications_pending / failed
- [ ] 未配置 `METRICS_TOKEN` 时 `/metrics` 返回 404，避免公网匿名抓取
- [ ] `RECORDING_RETENTION_DAYS`（默认 30）：过期录像对象删除并把记录标记 `DELETED`，对象删除失败会保留状态下轮重试
- [ ] `APP_INSTALL_RETENTION_DAYS`（默认 365）：清理按天安装聚合，避免明细无限增长
- [ ] 清理任务随 `history_cleanup_loop` 运行（默认每小时），失败只记录日志，不影响主流程
- [ ] 外部监控建议：Prometheus 抓取 `/metrics`，至少配置在线设备骤降、通知失败数 > 0、告警未处置堆积三类告警
---

## 13. 纯 IP 过渡部署（无域名 / 无 ICP 备案）

适用：服务器在中国大陆且 80/443 尚未备案，但需要先完成部署与内部验收。
与 §3 的 Let's Encrypt 流程互斥：本方案不碰 80 端口，也不需要域名。

### 13.1 与域名方案的差异

| 项 | 域名方案（§2 / §3） | 纯 IP 方案（本节） |
|---|---|---|
| 对外端口 | 80 + 443 | 仅 8443 |
| 证书 | Let's Encrypt 正式证书 | 自签证书（浏览器需信任一次） |
| certbot | 常驻自动续期 | 不启动（`profiles: letsencrypt`） |
| `.env` 的 `DOMAIN` | 域名 | 公网 IP |

### 13.2 准备 `/opt/falljepa/.env`

```bash
cd /opt/falljepa
cp .env.production.example .env
# 编辑 .env：
#   DOMAIN=<server-host>
#   EDGE_UPSTREAM=<Edge 公网IP:9100>
#   FALLJEPA_IMAGE=swr.cn-north-4.myhuaweicloud.com/falljepa/falljepa-cloud:1.0.0   # 走 §14 时填
```

`backend/.env.docker` 只改一行：

```bash
LIVE_STREAM_BASE_URL=https://<server-host>:8443/edge
```

### 13.3 生成自签证书

```bash
PROJECT=falljepa DOMAIN=<server-host> sh deploy/init-selfsigned-cert.sh
```

脚本会生成带 `subjectAltName` 的证书（IP 场景为 `IP:<server-host>`），写入 compose 卷
`falljepa_letsencrypt`。**不要手写 `-subj /CN=<IP>`**：只有 CN、没有 SAN 的证书会被
Chrome/Edge 直接拒绝，连"继续访问"都没有。

重建已存在的证书：`FORCE=1` 再执行一次。

### 13.4 启动

```bash
cd /opt/falljepa
# 让后续所有 docker compose 命令都使用 IP 模式的两个文件
export COMPOSE_FILE=docker-compose.yml:docker-compose.ip.yml

# 已按 §14 推送到 SWR 并设置好 FALLJEPA_IMAGE（推荐，不在服务器构建）：
docker compose pull falljepa
docker compose up -d --no-build

# 若要在服务器本地构建（内存充足时才这么做）：
# docker compose up -d --build
```

注意：`COMPOSE_FILE` 显式指定后，`docker-compose.override.yml` **不再自动叠加**，
因此 `docker-compose.ip.yml` 里完整声明了 nginx 与 certbot，而不是只写差异。
重开 Shell 后需要重新 export。

### 13.5 验收

```bash
docker compose ps
docker compose exec nginx nginx -t
curl -kI https://<server-host>:8443/health
```

浏览器打开 `https://<server-host>:8443/`，走「高级 → 继续前往」。

### 13.6 消除证书告警（可选，演示加分）

```bash
docker run --rm --entrypoint cat -v falljepa_letsencrypt:/etc/letsencrypt \
  certbot/certbot /etc/letsencrypt/live/<server-host>/fullchain.pem > falljepa-selfsigned.crt
```

把 `falljepa-selfsigned.crt` 导入演示电脑/手机的受信任根证书列表。
证书带 `CA:TRUE`，可作为信任锚。移动端 App 联调时，Android 还需在
`network_security_config` 中信任该证书，否则请求会被系统拦断。

### 13.7 备案通过后切回域名方案

数据卷不变，无需迁移：

```bash
docker compose down
unset COMPOSE_FILE          # 切回域名模式，恢复默认文件集（含 override.yml）
# 1) .env 的 DOMAIN 改成域名
# 2) 按 §3 执行 init-letsencrypt.sh
# 3) 用默认 override（80/443）启动
docker compose up -d
```

---

## 14. 镜像构建与 SWR 内网分发

适用：服务器内存小（2C2G，`docker build` 有 OOM 风险）或公网带宽小（2Mbit，scp 镜像要传半小时）。
做法：本地构建 → 推华为云 SWR → 服务器同区域内网拉取，两个瓶颈一次绕开。

### 14.1 前置

1. SWR 控制台创建**组织** `falljepa`（已创建；组织名不可改，大小写敏感）；
2. **不需要手动创建镜像仓库**：新版控制台已无"创建镜像仓库"按钮，客户端 push 时仓库不存在会自动创建。
   若 push 返回 `denied`，在「我的镜像」页点「客户端上传」，按弹窗引导走一次即可。
3. 确认区域与服务器一致：`cn-north-4`（华北-北京四）。

### 14.2 本地构建并推送

```bash
# 可选：脚本内自动登录（凭据来自 SWR「获取长期有效登录指令」）
export SWR_USER='cn-north-4@<AK>'
export SWR_PASSWORD='<登录密钥>'
# 未提供时脚本假定已执行 docker login swr.cn-north-4.myhuaweicloud.com

SWR_ORG=falljepa TAG=1.0.0 sh deploy/push-swr.sh
```

脚本执行 `docker build --platform linux/amd64` 后 push，并打印服务器侧命令。

### 14.3 服务器侧拉取并启动

私有仓库必须先登录，且**必须用「长期有效登录指令」**——临时指令最长 24 小时，
过期后 `pull` 直接 `denied`，演示当天才发现会误事：

```bash
# 一次性登录，凭据保存在 ~/.docker/config.json
docker login -u cn-north-4@<AK前缀> -p <长期登录密钥> swr.cn-north-4.myhuaweicloud.com
```

```bash
cd /opt/falljepa
# .env 增加一行：
#   FALLJEPA_IMAGE=swr.cn-north-4.myhuaweicloud.com/falljepa/falljepa-cloud:1.0.0

export COMPOSE_FILE=docker-compose.yml:docker-compose.ip.yml
docker compose pull falljepa
docker compose up -d --no-build
```

`--no-build` 保证不会因为 `build: .` 在服务器上重新构建。

### 14.4 注意事项

- 只有 `falljepa` 服务走 SWR；`nginx` / `certbot` 仍从 Docker Hub 拉取。
  服务器无法直连 Docker Hub 时，先配 `/etc/docker/daemon.json` 的 `registry-mirrors`，
  或把这两个镜像也同步一份到 SWR。
- 发布新版本：本地换 `TAG` 重新 push → 改 `.env` 的 `FALLJEPA_IMAGE` → `pull` + `up -d --no-build`。
- 同区域 SWR 拉取走内网，不占 2Mbit 公网带宽；跨区域仍走公网。