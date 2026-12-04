# Fall-JEPA 部署与验收清单

> 面向：华为云单机演示部署（Flexus + RDS + DCS + OBS + SMN + SWR + Edge）
> 用途：作为部署手册与答辩验收材料。验收命令均可直接复制执行，期望输出见每节末尾。

---

## 0. 架构总览

```
PC 浏览器 ──HTTPS:8443──┐
                        ├─► Nginx ──► FastAPI(uvicorn, 1 worker)
移动端 App ─HTTPS:8443──┘      │            ├─► RDS PostgreSQL（业务库）
                              │            ├─► DCS Redis（事件广播 + 分布式锁）
                              │            ├─► OBS（录像对象存储）
                              │            └─► SMN（告警升级短信/邮件）
                              └─ /edge/* ──► Edge 容器(9100, MJPEG 供流)
```

| 组件 | 华为云服务 | 用途 |
|---|---|---|
| 计算 | Flexus L 实例 | 运行 Docker（backend + nginx + edge） |
| 磁盘 | EVS | 40GiB 系统盘 |
| 网络 | VPC / 子网 / 安全组 / 公网 IP | 内网互通 + 公网 8443 入口 |
| 镜像 | SWR | 容器镜像仓库 + 拉取加速 |
| 数据库 | RDS for PostgreSQL | 业务数据持久化 |
| 缓存 | DCS for Redis | 跨实例事件广播、通知派发锁 |
| 对象存储 | OBS | 跌倒录像存储与回放 |
| 消息 | SMN | 告警升级的短信/邮件兜底 |
| 运维 | CloudShell | 网页终端，SSH 兜底 |

---

## 1. 控制台资源准备

### 1.1 Flexus 应用服务器
- 规格：2C2G / 40GiB / 2Mbit/s，Ubuntu 24.04，华北-北京四
- 安全组入方向：`TCP:22`、`TCP:8443`
- 记录：公网 IP、内网 IP、VPC、子网、安全组名

### 1.2 RDS for PostgreSQL
- 引擎 PostgreSQL 15/16，通用/独享型 2U4G，SSD 40GB，按需计费
- VPC / 子网 / **安全组与 Flexus 相同**
- 管理员账号（本项目用 `root`）、强密码（字母+数字，勿用特殊字符以免 URL 编码）
- 创建后：
  1. 安全组入方向加 `TCP:5432`，源 = Flexus 内网 IP `/32`
  2. DAS 建库：`CREATE DATABASE falljepa ENCODING 'UTF8';`
- 记录：内网域名、端口 5432、库名、账号

### 1.3 DCS for Redis
- Redis **5.0 开源版**，主备，1GB，按需计费
- VPC / 子网 / 安全组与 Flexus 相同（DCS 5.0 用**白名单**而非安全组）
- 必须设密码；**白名单加入 Flexus 内网 IP `/32`**
- 记录：内网域名、端口 6379、密码

### 1.4 OBS 对象存储
- 区域与 ECS 相同；**标准存储 + 单 AZ**（演示）；**私有**；服务端加密 SSE-OBS
- 记录：桶名、Endpoint（区域级，如 `https://obs.cn-north-4.myhuaweicloud.com`）、AK/SK
- 访问密钥：我的凭证 → 访问密钥（与 RDS/DCS 共用同一 IAM 密钥即可）

### 1.5 SMN 消息通知
- 创建主题（如 `fall-jepa`）；添加订阅（演示建议先**邮件**）；**必须完成订阅确认**
- 记录：Topic URN

### 1.6 SWR 容器镜像服务（可选）
- 创建组织（如 `falljepa`）与私有仓库（如 `falljepa-cloud`）
- 服务器配置镜像加速器可加速 Docker Hub 拉取

---

## 2. 服务器初始化

```bash
# 加 swap（2C2G 构建必需）
if ! swapon --show | grep -q swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 安装 Docker + Compose
apt-get update && apt-get install -y docker.io docker-compose-v2
systemctl enable --now docker

# 镜像加速（可选，拉 Docker Hub 更稳）
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{ "registry-mirrors": ["https://<你的镜像加速器地址>"] }
EOF
systemctl daemon-reload && systemctl restart docker
```

**验收**：`docker version` 同时输出 Client 与 Server；`docker compose version` 正常。

---

## 3. 代码与镜像

```bash
# 代码放到 /opt/falljepa（git clone 或 tar 上传）
cd /opt/falljepa

# 方式 A：本地构建后推 SWR，服务器内网拉取
SWR_ORG=<组织> TAG=1.0.8 sh deploy/push-swr.sh

# 方式 B：服务器本地构建（2C2G 已加 swap，可构建）
docker compose -f docker-compose.yml -f docker-compose.ip.yml build falljepa
```

---

## 4. 后端配置 `backend/.env.docker`

用 `deploy/gen-secrets.py` 生成随机密钥后，确认以下关键项：

```bash
# 数据库（RDS，用内网域名）
DATABASE_URL=postgresql+psycopg://<用户>:<密码>@<RDS内网域名>:5432/falljepa

# 缓存（DCS，注意 5.0 客户端需 RESP2，见代码 protocol=2）
REDIS_URL=redis://:<密码>@<DCS内网域名>:6379/0

# 对象存储
STORAGE_BACKEND=s3
S3_ENDPOINT_URL=https://obs.cn-north-4.myhuaweicloud.com
S3_BUCKET=<桶名>
S3_ACCESS_KEY=<AK>
S3_SECRET_KEY=<SK>
S3_REGION=cn-north-4

# 消息通知
SMN_ENABLED=true
SMN_TOPIC_URN=urn:smn:cn-north-4:<project-id>:<topic>
SMN_REGION=cn-north-4
# SMN_ACCESS_KEY / SMN_SECRET_KEY 留空时复用 S3 的 AK/SK

# 实时预览
LIVE_STREAM_BASE_URL=https://<域名或IP>:8443/edge
LIVE_SECRET=<与 Edge 一致>
INGEST_AUTH_TOKEN=<设备令牌>

# 首次上线
BOOTSTRAP_DEMO_USERS=true
MIGRATE_ON_START=true
```

> 约束：RDS 密码/URL 特殊字符须 URL 编码；`backend/.env.docker` 已被 gitignore，权限保持 600。

---

## 5. 启动

```bash
cd /opt/falljepa
export COMPOSE_FILE=docker-compose.yml:docker-compose.ip.yml
docker compose up -d --no-build
```

| 服务 | 说明 |
|---|---|
| `falljepa` | 后端，启动时自动 `alembic upgrade head` + seed |
| `nginx` | 443 映射到宿主 8443，`/edge/` 反代到 Edge |
| `edge`（可选） | 模拟 Edge：供 MJPEG + ack 预览会话 |

**验收**：

```bash
docker compose ps            # falljepa Up (healthy)
curl -k -s https://127.0.0.1:8443/health
# 期望: {"success":true,"data":{"status":"ok"},...}
```

---

## 6. 逐项验收（脚本化）

所有脚本都在 `deploy/`，在容器内执行。通用形式：

```bash
# 云服务连通（RDS + Redis）
docker compose run --rm --no-deps \
  -v /opt/falljepa/deploy/verify-cloud-services.py:/app/verify-cloud-services.py:ro \
  falljepa python /app/verify-cloud-services.py
```

### 6.1 RDS + Redis 验收

期望输出（节选）：

```
[2/5] 数据库连通
  [OK]   PostgreSQL 16.x
  [OK]   当前数据库：falljepa，public 表数量：33
[3/5] 迁移版本
  [OK]   alembic_version=d2e3f4a5b6c7（与 head 一致）
[4/5] Redis 连通
  [OK]   PING -> True，redis_version=5.0.x，mode=standalone
[5/5] Redis 广播与锁
  [OK]   Pub/Sub 广播已收到
  [OK]   SET NX PX 互斥生效
=== 结论 ===
[OK] 全部通过
```

### 6.2 OBS 验收

```bash
docker cp /opt/falljepa/verify-obs.py falljepa-cloud:/app/verify-obs.py
docker exec falljepa-cloud python /app/verify-obs.py
```

期望：`list_objects_v2 HTTP 200` → `put_object` → `get_object 往返一致` → `delete_object` → **`OBS_OK`**

### 6.3 SMN 验收

```bash
docker cp /opt/falljepa/verify-smn.py falljepa-cloud:/app/verify-smn.py
docker exec falljepa-cloud python /app/verify-smn.py
```

期望：`[OK] publish_message 返回: {"message_id": ...}` → **`SMN_OK`**（订阅端应收到邮件）

### 6.4 录像端到端验收（上传→完成→播放）

```bash
docker cp /opt/falljepa/verify-recording-e2e.py falljepa-cloud:/app/verify-recording-e2e.py
docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-recording-e2e.py
```

期望：`upload-url` → `PUT 200` → `complete status=UPLOADED` → `回读一致` → **`RECORDING_E2E_OK`**

### 6.5 Edge 实时预览验收

```bash
# 1) 预置 4 台设备（Room101-104）
docker cp /opt/falljepa/seed-edge-devices.py falljepa-cloud:/app/seed-edge-devices.py
docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/seed-edge-devices.py

# 2) 端到端：申请会话 → ACTIVE → 经 Nginx 拉 MJPEG 首帧
docker cp /opt/falljepa/verify-edge.py falljepa-cloud:/app/verify-edge.py
docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-edge.py
```

期望：`会话最终状态: ACTIVE` → `content-type: multipart/x-mixed-replace` → `含JPEG: True` → **`EDGE_E2E_OK`**

### 6.6 浏览器人工验收

| 步骤 | 期望 |
|---|---|
| 打开 `https://<host>:8443/` | 自签证书提示 → 继续；华为云风格浅色界面 |
| `admin` 登录 | 能进入控制台 |
| 设备页 | 看到 `Edge Room101~104`（3 在线 / 1 离线） |
| 任一在线设备 → 实时预览 | 出现模拟画面（房间网格 + 移动人形 + 时间戳） |
| 移动端 App 页 | 平台下拉含 Android / iOS / HarmonyOS |
| 家属管理（orgadmin 登录） | 能看到并可代开户；`admin` 看不到该菜单 |

---

## 7. 关键兼容约束（踩过的坑）

| 坑 | 现象 | 解决 |
|---|---|---|
| OBS 寻址风格 | `VirtualHostDomainRequired` | boto3 `s3={"addressing_style": "virtual"}` |
| OBS 上传校验 | `XAmzContentSHA256Mismatch` | `request_checksum_calculation="when_required"` |
| Redis 5.0 协议 | `unknown command HELLO` | redis-py 客户端 `protocol=2`（RESP2） |
| Edge 上报 401 | 设备一直不上线 | simulator 上报需带 `X-Device-Token`（已修） |
| RDS 连不上 | 连接超时 | 安全组入方向放行 `TCP:5432` 源内网 IP |
| Edge 容器 unhealthy | 状态误报 | Edge 跑 9100 不跑 8000，`docker run` 加 `--no-healthcheck` |
| 静态资源旧缓存 | 发版后界面不变 | Nginx `location /` 加 `expires -1`（no-cache，ETag 协商） |
| 服务器 sshd 非 TTY | `ssh host "cmd"` 无输出 | 加 `-tt` 强制分配 TTY |
| WSL 构建 IO 错误 | `Input/output error` | `wsl --shutdown` 重启 WSL |

---

## 8. 已知限制

| 项 | 说明 |
|---|---|
| 推送 | `PUSH_PROVIDER=mock`；真实推送需受信任 HTTPS 证书 + 华为 AGC / FCM / APNs |
| 证书 | 当前 IP + 自签；正式环境需域名 + ICP 备案 + Let's Encrypt(DNS-01) |
| Edge | 模拟器供的是示意画面；换真实摄像头需接入真实 Edge/设备 |
| 单 Edge | `LIVE_STREAM_BASE_URL` 为单值，多机构多 Edge 需按设备路由 |
| 多实例 | uvicorn 必须 `--workers 1`；接 Redis + RDS 后具备扩展基础，但需改造 |

---

## 9. 计费与清理

- RDS 2C4G + DCS 1GB 均**按需计费**，演示结束在控制台**停止或释放**。
- 停止 RDS/DCS 实例后计算资源不计费，但存储/备份仍计费。
- 演示静默：`docker stop falljepa-edge`（停止模拟数据上报）。
- **日常省钱（反复开关）**：
  - `sh deploy/cloud-down.sh`：停应用容器（falljepa/edge/nginx），并提示去控制台停止 RDS/DCS；
  - `sh deploy/cloud-up.sh`：启动应用并做 `/health` 自检（前提：RDS/DCS 已在控制台启动为「运行中」）；
  - 顺序要点：**先开云实例、再启应用；先停应用、再停云实例**，避免后端连不上库反复重启。

---

## 10. 当前部署实况

> 真实地址与密钥统一保存在服务器 `backend/.env.docker`（600 权限）与云控制台，本清单**不写死**，以免随仓库开源泄露。

| 项 | 从哪里查 |
|---|---|
| 服务器公网 / 内网 IP | 控制台 → Flexus 实例详情 → 网络信息 |
| 访问入口 | `https://<server-host>:8443/`（自签证书） |
| RDS 连接串 | `backend/.env.docker` 的 `DATABASE_URL` |
| DCS 连接串 | `backend/.env.docker` 的 `REDIS_URL` |
| OBS 桶名与 endpoint | `backend/.env.docker` 的 `S3_*` |
| SMN 主题 URN | `backend/.env.docker` 的 `SMN_TOPIC_URN` |
| 当前镜像与容器状态 | 服务器执行 `docker ps` |
| 旧配置回滚备份 | `backend/.env.docker.bak` |

---

## 11. 一键验收顺序（建议答辩演示前跑一遍）

```
1. docker compose ps                              → 全 Up
2. curl -k https://127.0.0.1:8443/health          → 200
3. verify-cloud-services.py                       → 全部通过
4. verify-obs.py                                  → OBS_OK
5. verify-smn.py                                  → SMN_OK（邮箱收到）
6. verify-recording-e2e.py                        → RECORDING_E2E_OK
7. verify-edge.py                                 → EDGE_E2E_OK
8. 浏览器人工验收（第 6.6 节）
```

全部通过即代表：**云上部署 + RDS/Redis/OBS/SMN 华为云服务 + 可视化 Demo + 实时预览/录像闭环** 均已就绪。
---

## 12. 演示前 / 演示后：在线设备与数据复位

演示需要「在线设备」非 0 时启动模拟 Edge（`cloud-up.sh` 已包含这一步）：

```bash
sh deploy/cloud-up.sh
docker ps --format '{{.Names}} {{.Status}}'   # 确认 falljepa-edge Up
```

⚠️ 模拟 Edge 每几秒产生一次 `[EVENT]`：实测挂 5 分钟即新增约 **39 条告警 / 256 条事件 / 2500 条遥测与风险采样**。因此**演示要限时，看完立即停**：

```bash
docker stop falljepa-edge
```

复位到干净基线（保留 seed 结构、历史告警、审计记录与设备接入）：

```bash
# 只读预览：先看待删行数，不修改
docker cp /opt/falljepa/demo-plan-today.py falljepa-cloud:/app/demo-plan-today.py
docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-plan-today.py

# 执行清理（默认 dry-run，加 --apply 才删）
docker cp /opt/falljepa/demo-clean-today.py falljepa-cloud:/app/demo-clean-today.py
docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-clean-today.py --apply
```

两个脚本以「**今天 00:00（+08:00）**」为界，只删当天产生的告警/事件/录像/通知/审计/采样，不会动 seed 结构、历史演示体量、迁移的 audit_logs 与设备接入关系。`--apply` 建议由人工在服务器执行（`demo-clean-today.py` 不带参数即 dry-run，可先看数）。

> 若 `demo-plan-today.py` 报 `connection to server at "172.31.x.x", port 5432 failed: server closed the connection unexpectedly` 或 `No route to host`，说明 **RDS 实例未运行/网络不可达**，先到控制台确认实例状态为「运行中」，再重试。
---

## 12. 发布记录（Release History）

| 版本 | 日期 | 镜像 | 迁移 head | 主要变更 | 验证 |
|---|---|---|---|---|---|
| 1.1.1 | 2026-12-04 | `falljepa-cloud:1.1.1` | `c4d5e6f7a8b9` | 多通道独立会话/录像：`live_sessions.camera_id`，会话按 `(device_id, camera_id)` 隔离、`recording_url` 多通道为 `{session_id}__{camera_id}.mjpg`、token 载荷加 `cid`；PC 设备页「监控通道」下拉 + 「近期预览」列表；发布脚本 `deploy/release-1.1.1.sh` + `server-release-1.1.1.sh` | alembic `c4d5e6f7a8b9`、`/health=200`、容器 `Up (healthy)`、`RELEASE_OK tag=1.1.1` |
| 1.1.0 | 2026-12-03 | `falljepa-cloud:1.1.0` | `a1b2c3d4e5f6` | 163 SMTP 邮件告警（`User.email` 迁移）持久化；Dockerfile 换华为云 apt/pip 源 | 真发「CRITICAL 跌倒告警」邮件闭环 |

> 发布方式：服务器本地 `docker compose build`（`/opt/falljepa` 非 git 仓库）→ `up -d --no-build` 重建（容器启动时自动 `alembic upgrade head`）→ `/health` 校验。旧镜像保留可回滚（`.env` 的 `FALLJEPA_IMAGE` 改回旧 tag 再 recreate）。