# 给成员 C：实时视频对接说明

> 面向：成员 C（Edge 端）
> 目的：Edge 的实时视频流能被 Mobile / PC 直接播放
> 状态：Mobile 端已全部实现，只等 Edge 端确定这两件事

---

## 一、需要 Edge 提供什么

只需要两个东西，**任选一种路线**：

### 路线 A：WebRTC（契约 3.9 的目标方案，Mobile 已就绪）

Edge 需要：
1. **一个信令端点**，接收 Mobile 的 SDP offer，返回 answer
2. **接收 ICE candidate**（trickle）
3. 把摄像头画面编码成 H264/VP8/VP9 推给 peer

**Mobile 期望的信令格式**（HTTP POST，最小实现）：

```http
POST {edgeSignalingBase}/offer
Content-Type: application/json

{
  "sdp": "<Mobile 的 offer SDP>",
  "session_token": "<Cloud 签发的 live token>"
}
```

响应（二选一，两种 Mobile 都能解析）：

```json
{ "sdp": "<Edge 的 answer SDP>" }
```
或
```json
{ "success": true, "data": { "sdp": "<answer SDP>" } }
```

```http
POST {edgeSignalingBase}/candidate
Content-Type: application/json

{
  "session_token": "...",
  "sdpMid": "0",
  "sdpMLineIndex": 0,
  "candidate": "candidate:1 1 udp 2130706431 192.168.1.5 50000 typ host"
}
```

响应任意（Mobile 不看响应体，失败也不阻塞）。

**Mobile 端位置**：`app/src/main/java/com/falljepa/mobile/live/CloudSignaling.kt`
的 `Mode.DirectEdge` 分支，已经实现好了，填 `edgeSignalingBase` 即可用。

> 如果你的信令是 **WebSocket** 而不是 HTTP，告诉我消息格式，我改那一个文件。

---

### 路线 B：RTSP（最快跑通，不用信令）

Edge 起一个 RTSP 服务，Mobile 直接拉流。

```kotlin
// Mobile 端改一处即可（LiveSessionCoordinator.kt）
var route: MediaRoute = MediaRoute.Rtsp
var mediaUrlTemplate: String = "rtsp://<Edge的IP>:8554/live/{device}"
```

**Edge 怎么起 RTSP**（三种都行）：
- **MediaMTX**（推荐，单文件二进制，Windows 直接跑）
  ```
  mediamtx.exe   # 默认监听 8554
  ffmpeg -re -i demo.mp4 -c copy -f rtsp rtsp://localhost:8554/live/cam1
  ```
- **GStreamer**：`gst-rtsp-server`，可直接推 H264
- **文档 4.2 里的 RTSP Simulator**：MP4 → RTSP，你们原计划的方案

**优点**：不需要信令、不需要 WebRTC 库、调试最简单
**缺点**：延迟比 WebRTC 高 200-500ms；NAT 穿透不如 WebRTC（局域网演示无影响）

---

## 二、Mobile 端已实现的能力

| 能力 | 状态 |
|---|---|
| WebRTC 接收端（libwebrtc） | ✅ 已实现，编译通过 |
| SDP offer/answer 协商 | ✅ |
| ICE trickle | ✅ |
| 编解码偏好（H264/VP8/VP9 可配） | ✅ |
| RTSP 拉流（Media3） | ✅ |
| HLS 拉流 | ✅ |
| MP4 播放 | ✅ |
| 全屏 / 静音 / 重试 / 断线重连 | ✅ |
| Cloud 鉴权（token 过期提示） | ✅ |

**路线切换只改一行**：`LiveSessionCoordinator.route`

---

## 三、编解码建议

| 编解码 | 建议 | 原因 |
|---|---|---|
| **H264** | ✅ 首选 | Android 全系硬解，GStreamer/aiortc/Pion 默认支持，CPU 占用最低 |
| VP8 | 可用 | 软件编码容易，但耗电高 |
| VP9 | 不推荐 | Android 硬解支持不齐 |
| AV1 | ❌ 别用 | 老设备不支持 |

Mobile 端默认 `preferredVideoCodec = "H264"`，会重排 SDP 的 payload 顺序来强制优先。

---

## 四、Cloud 侧需要配合的（成员 A）

Mobile 现在的流程（契约 3.9）：

```
1. Mobile → POST /api/v1/live/session        → 返回 { token, signaling_url, iceServers }
2. Mobile → POST /api/v1/live/offer          → Cloud 转发给 Edge，返回 answer
3. Mobile → POST /api/v1/live/candidate      → Cloud 转发给 Edge
4. Mobile ←───── WebRTC 视频流 ────────────── Edge
```

**成员 A 需要**：
- `/live/session`：签发短期 token（90s），返回 Edge 的信令地址
- `/live/offer`：把 Mobile 的 SDP 转给对应 Edge，把 answer 转回来
- `/live/candidate`：同上，转发 ICE

**Mock Cloud 已实现这三个端点**（`D:/桌面/Fall-JEPA-MockCloud/src/server.js`），可以直接参考。

---

## 五、验证方式

Edge 做好后，按这个顺序验：

```bash
# 1. Edge 的信令能通吗
curl -X POST http://<Edge-IP>:8080/offer \
  -H "Content-Type: application/json" \
  -d '{"sdp":"v=0\r\n..."}'
# 应该返回带 sdp 的 JSON

# 2. Edge 的流能拉吗（RTSP 路线）
ffplay rtsp://<Edge-IP>:8554/live/cam1

# 3. Mobile 装上 APK 看画面
adb install -r app-debug.apk
adb shell am start -n com.falljepa.mobile/.MainActivity
```

---

## 六、当前阻塞点

| 事项 | 状态 |
|---|---|
| Mobile 端实现 | ✅ 完成，APK 43MB 已编译 |
| Edge 信令方案（HTTP/WS） | ⏳ 等成员 C |
| Edge 编解码选择 | ⏳ 等成员 C |
| Cloud 中转实现（成员 A） | ⏳ 只有 Mock 版 |

**Edge 一旦定了上面两件事，Mobile 侧只需要改配置，不需要改代码。**
