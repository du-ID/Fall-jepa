# 域名申请 → ICP 备案 → 正式证书 → 上线 全流程

> **决策（2026-12-02）：本项目暂不使用域名，维持 `<server-host>:8443` 自签证书 + 三端兜底（功能完整）。本文档作为「以后需要正式证书时」的备选流程保留，不做也不影响交付/验收。**

> 目标：把当前「`<server-host>:8443` 自签证书」升级为「`https://<域名>` 的 Let's Encrypt 正式证书」。
> 适用：华为云 ECS（大陆地域，如华北-北京四）+ Docker Compose 部署本仓库。
> 说明：本文所有 `<server-host>` 指你的 ECS 公网 IP，`<域名>` 指你申请并解析到它的域名。
> 仓库已内置：`deploy/init-letsencrypt.sh`（HTTP-01 全自动）、`docker-compose.override.yml`（80/443 + 常驻 certbot 自动续期）、`deploy/init-selfsigned-cert.sh`（自签，备用）。

---

## 0. 阶段总览与时间预期

| 阶段 | 内容 | 耗时 |
|---|---|---|
| A | 注册域名 + 实名认证 | 注册即时；实名认证 1 个工作日左右 |
| B | 添加 DNS A 记录解析到 ECS | 10 分钟内生效（TTL） |
| C | **ICP 备案**（大陆强制） | **1–20 个工作日**（管局审核，最常见瓶颈） |
| D | 安全组放行 22/80/443 | 即时 |
| E | 服务器切换域名模式 + 签发证书 | 10–20 分钟 |
| F | 客户端与配置同步、去掉自签兜底 | 10 分钟 |
| G | 自动续期与验证 | 一次性 |

> ⚠️ **备案是硬门槛**：大陆 ECS 用域名对外提供 80/443 Web 服务，必须先完成 ICP 备案，否则端口可能被拦截、证书 HTTP-01 校验也会失败。**备案通过前，继续用现有 `:8443` 自签 + 三端兜底（功能完整）**。

---

## A. 申请域名与实名认证（以华为云为例）

1. 登录 **华为云控制台 → 域名与网站（域名注册）**；
2. 搜索并购买域名（`.com/.cn/.top` 等，按年计费）；
3. **实名认证**：域名注册后需在 5 天内完成个人（身份证）或企业（营业执照）实名，否则解析会被暂停；
4. （可选）同步开启 **云解析 DNS**（华为云默认免费提供）。

> 其他注册商（阿里云/腾讯云/DNSPod）流程类似；只要能把 A 记录指到你的 ECS 即可，证书与注册商无关。

---

## B. 添加 DNS 解析

1. 华为云 **控制台 → 云解析 DNS → 你的域名 → 添加记录**；
2. 添加如下记录（二选一或都加）：

| 主机记录 | 类型 | 值 | TTL |
|---|---|---|---|
| `@`（主域名 `<域名>`） | A | `<server-host>` | 300 |
| `www`（可选 `www.<域名>`） | A | `<server-host>` | 300 |

3. 验证解析（在你本机执行）：

```bash
dig +short <域名>
# 期望输出 <server-host>
```

> `init-letsencrypt.sh` 只签发 `-d <域名>` 一个名字；若也要 `www`，把脚本里的 `-d "${DOMAIN}"` 改成 `-d "${DOMAIN}" -d "www.${DOMAIN}"`，并确保两条 A 记录都在。

---

## C. ICP 备案（大陆强制，务必先做）

1. 华为云 **控制台 → 备案 → 新增备案（网站备案）**；
2. 需要材料：主体信息（个人身份证 / 企业营业执照 + 法人信息）、**ECS 公网 IP（`<server-host>`）**、网站名称与服务内容、真实性核验（人脸/幕布拍照按指引）；
3. 提交后：华为云初审（1–2 个工作日）→ 通信管理局审核（约 1–20 个工作日）；
4. 备案通过后：
   - 网站底部需展示 **ICP 备案号** 并链接工信部（`https://beian.miit.gov.cn`）；
   - **30 日内**完成 **公安联网备案**（登录全国互联网安全管理服务平台）；
5. 备案期间：域名可解析，但**不要急于对外提供 80/443 正式服务**；继续用 `:8443` 自签方案。

> 无备案也能签证书（走 DNS-01，见 §H.3），但**访问仍可能被拦截**——备案是访问层面的前提，不是证书层面的。

---

## D. 安全组 / 防火墙放行

1. 华为云 **控制台 → VPC → 安全组 → 你的 ECS 安全组 → 入方向 → 添加规则**：

| 协议 | 端口 | 源地址 | 用途 |
|---|---|---|---|
| TCP | 22 | 你的管理 IP/32（或临时 0.0.0.0/0） | SSH 运维 |
| TCP | **80** | 0.0.0.0/0 | Let's Encrypt HTTP-01 校验 + HTTP 跳转 |
| TCP | **443** | 0.0.0.0/0 | HTTPS 正式入口 |
| TCP | 1883 | Edge 所在 IP/32 | MQTT 上行（Edge 需要时） |

2. 服务器本机防火墙若开启（ufw/firewalld），同步放行 80/443。

> 现在服务用 `:8443`（`docker-compose.ip.yml` 映射 `8443:443`）；切换后会改为标准 `80/443`（`docker-compose.override.yml`）。

---

## E. 服务器：切到域名模式并签发正式证书

前置：A–D 已完成，`.env` 里能填域名了。以下在**服务器** `/opt/falljepa` 执行。

### E.1 修改环境变量

```bash
cd /opt/falljepa
vi .env
#   DOMAIN=<域名>
#   LETSENCRYPT_EMAIL=<你的真实邮箱>   # 证书到期提醒收件人
```

### E.2 停掉当前 IP 模式（8443）栈

```bash
docker compose -f docker-compose.yml -f docker-compose.ip.yml down
```

### E.3 先演练（STAGING 避免触发正式环境限流）

```bash
STAGING=1 bash deploy/init-letsencrypt.sh
```

脚本做的事（4 步）：
1. 在 `letsencrypt` 卷里生成**临时自签证书**（保证 nginx 能先起来）；
2. `docker compose up -d --build`（默认加载 `docker-compose.yml + override.yml`，即 **80:80 + 443:443** + 常驻 certbot）；
3. `certbot certonly --webroot -w /var/www/certbot -d <域名>` 走 **HTTP-01** 申请正式证书；
4. `nginx -t && nginx -s reload`。

> 演练成功后再删掉测试证书并签正式：`docker compose run --rm --entrypoint certbot certbot delete --cert-name <域名>`，然后执行 E.4。

### E.4 签正式证书

```bash
bash deploy/init-letsencrypt.sh
```

### E.5 验证

```bash
echo | openssl s_client -connect <域名>:443 -servername <域名> 2>/dev/null \
  | openssl x509 -noout -subject -issuer -dates
# 期望：issuer = C=US, O=Let's Encrypt, CN=R11（或 R10/E5 等）
curl -sI https://<域名>/health      # 200
```

浏览器打开 `https://<域名>/`，应**无证书警告**。

---

## F. 客户端与配置同步（切端口 8443 → 443）

正式证书后入口从 `https://<server-host>:8443` 变为 `https://<域名>`（默认 443）。

### F.1 后端

```bash
vi /opt/falljepa/backend/.env.docker
#   LIVE_STREAM_BASE_URL=https://<域名>/edge
```
改完重启：`docker compose up -d falljepa`（或 `docker restart falljepa-cloud`）。

### F.2 PC 值班台

在 GUI「切换连接 → 真实联通 · Cloud」填：
- REST：`https://<域名>`
- WebSocket：`wss://<域名>/api/v1/ws/stream`
或改 `%LOCALAPPDATA%\Fall-JEPA\PC Manager\connection.json` 的 `base_url` / `ws_url`。

**并去掉自签兜底**：启动时不再需要 `FALLJEPA_PC_INSECURE_TLS=1`（正式证书系统信任）。

### F.3 Android

`mobile/android/local.properties` 设 `FJ_CLOUD_BASE=https://<域名>`，重新 `./gradlew assembleDebug` 构建。
**去掉自签兜底**：可移除 `res/xml/network_security_config.xml` 里的 trust anchor（改用系统 CA），并移除 Manifest 的 `networkSecurityConfig`（可选）。

### F.4 Edge（源码/实机）

`edge` 的 enrollment / cloud 基地址改为 `https://<域名>`；
**去掉自签兜底**：不再需要 `REQUESTS_CA_BUNDLE`（正式证书由系统/requests 默认信任）。

### F.5 文档

把各文档里的 `<server-host>:8443` 统一改为 `https://<域名>`（含 `README.md`、`DEPLOY-CHECKLIST.md`、部署手册）。

---

## G. 自动续期（已内置，无需人工）

- `certbot` 容器：每 **12 小时** `certbot renew --webroot -w /var/www/certbot --quiet`；
- `nginx` 入口：每 **6 小时** `nginx -s reload` 加载新证书；
- Let's Encrypt 证书有效期 90 天，自动续期在到期前 30 天触发。

巡检（可选）：

```bash
docker logs --tail 50 falljepa-certbot          # 看 renew 是否成功
echo | openssl s_client -connect <域名>:443 -servername <域名> 2>/dev/null | openssl x509 -noout -enddate
```

---

## H. 故障排查 / 替代方案

### H.1 HTTP-01 校验失败（`Timeout during connect` / `Invalid response`）
- 80 端口未放行 / 被运营商拦截 / 未备案被拦；
- `DOMAIN` 与 A 记录不一致；
- nginx 未起来（看 `docker compose ps` 与 `docker logs falljepa-nginx`）；
- 排查：外网 `curl http://<域名>/.well-known/acme-challenge/test` 应能到达（脚本会临时写测试文件）。

### H.2 频繁失败触发限流
- 一定先用 `STAGING=1` 演练；正式环境每域名每周有签发上限。

### H.3 80 被封 / 无法完成 HTTP-01 → 用 DNS-01
DNS-01 不需要 80 端口，只需域名商 API Key：

```bash
# 以华为云 DNS 为例（需安装对应插件容器或本地 certbot）
docker compose run --rm --entrypoint certbot certbot certonly \
  --dns-dns-huaweicloud \
  --dns-dns-huaweicloud-credentials /path/to/credentials.ini \
  -d <域名> -m <邮箱> --agree-tos --no-eff-email
```
> 插件参数随域名商不同；DNS-01 签出的证书与 HTTP-01 完全等价。**备案仍是访问前提**。

### H.4 想退回当前自签 8443（回滚）
```bash
cd /opt/falljepa
# .env 改回 DOMAIN=<server-host>
docker compose -f docker-compose.yml -f docker-compose.ip.yml up -d
```
自签证书仍保存在 `letsencrypt` 卷的 `live/<server-host>/`。

### H.5 客户端报证书错误（切换后）
- 确认用的是 `https://<域名>` 而非旧 `:8443`；
- 系统时间是否正确（时间偏差会导致证书校验失败）；
- PC 若仍带 `FALLJEPA_PC_INSECURE_TLS=1` 不影响，但已无必要。

---

## I. 上线验收清单

- [ ] `dig +short <域名>` = `<server-host>`
- [ ] 备案号已在网站底部展示，公安备案已完成（或已排期）
- [ ] 安全组放行 80/443
- [ ] `openssl s_client` 显示 `issuer = Let's Encrypt`
- [ ] `curl -I https://<域名>/health` = 200
- [ ] 浏览器无证书警告
- [ ] PC / App / Edge 均指向 `https://<域名>` 且工作正常
- [ ] `docker logs falljepa-certbot` 无续期报错
- [ ] `LIVE_STREAM_BASE_URL` 已改为域名（实时预览可用）

---

## 附：不换域名也能用（现状）

当前部署用 `CN=<server-host>` 自签证书 + 三端兜底（PC `FALLJEPA_PC_INSECURE_TLS=1`、Android `network_security_config` trust anchor、Edge `REQUESTS_CA_BUNDLE`），功能完整，仅在"浏览器/系统级信任"上不完美。正式证书主要收益是**去掉三处兜底、消除安全警告**，可按上面流程在拿到域名与备案后再做。