"""Edge 实时预览端到端验证：申请会话 → 等 ACTIVE → 经 Nginx 拉 MJPEG 首帧。

在容器内运行：
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-edge.py
"""
import os
import time
from urllib.parse import urlparse

import httpx

BASE = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
PASSWORD = os.environ["BOOTSTRAP_ADMIN_PASSWORD"]

client = httpx.Client(base_url=BASE, timeout=30)
resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD})
resp.raise_for_status()
data = resp.json()["data"]
headers = {"Authorization": f"Bearer {data['access_token']}"}

devices = client.get("/api/v1/devices", headers=headers, params={"page_size": 50}).json()["data"]["items"]
print("设备:", [(d["name"], d["device_status"]) for d in devices])
online = [d for d in devices if d.get("device_status") == "ONLINE"]
target = online[0] if online else devices[0]
print("目标设备:", target["name"], target["device_status"])

resp = client.post(f"/api/v1/devices/{target['device_id']}/live-sessions", headers=headers, json={})
print("申请会话 HTTP", resp.status_code)
resp.raise_for_status()
session = resp.json()["data"]
sid = session["session_id"]
preview = session["preview_url"]
print("session:", sid, "| status:", session["status"])
print("preview:", preview[:90])

status = session["status"]
for _ in range(24):
    if status == "ACTIVE":
        break
    time.sleep(0.5)
    status = client.get(f"/api/v1/live-sessions/{sid}", headers=headers).json()["data"]["status"]
print("会话最终状态:", status)
if status != "ACTIVE":
    print("EDGE_E2E_FAIL 会话未激活")
    raise SystemExit(1)

parsed = urlparse(preview)
inner_url = f"https://nginx{parsed.path}?{parsed.query}"
print("经 Nginx 拉流:", "https://nginx" + parsed.path)
head = b""
try:
    with httpx.stream("GET", inner_url, verify=False, timeout=15) as r:
        print("拉流 HTTP", r.status_code, "| content-type:", r.headers.get("content-type"))
        for chunk in r.iter_bytes():
            head += chunk
            if len(head) >= 4096:
                break
except Exception as exc:  # noqa: BLE001
    print("拉流异常:", type(exc).__name__, str(exc)[:200])
    raise SystemExit(1)

# MJPEG 流以 multipart 边界（--frame + 分片头）开头，JPEG SOI(FF D8) 在边界之后
is_jpeg = b"\xff\xd8" in head
is_mjpeg = "multipart/x-mixed-replace" in (r.headers.get("content-type") or "")
print("首段字节:", head[:16].hex(), "| 含JPEG:", is_jpeg, "| MJPEG:", is_mjpeg)

client.post(f"/api/v1/live-sessions/{sid}/leave", headers=headers)
print("已离开会话")

print("EDGE_E2E_OK" if (is_jpeg and is_mjpeg) else "EDGE_E2E_FAIL 首帧不是 JPEG/MJPEG")
raise SystemExit(0 if (is_jpeg and is_mjpeg) else 1)