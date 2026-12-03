# Fall-JEPA 本地模拟器

Edge / PC / Mobile 三端在真实端未接入时的替代实现，用于本地联调云端。

| 脚本 | 模拟对象 | 行为 |
|---|---|---|
| `simulator.py` | Edge | 上报心跳 / 遥测 / 风险 / 事件；轮询并回执下行命令；内置 MJPEG 供流并 ack 实时预览会话 |
| `mock_clients.py --mode pc` | PC Manager | 登录 → 设备 / 事件 / 告警查询 → 抢单处置 → 下发 PING 并等回执 |
| `mock_clients.py --mode mobile` | Mobile App | 登录后用 Access Token 订阅 WebSocket 接收告警推送 |
| `mock_clients.py --mode rbac` | 权限验证 | 按 permission_model.md 验证未认证 / 角色越权 / 令牌轮换与登出 / 审计留痕与范围 |

## 安装

```bash
pip install -e ../common/sdk/python
pip install -r requirements.txt
```

## Edge Simulator

```bash
python simulator.py --host 127.0.0.1 --port 8000 --devices 4 --rounds 5 --interval 2
```

参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--host` / `--port` | 127.0.0.1 / 8000 | 后端地址 |
| `--devices` | 4 | 设备数（旧参数，等价 `--rooms`） |
| `--rooms` | 取 `--devices` | 房间数，场景按 SAFE / WARNING / CRITICAL / OFFLINE 循环 |
| `--residents-per-room` | 1 | 每间房间住户数，风险与事件从这些住户中随机 |
| `--rounds` | 5 | 每台设备上报轮数 |
| `--interval` | 2 | 每轮间隔秒数 |
| `--event-every` | 2 | CRITICAL 设备每 N 轮发一次事件（WARNING 为其 3 倍且至少 3 轮） |
| `--incident-ticks` | 3 | 事件前风险攀升轮数 |
| `--recovery-ticks` | 4 | 事件后风险回落轮数 |
| `--anomaly-rate` | 0.05 | 每轮进入短时运行异常的概率（CPU 飙高、队列堆积、掉帧） |
| `--offline-every` | 0 | 每 N 轮模拟一次离线，0 表示不模拟 |
| `--offline-ticks` | 2 | 单次离线持续轮数，结束自动上报 `DEVICE_STATUS=ONLINE` |
| `--command-fail-rate` | 0 | 命令回执失败率（0~1），用于验证失败链路 |
| `--command-delay` | 0 | 命令执行延迟秒数 |
| `--pc-every` | 0 | 每 N 台设备模拟一台 PC 接入（`WINDOWS`） |
| `--mobile-every` | 0 | 每 N 台设备模拟一台移动端接入（`ANDROID`） |
| `--seed` | 42 | 随机种子（风险值可复现） |
| `--live-port` | 9100 | Edge MJPEG 供流端口（与控制台 `LIVE_STREAM_BASE_URL` 对应） |
| `--live-secret` | 环境变量 `LIVE_SECRET` | 预览 token 密钥，必须与云端一致 |
| `--device-token` | 环境变量 `INGEST_AUTH_TOKEN` | 设备令牌（云端开启设备鉴权时使用） |
| `--admin-user` / `--admin-password` | `admin` / env `BOOTSTRAP_ADMIN_PASSWORD` | 用管理账号从 `/rooms` 拉取云端真实 room_id，避免事件房间显示「未知房间」 |
| `--keep-alive` | 关闭 | 上报结束后保持进程存活，持续上报并 ack 实时预览请求 |

所有新增参数默认值等价于原来的 4 房间行为，不传即与旧版一致。

### 更丰富的模拟数据

```bash
# 12 间房、每房 2 位住户，混入 PC / 移动端，周期性离线，命令 15% 失败
python simulator.py --rooms 12 --residents-per-room 2 --pc-every 4 --mobile-every 5 \
    --offline-every 20 --command-fail-rate 0.15 --anomaly-rate 0.12 --keep-alive
```

- 风险曲线：基线随机游走 → 事件前逐步攀升 → 峰值触发 `EVENT_CREATED` → 指数回落，曲线可见「攀升-事件-回落」形态；
- 运行指标：CPU / GPU / 内存 / 帧率 / 队列按接入形态（Edge / PC / 移动端）取不同区间随机游走，
  并按 `--anomaly-rate` 概率出现 CPU 85~98%、队列 8~20、帧率打 6 折的短时异常，磁盘可用量缓慢下降后清理；
- 生命周期：`--offline-every` 让设备周期性 `OFFLINE` 并在 `--offline-ticks` 后恢复 `ONLINE`，可验证恢复链路；
- 下行链路：命令回执可按 `--command-fail-rate` 返回 `FAILED`，配合 `--command-delay` 模拟慢设备。 

### 实时预览供流

`simulator.py` 启动时会在 `127.0.0.1:9100` 拉起 MJPEG 服务（`live_server.py`），
并给每台在线设备起守护线程轮询 `/devices/{id}/live-sessions/pending`，收到请求后 ack。
控制台点击「实时预览」即可看到画面；Room104（OFFLINE）不 ack，用于验证离线拒绝。

```bash
# 保持运行，配合控制台反复开关实时预览
python simulator.py --devices 4 --rounds 1 --interval 180 --keep-alive

# 单独启动供流服务（需同时有 simulator 负责 ack）
python live_server.py --port 9100
```

画面为 Pillow 绘制的模拟内容（移动人形 + 设备号 / 会话号 / UTC 时间），显著标注 `SIMULATED EDGE`，
不代表真实推理结果。

**多摄像头通道**：`preview_url` 若带 `camera_id` 查询参数，`live_server.py` 会按 `(session, camera)`
隔离渲染流，并在画面底部标注 `camera <id>`、按通道派生不同人形颜色，便于肉眼区分。不带 `camera_id`
时行为与旧版一致（单通道）。单测：`python simulator/tests/test_live_camera.py`。

## PC / Mobile 模拟客户端

```bash
python mock_clients.py --mode pc                        # 完整处置链 + 命令回执
python mock_clients.py --mode mobile --seconds 15       # 订阅实时推送 15 秒
python mock_clients.py --mode rbac                      # 权限越权用例验证
```

默认以 `orgadmin` 登录（口令见 `backend/app/seed.py`），可用 `--username` / `--password` 切换账号
（如 `--username staff` 验证「护理人员不能下发命令」）。
需要 Edge Simulator 同时在跑，PC 下发的命令才会有回执，Mobile 才能收到新告警。

## 四类场景

| 房间 | 场景 | 行为 |
|---|---|---|
| Room101 | SAFE | 风险基线 0.05~0.15，仅更新风险，不触发事件 |
| Room102 | WARNING | 风险基线 0.34~0.52，周期性攀升至 0.62~0.69 触发事件后回落 |
| Room103 | CRITICAL | 风险基线 0.72~0.88，周期性攀升至 0.93~0.99 发 `EVENT_CREATED` → 云端建告警 |
| Room104 | OFFLINE | 仅上报一次 `DEVICE_STATUS=OFFLINE`，此后不接受命令下发 |

房间数超过 4 时按上述顺序循环（Room105 回到 SAFE，依此类推）。

设备 / 摄像头 / 被照护人 / 房间的 ID 用固定命名空间（`uuid5`）生成，每次运行一致，便于复现验证。
## 房间 room_id 与云端对齐（修复「未知房间」）

历史问题：`uuid5("{房间名}:room")` 生成的 room_id 与云端 `rooms` 表的真实 UUID 不一致，导致事件/告警
的房间名解析为空 → App 显示「未知房间」。后端房间名统一按 `event.room_id` 查 `rooms`（`alarms.py` / `events.py`）。

修复：`simulator.py` 启动时用管理账号 `GET /api/v1/rooms`，把云端真实 `room_id` 按序写入各房间
（`_device_ids` 优先用 `room["room_id"]`，拉取失败才回退 uuid5）。默认账号 `admin`，密码取环境变量
`BOOTSTRAP_ADMIN_PASSWORD`（也可用 `--admin-user/--admin-password` 或 env `ADMIN_USER/ADMIN_PASSWORD` 覆盖）。

部署（云端容器挂载 宿主 `/opt/edge/simulator` → 容器 `/opt/sim`）：更新 `simulator.py` 后重启 Edge 容器即可，
启动日志会打印 `[ROOMS] 已按云端对齐 N 个房间 room_id`。修复后**新产生**的告警房间名正确；重启前的历史告警
仍保留旧 room_id（显示「未知房间」），可按需清理。
