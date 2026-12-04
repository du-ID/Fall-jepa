# 多 Edge / 多摄像头上游 实时预览路由 —— 设计文档（评审稿，未改生产代码）

> 目标：让「多台 Edge 采集盒 / 多摄像头」场景下，PC「多画面/实时监控」与 App「实时预览」在点某个设备/摄像头时，视频从**该设备所属的那台 Edge** 拉流。
> 现状：系统只支持「所有实时预览都从同一个 Edge 上游取流」。本文给出改造方案与"用两个本机 MJPEG 源"的验证方法。
> 说明：`<server-host>` 指服务器公网/域名；本文仅为设计，未修改任何生产代码。

---

## 1. 现状（单上游）

| 层 | 现状 | 代码位置 |
|---|---|---|
| nginx | `location /edge/` 反代到**单一** `set $edge http://${EDGE_UPSTREAM}`（默认 `host.docker.internal:9100`） | `deploy/nginx/templates/default.conf.template` |
| 后端 | `build_preview_url()` 用**单一** `settings.live_stream_base_url`（默认 `http://127.0.0.1:9100`）拼 `{"{base}/live.mjpg?device_id=&token="}` | `backend/app/live_session.py:78`、`config.py:58` |
| 实时会话 | `POST /api/v1/devices/{id}/live-sessions` 创建会话，返回 `preview_url` | `backend/app/routers/live_sessions.py:188/270` |
| 设备 | `Device` 有 `room_id`、`cameras`(JSON 通道列表)，**无 edge/上游地址字段** | `backend/app/models.py` |
| 供流端 | `simulator/live_server.py`：`GET /live.mjpg?device_id=&token=`，`--port` 可指定（默认 9100） | `simulator/live_server.py` |

结论：`preview_url` 永远是同一个 base，多台 Edge 时无法把 A 设备的流指到 Edge1、B 设备指到 Edge2。

---

## 2. 改造方案对比

| 方案 | 做法 | 优点 | 缺点 | 结论 |
|---|---|---|---|---|
| **A（推荐）设备级 `edge_base_url` 直连** | Device 增加 `edge_base_url`；`build_preview_url` 按设备选择 base（空则回退全局） | 改动最小、向后兼容、PC/App 零改（用后端返回的 url） | Edge 地址需客户端可达（公网/同域反向代理/VPN）；地址暴露 | ✅ 首选 |
| B 后端流代理 | 后端加 `/api/v1/devices/{id}/stream`，按设备反代 MJPEG | 统一入口、隐藏 Edge、可统一鉴权 | 后端当前 **uvicorn 单 worker**，长连接 MJPEG 会占用 worker，需多 worker/异步流式，代价大 | 备选（规模化后再做） |
| C nginx `map` 多上游 | `map $edge_key $edge_upstream {…}`，路径 `/edge/{edge_key}/...` | 统一入口、运维集中 | 每加一台 Edge 要改 nginx 配置并 reload；设备↔edge_key 需映射 | 备选（运维友好） |

> 推荐 **A**：与现有 `build_preview_url` 结构天然契合（只需把 base 从"全局单值"换成"按设备的 base"），默认空值回退全局，**完全向后兼容**。

---

## 3. 详细设计（方案 A）

### 3.1 数据模型
- `Device` 新增字段：
  ```python
  edge_base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
  # 该设备所属 Edge 的供流基地址，如 https://edge1.<domain> 或 http://10.0.0.11:9100
  # 为空时回退 settings.live_stream_base_url（单上游，兼容现状）
  ```
- 多摄像头：`Device.cameras`(JSON) 已存在（通道列表）。若一设备多摄像头，`preview_url`/`build_preview_url` 增加 `camera_id` 参数；Edge 供流端按 `device_id + camera_id` 返回对应通道。单摄像头场景忽略。

### 3.2 后端
- `live_session.build_preview_url(device, token)` 改为接收设备（或其 edge_base_url）：
  ```python
  base = (device.edge_base_url or settings.live_stream_base_url).rstrip("/")
  # 多摄像头：base + f"/live.mjpg?device_id={did}&camera_id={cid}&token={token}"
  ```
- `POST /devices/{id}/live-sessions` 取出设备记录后传入；未配 `edge_base_url` 的设备行为不变（回退全局）。
- 迁移：新增列（幂等，`nullable`）。

### 3.3 客户端（PC / App）
- **无需改**：二者都用后端返回的 `preview_url` 播放（PC `MjpegPlayerController`/App `MjpegPlayerController`）。
- **混合内容注意**：页面是 https 时，Edge 的 `edge_base_url` 也应 https，或经同域反向代理（见 3.4），否则浏览器拦截 http 视频。

### 3.4 Edge 在 NAT 后的两种部署形态
- **形态 1：Edge 有可达地址**（公网 IP/域名或与客户端同内网）：`edge_base_url` 直接填 Edge 的 MJPEG 地址（建议 https）。
- **形态 2：统一经云端入口（不暴露 Edge）**：Edge 前置各自反向代理，或用方案 C 的 nginx `map`：
  ```nginx
  map $arg_edge / $edge_upstream { default http://host.docker.internal:9100;
      edge1 http://10.0.0.11:9100; edge2 http://10.0.0.12:9100; }
  location /edge/{ ... }   # 用 edge_key 选择上游
  ```
  此时设备的 `edge_base_url` 填 `https://<server-host>/edge/edge1` 之类的同域路径；新增 Edge 需改 map + reload（可脚本化）。

### 3.5 兼容与安全
- `edge_base_url` 为空 → 回退全局，**现状设备零影响**；
- `preview_url` 仍带短时签名 token（`live_session.verify_token` 校验），不因多渠道而削弱；
- Edge 地址对外暴露时，建议只开 MJPEG 端口 + token 校验，不加其他管理面；
- 回滚：清空 `edge_base_url` 即回到单上游。

---

## 4. 用两个本机 MJPEG 源验证（无需真实第二台 Edge）

复用 `simulator/live_server.py`（本身就是 `/live.mjpg?device_id=&token=` 的 MJPEG 服务，支持 `--port`）起**两个**供流源，分别代表两台 Edge：

### 4.1 起两个供流源
```bash
# 终端1：Edge1 → 9101
python simulator/live_server.py --host 0.0.0.0 --port 9101
# 终端2：Edge2 → 9102
python simulator/live_server.py --host 0.0.0.0 --port 9102
```
> 若两实例需返回不同画面以肉眼区分：给每个实例传入不同的占位帧/颜色参数（simulator 支持自定义视频源；或改一个实例返回纯色帧）。仅验证"路由"时，能连接到不同端口即已证明。

### 4.2 给两台设备配不同上游
```bash
# 设备 A → Edge1
curl -k -X PATCH -H "Authorization: Bearer <orgadmin-token>" -H "Content-Type: application/json" \
  -d '{"edge_base_url":"http://127.0.0.1:9101"}' \
  https://<server-host>:8443/api/v1/devices/<deviceA>
# 设备 B → Edge2
curl -k -X PATCH ... -d '{"edge_base_url":"http://127.0.0.1:9102"}' .../devices/<deviceB>
```
（若 `edge_base_url` 未在 PATCH 白名单，则先用 set-user-email 类似的运维脚本或管理接口写入。）

### 4.3 断言 preview_url 路由正确
```bash
# 建 A 的实时会话，preview_url 应含 :9101
curl -k -X POST -H "Authorization: Bearer <token>" https://<server-host>:8443/api/v1/devices/<deviceA>/live-sessions
# 断言：返回 preview_url 的 host:port == 9101
# 建 B 的实时会话，preview_url 应含 :9102
curl -k -X POST ... /devices/<deviceB>/live-sessions   # host:port == 9102
```

### 4.4 拉流验证画面来自不同源
```bash
# 用返回的 preview_url 拉 MJPEG（保存前若干字节/多帧）
curl -s "<preview_url_A>" --max-time 3 -o /tmp/a.mjpg
curl -s "<preview_url_B>" --max-time 3 -o /tmp/b.mjpg
# 若两源画面不同：文件内容不同 → 证明 A/B 各自路由到 Edge1/Edge2
sha256sum /tmp/a.mjpg /tmp/b.mjpg   # 期望不同
```

### 4.5 回归（不可少）
- 设备 C **不填** `edge_base_url` → `preview_url` 回退全局（原 9100），验证向后兼容；
- 现有 PC 多画面 / App 实时预览仍正常（单上游设备）。

---

## 5. 影响面与工作量（评估）

| 项 | 改动 |
|---|---|
| 模型 + 迁移 | Device 加 `edge_base_url`（1 列，nullable，幂等） |
| 后端 | `build_preview_url` 按设备选 base（含 camera_id 可选）；`live_sessions` 创建处传设备 |
| 管理接口 | `PATCH /devices/{id}` 允许 `edge_base_url`（白名单） |
| PC/App | 无（用返回 url）；可选：PC 设备管理页加"供流地址"字段编辑 |
| nginx | 方案 A 形态1 无需改；形态2 需 map（备选） |
| 验证 | 起 2 个 `live_server` 实例 + 上面脚本 |

工作量：**中小**（属可控改造，核心是"base 从全局改按设备 + 加一列"）；难度在**部署形态选择**（Edge 在 NAT 后需 3.4 的形态 2）。

## 6. 验收标准
- [ ] 设备 A/B 分别设不同 `edge_base_url`，各自 `live-sessions` 返回的 `preview_url` 指向对应 Edge；
- [ ] 两路 preview_url 拉到的 MJPEG 来自不同源（画面/哈希不同）；
- [ ] 未配 `edge_base_url` 的设备仍走全局上游（向后兼容）；
- [ ] PC 多画面 / App 实时预览 在单上游与多上游下均正常；
- [ ] `edge_base_url` 为空即回滚到单上游。

## 7. 建议

- 若短期仍是**单机房单/少摄像头**：维持现状即可，本设计留档备用；
- 若确定要多 Edge：按方案 A 落地（数据模型 + base 选择 + 管理页字段），验证用本文 §4 的"两个本机 MJPEG 源"即可，无需真实第二台硬件；
- 若 Edge 全在 NAT 内、希望客户端只见一个域名：采用形态 2（nginx map）或后续方案 B（后端代理，需先解决单 worker 长连接问题）。
---

## 8. 视频链路：控制面 / 数据面时序图

> 本节为现状链路说明：**数据面视频由 Edge 直供，云端只做鉴权与签发票据、不转发视频**。方案 A（`Device.edge_base_url` 按设备选流）与 `camera_id` 分通道均已落地（迁移 `c3d4e5f6a7b8` / `c4d5e6f7a8b9`）。

### 8.1 实时预览（控制面 + 数据面）

```mermaid
sequenceDiagram
    autonumber
    participant PC as PC 值班台
    participant App as 移动端 App
    participant Cloud as 云端 backend
    participant Edge as Edge（摄像头供流）

    rect rgb(235,244,255)
    Note over PC,Edge: 控制面 —— 云端只签发票据，不转发视频
    PC->>Cloud: POST /api/v1/devices/{id}/live-sessions  {camera_id}
    App->>Cloud: POST /api/v1/devices/{id}/live-sessions  {camera_id}
    Cloud->>Cloud: 建 LiveSession(REQUESTED)，签发 HMAC token {sid,did,cid,e,w,h,fps,q}
    Cloud-->>PC: {session_id, preview_url, recording_url}
    Cloud-->>App: {session_id, preview_url, recording_url}
    Edge->>Cloud: GET /devices/{id}/live-sessions/pending（设备令牌）
    Edge->>Cloud: POST /live-sessions/{sid}/ack → ACTIVE
    end

    rect rgb(235,255,238)
    Note over PC,Edge: 数据面（实时预览）—— Edge 直供 MJPEG，经 nginx /edge 反代
    PC->>Edge: GET preview_url  /live.mjpg?token&camera_id&device_id
    App->>Edge: GET preview_url  /live.mjpg?token&camera_id&device_id
    Edge-->>PC: multipart/x-mixed-replace 持续 JPEG 帧
    Edge-->>App: multipart/x-mixed-replace 持续 JPEG 帧
    Note over Edge: 按 (sid,camera) 隔离；首观看者开始录制 {sid}__{camera}.mjpg，多人共享一条流
    end

    rect rgb(255,247,235)
    Note over Edge,Cloud: 会话录像回传
    PC->>Edge: 关闭预览（最后观看者离开）
    App->>Edge: 关闭预览
    Edge->>Edge: 停止录制，统计 size/duration
    Edge->>Cloud: POST /live-sessions/{sid}/recording  {status,size,duration}
    PC->>Cloud: GET /live-sessions/{sid}（READY 后含 recording_url）
    PC->>Edge: GET /live-recordings/{sid}__{camera}.mjpg?token → 下载/回放
    end
```

### 8.2 事件录像（另一路，走 OBS）

```mermaid
sequenceDiagram
    autonumber
    participant Edge
    participant Cloud as 云端 backend
    participant OBS as 对象存储 OBS
    participant PC as PC/App

    Edge->>Cloud: 申请上传授权（presign）
    Cloud-->>Edge: 上传 URL
    Edge->>OBS: PUT 事件录像 MP4
    Edge->>Cloud: POST /recordings/{event_id}/complete
    Note over Cloud: 仅存 Recording 元数据，视频不落 Cloud
    PC->>Cloud: GET/POST /events/{id}/playback
    Cloud-->>PC: OBS 短时签名 URL
    PC->>OBS: GET 事件录像 MP4（回放）
```

### 8.3 每端一跳

| 跳 | 谁→谁 | 传什么 | 是否经云端 |
|---|---|---|---|
| 1 | PC/App → Cloud | 申请会话（camera_id） | 是（仅控制） |
| 2 | Cloud → PC/App | token + `preview_url` / `recording_url` | 是（仅控制） |
| 3 | Edge → Cloud | pending 轮询 / ack / 录像回传 | 是（仅控制/元数据） |
| 4 | PC/App → Edge | `GET /live.mjpg` 拉 MJPEG | **否，Edge 直供** |
| 5 | Edge → OBS | 事件录像 MP4 直传 | **否，直传 OBS** |
| 6 | PC/App → OBS | 拉 MP4 回放 | **否，直连 OBS** |

### 8.4 现状差异（simulator vs 真实 Edge）

- **线上当前**：`Edge = simulator 容器`，提供 `/live.mjpg`（9100，经 nginx `/edge` 反代）与 MQTT 上报，8.1 数据面成立。
- **真实 Edge 实机**：目前**没有** `/live.mjpg`，只有 `relay.py` 逐帧 `POST /api/edge/frame` 推给 **PC 本机中继**（`pc_manager/edge_relay.py`）→ PC 显示；移动端/云端模式 MJPEG 预览对真实 Edge **尚未闭环**。
- 多通道 `camera_id` 贯穿：token `cid`、`preview_url`、帧头 `X-Camera-Id`、录像文件名 `__{camera}`。