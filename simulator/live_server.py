"""模拟 Edge 的 MJPEG 供流与录像服务。

云端只签发短期 HMAC token，视频数据面由 Edge 直供客户端。本进程用 Pillow 逐帧绘制
模拟画面，通过 `multipart/x-mixed-replace` 持续输出 JPEG，控制台用 `<img>` 直连。

token payload 与后端 app/live_session.py 一致：{sid, did, e, w, h, fps, q}；
同一会话只维护一条渲染流，多个观看者共享，从而支持多人同时观看；
多摄像头设备由 preview_url 追加 `camera_id` 查询参数选择通道：按 (session, camera)
隔离渲染流并在画面标注通道号，不同通道派生不同人形颜色以便肉眼区分；
供流期间同步录制 MJPEG 文件，最后一名观看者离开后回传大小与时长给云端留存。
密钥默认与后端开发默认值一致，生产通过环境变量 LIVE_SECRET 注入。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageDraw, ImageFont

DEFAULT_SECRET = "dev-only-change-me-live"
BOUNDARY = "frame"
FPS = 8
WIDTH, HEIGHT = 640, 360
QUALITY = 70
RECORDING_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_recordings")


def live_secret() -> str:
    return os.environ.get("LIVE_SECRET") or os.environ.get("FALLJEPA_LIVE_SECRET") or DEFAULT_SECRET


def _sign(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def verify_token(token: str, secret: str) -> dict:
    """校验签名与过期时间，返回 payload；无效/过期抛出 ValueError。"""
    try:
        encoded, signature = token.split(".", 1)
        padded = encoded + "=" * (-len(encoded) % 4)
        raw = base64.urlsafe_b64decode(padded)
        payload = json.loads(raw)
    except Exception:
        raise ValueError("invalid")
    if not hmac.compare_digest(_sign(raw, secret), signature):
        raise ValueError("invalid")
    if int(payload.get("e", 0)) < int(time.time()):
        raise ValueError("expired")
    return payload


def _clamp(value, low: int, high: int, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _quality_from_payload(payload: dict) -> tuple[int, int, int, int]:
    """画质参数来自签名 token，客户端无法自行篡改；非法值收敛到默认档。"""
    width = _clamp(payload.get("w"), 320, 1920, WIDTH)
    height = _clamp(payload.get("h"), 180, 1080, HEIGHT)
    fps = _clamp(payload.get("fps"), 1, 20, FPS)
    quality = _clamp(payload.get("q"), 30, 95, QUALITY)
    return width, height, fps, quality


def _font(scale: float):
    try:
        return ImageFont.load_default(size=max(10, int(11 * scale)))
    except TypeError:  # 旧版 Pillow 不支持 size 参数
        return ImageFont.load_default()


def _render_frame(
    device_id: str,
    session_id: str,
    tick: float,
    width: int,
    height: int,
    fps: int,
    quality: int,
    camera_id: str = "",
) -> bytes:
    """绘制一帧模拟画面：深色房间、移动人形、设备/会话/摄像头信息与时间戳。"""
    scale = height / 360.0
    image = Image.new("RGB", (width, height), (10, 20, 34))
    draw = ImageDraw.Draw(image)
    font = _font(scale)
    ground = height - int(80 * scale)

    # 地面与墙面网格，便于看出画面在动
    draw.rectangle([0, ground, width, height], fill=(16, 30, 48))
    step = max(20, int(40 * scale))
    for x in range(0, width, step):
        draw.line([(x, 0), (x, ground)], fill=(18, 34, 54), width=1)
    for y in range(0, ground, step):
        draw.line([(0, y), (width, y)], fill=(18, 34, 54), width=1)

    # 按 camera_id 派生人形主色：多通道画面可肉眼区分；无 camera 时保持默认青色
    person_color = (34, 211, 238)
    if camera_id:
        digest = hashlib.md5(camera_id.encode("utf-8")).digest()
        person_color = (
            80 + digest[0] % 160,
            80 + digest[1] % 160,
            80 + digest[2] % 160,
        )

    # 往返移动的人形（圆形头部 + 躯干），证明是持续刷新的实时帧
    margin = int(80 * scale)
    span = max(1, width - int(160 * scale))
    cx = margin + int((tick * 90 * scale) % (span * 2))
    if cx > margin + span:
        cx = margin + span * 2 - cx
    bob = int(6 * scale * (1 + (tick * 4) % 2))
    draw.ellipse(
        [cx - 5 * scale, (196 + bob) * scale, cx + 25 * scale, (226 + bob) * scale],
        fill=(240, 196, 120),
    )
    draw.rectangle(
        [cx - 10 * scale, (226 + bob) * scale, cx + 30 * scale, (300 + bob) * scale],
        fill=person_color,
    )
    limb = max(2, int(6 * scale))
    draw.line(
        [(cx - 4 * scale, 260 * scale), (cx - 34 * scale, 296 * scale)],
        fill=person_color,
        width=limb,
    )
    draw.line(
        [(cx + 24 * scale, 260 * scale), (cx + 54 * scale, 296 * scale)],
        fill=person_color,
        width=limb,
    )

    # 跌倒风险提示条：随人形位置轻微变化，只作画面标识，不代表真实推理结果
    level = "SAFE" if cx < width // 2 else "WARNING"
    color = (16, 185, 129) if level == "SAFE" else (245, 158, 11)
    header = int(34 * scale)
    draw.rectangle([0, 0, width, header], fill=(12, 26, 42))
    draw.text(
        (int(14 * scale), int(10 * scale)),
        "FALL-JEPA EDGE · SIMULATED MJPEG",
        fill=(148, 178, 210),
        font=font,
    )
    draw.text((width - int(150 * scale), int(10 * scale)), level, fill=color, font=font)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    draw.text(
        (int(14 * scale), height - int(66 * scale)),
        f"device {device_id}" + (f" · camera {camera_id}" if camera_id else ""),
        fill=(148, 178, 210),
        font=font,
    )
    draw.text(
        (int(14 * scale), height - int(48 * scale)),
        f"session {session_id}",
        fill=(110, 140, 172),
        font=font,
    )
    draw.text(
        (int(14 * scale), height - int(28 * scale)), stamp, fill=(110, 140, 172), font=font
    )
    draw.text(
        (width - int(160 * scale), height - int(28 * scale)),
        f"{width}x{height} · {fps} fps · Q{quality}",
        fill=(110, 140, 172),
        font=font,
    )

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


class StreamSession:
    """一个预览会话的共享渲染流与录像。

    首名观看者接入时启动渲染线程并开始录制，最后一名离开时停止并回传录像信息；
    中间的观看者只读取最新帧，因此多人同时观看不会重复渲染或重复录制。
    """

    def __init__(
        self,
        server: "_LiveServer",
        device_id: str,
        session_id: str,
        width: int,
        height: int,
        fps: int,
        quality: int,
        camera_id: str = "",
    ) -> None:
        self.server = server
        self.device_id = device_id
        self.session_id = session_id
        self.camera_id = camera_id
        self.width = width
        self.height = height
        self.fps = fps
        self.quality = quality

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest: bytes | None = None
        self._seq = 0
        self.viewers = 0

        self._record_file = None
        self._record_started: float | None = None
        self._reported = False

    # ---------- 观看者接入 / 离开 ----------

    def acquire(self) -> None:
        with self._lock:
            if self.viewers == 0:
                self._start_locked()
            self.viewers += 1

    def release(self) -> None:
        thread = None
        with self._lock:
            if self.viewers > 0:
                self.viewers -= 1
            last = self.viewers == 0
            if last:
                self._stop.set()
                thread = self._thread
                self._thread = None
        if not last:
            # 还有其他人观看：保持渲染与录制，不结束录像
            return
        if thread is not None:
            thread.join(timeout=2)
        with self._lock:
            record_file = self._record_file
            started = self._record_started
            self._record_file = None
            self._record_started = None
        if record_file is None:
            return
        try:
            record_file.close()
        except OSError:
            pass
        path = self._record_path()
        try:
            size = os.path.getsize(path)
        except OSError:
            size = None
        duration_ms = int((time.time() - started) * 1000) if started else 0
        self._report("READY" if size else "FAILED", size, duration_ms)

    def next_frame(self, last_seq: int) -> tuple[bytes | None, int]:
        with self._lock:
            if self._seq == last_seq or self._latest is None:
                return None, last_seq
            return self._latest, self._seq

    # ---------- 内部 ----------

    def _record_path(self) -> str:
        suffix = f"__{self.camera_id}" if self.camera_id else ""
        return os.path.join(RECORDING_DIR, f"{self.session_id}{suffix}.mjpg")

    def _start_locked(self) -> None:
        os.makedirs(RECORDING_DIR, exist_ok=True)
        self._reported = False
        try:
            self._record_file = open(self._record_path(), "wb")
        except OSError:
            self._record_file = None
        self._record_started = time.time()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, name=f"edge-live-{self.session_id[:8]}", daemon=True
        )
        self._thread.start()

    def _loop(self) -> None:
        interval = 1.0 / max(1, self.fps)
        while not self._stop.is_set():
            tick = time.time()
            try:
                frame = _render_frame(
                    self.device_id,
                    self.session_id,
                    tick,
                    self.width,
                    self.height,
                    self.fps,
                    self.quality,
                    self.camera_id,
                )
            except Exception:  # 渲染异常不应终止整条流
                frame = None
            with self._lock:
                if frame is not None:
                    self._latest = frame
                    self._seq += 1
                    if self._record_file is not None:
                        try:
                            self._record_file.write(frame)
                        except OSError:
                            self._record_file = None
            self._stop.wait(interval)

    def _report(self, status: str, size: int | None, duration_ms: int) -> None:
        """把录像结果回传云端；Edge 独立运行时没有云端地址则跳过。"""
        if self._reported:
            return
        self._reported = True
        base = self.server.cloud_base_url
        if not base:
            return
        url = f"{base.rstrip('/')}/api/v1/live-sessions/{self.session_id}/recording"
        payload = {
            "device_id": self.device_id,
            "status": status,
            "size_bytes": size,
            "duration_ms": duration_ms,
        }
        headers = {}
        if self.server.device_token:
            headers["X-Device-Token"] = self.server.device_token
        # 云端 SQLite 偶发写锁冲突（database is locked）返回 5xx，短暂退避后重试
        for attempt in range(3):
            try:
                import httpx

                resp = httpx.post(url, json=payload, headers=headers, timeout=3.0)
                if resp.status_code < 500:
                    return
            except Exception:  # 回传失败不影响 Edge 供流
                pass
            time.sleep(0.5 * (attempt + 1))


class _LiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    live_secret: str = DEFAULT_SECRET
    cloud_base_url: str | None = None
    device_token: str | None = None
    streams: dict[str, StreamSession]
    streams_lock: threading.Lock

    def stream_for(
        self, payload: dict, device_id: str, session_id: str, camera_id: str = ""
    ) -> StreamSession:
        width, height, fps, quality = _quality_from_payload(payload)
        # 同一设备会话可能对应多个摄像头通道：按 (session, camera) 隔离渲染流，
        # 否则多通道会抢占同一条流，后接入的通道看到的是首个通道的画面。
        key = f"{session_id}|{camera_id}"
        with self.streams_lock:
            stream = self.streams.get(key)
            if stream is None:
                stream = StreamSession(
                    self, device_id, session_id, width, height, fps, quality, camera_id
                )
                self.streams[key] = stream
            return stream


class _LiveHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "FallJEPA-EdgeLive/0.2"

    def log_message(self, format, *args):  # noqa: A002 - 覆盖基类签名
        # 逐帧请求会刷屏，仅在启动/错误时由外部打印
        return

    def _deny(self, status: int, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _verify(self, params: dict) -> tuple[str, dict] | None:
        device_id = (params.get("device_id") or [""])[0]
        token = (params.get("token") or [""])[0]
        if not device_id or not token:
            self._deny(403, "missing device_id or token")
            return None
        try:
            payload = verify_token(token, self.server.live_secret)
        except ValueError as exc:
            self._deny(410 if str(exc) == "expired" else 403, f"token {exc}")
            return None
        if payload.get("did") != device_id:
            self._deny(403, "token does not match device")
            return None
        return device_id, payload

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path.startswith("/live-recordings/"):
            self._serve_recording(parsed.path, params)
            return
        if parsed.path != "/live.mjpg":
            self._deny(404, "not found")
            return

        verified = self._verify(params)
        if verified is None:
            return
        device_id, payload = verified
        session_id = str(payload.get("sid", ""))
        expires_at = int(payload.get("e", 0))
        if not session_id:
            self._deny(403, "token missing session")
            return
        # 多摄像头设备按通道选择画面；单摄像头/未指定时为空，行为与旧版一致
        camera_id = (params.get("camera_id") or [""])[0]

        stream = self.server.stream_for(payload, device_id, session_id, camera_id)
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()

        interval = 1.0 / max(1, stream.fps)
        stream.acquire()
        try:
            last_seq = -1
            while time.time() <= expires_at:
                frame, seq = stream.next_frame(last_seq)
                if frame is None:
                    time.sleep(min(interval, 0.05))
                    continue
                last_seq = seq
                try:
                    self.wfile.write(f"--{BOUNDARY}\r\n".encode("ascii"))
                    self.wfile.write(b"Content-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii"))
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break
                time.sleep(interval)
        finally:
            # 客户端关闭预览页即退出共享流；最后一人离开时结束录制并回传
            stream.release()

    def _serve_recording(self, path: str, params: dict) -> None:
        name = path.rsplit("/", 1)[-1]
        if not name.endswith(".mjpg"):
            self._deny(404, "not found")
            return
        stem = name[: -len(".mjpg")]
        # 录制文件可能带摄像头后缀（{session}__{camera}.mjpg），会话校验只看前半段
        session_id = stem.split("__", 1)[0]
        verified = self._verify(params)
        if verified is None:
            return
        device_id, payload = verified
        if str(payload.get("sid", "")) != session_id:
            self._deny(403, "token does not match session")
            return
        file_path = os.path.join(RECORDING_DIR, name)
        try:
            size = os.path.getsize(file_path)
            handle = open(file_path, "rb")
        except OSError:
            self._deny(404, "recording not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="falljepa-live-{session_id[:8]}.mjpg"',
        )
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        # 控制台回放需要读取字节自行解码，令牌本身就是访问凭证，允许跨源读取
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Disposition")
        self.end_headers()
        try:
            with handle:
                while True:
                    chunk = handle.read(256 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_OPTIONS(self):  # noqa: N802
        """回放拉取录像时可能触发预检，统一放行只读请求。"""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):  # noqa: N802
        self._deny(405, "method not allowed")


def start_live_server(
    port: int = 9100,
    secret: str | None = None,
    cloud_base_url: str | None = None,
    device_token: str | None = None,
    host: str = "127.0.0.1",
) -> ThreadingHTTPServer:
    """启动 Edge 供流服务（守护线程），返回 server 便于测试关闭。

    host 默认为回环地址；容器或局域网内联调时传 0.0.0.0。
    """
    httpd = _LiveServer((host, port), _LiveHandler)
    httpd.live_secret = secret or live_secret()
    httpd.cloud_base_url = (cloud_base_url or os.environ.get("FALLJEPA_CLOUD_BASE_URL") or "").rstrip("/") or None
    httpd.device_token = device_token or os.environ.get("DEVICE_TOKEN") or None
    httpd.streams = {}
    httpd.streams_lock = threading.Lock()
    threading.Thread(target=httpd.serve_forever, name="edge-live", daemon=True).start()
    return httpd


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Fall-JEPA Edge 模拟 MJPEG 供流")
    parser.add_argument("--port", type=int, default=9100)
    parser.add_argument(
        "--host", default="127.0.0.1", help="绑定地址；容器/局域网联调用 0.0.0.0"
    )
    parser.add_argument("--secret", default=None, help="与云端 LIVE_SECRET 一致")
    parser.add_argument("--cloud-base-url", default=None, help="录像回传的云端地址")
    parser.add_argument("--device-token", default=None, help="设备侧通道令牌")
    args = parser.parse_args()
    httpd = start_live_server(
        args.port, args.secret, args.cloud_base_url, args.device_token, args.host
    )
    print(
        f"Edge Live 已启动: http://{args.host}:{args.port}/live.mjpg?device_id=...&token=..."
    )
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
