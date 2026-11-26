"""录像端到端验证：申请上传授权 -> 预签名直传 -> 完成回调 -> 播放地址 -> 回读比对。

全程走真实 HTTP 接口（除事件无创建接口，直接写库造前置事件）。
在容器内运行：

    docker exec falljepa-cloud python /app/verify-recording-e2e.py
"""
import os
import sys
import uuid

import httpx

from app import models
from app.db import SessionLocal

BASE = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
ADMIN = os.environ.get("BOOTSTRAP_ADMIN_USER", "admin")
PASSWORD = os.environ["BOOTSTRAP_ADMIN_PASSWORD"]
DEVICE_HEADERS = {"X-Device-Token": os.environ.get("INGEST_AUTH_TOKEN", "")}
PAYLOAD = b"FALLJEPA-E2E-RECORDING-" + uuid.uuid4().hex.encode()

http = httpx.Client(base_url=BASE, timeout=60)


def step(name):
    print(f"--- {name}")


try:
    step("登录")
    resp = http.post("/api/v1/auth/login", json={"username": ADMIN, "password": PASSWORD})
    resp.raise_for_status()
    data = resp.json()["data"]
    jwt = {"Authorization": f"Bearer {data['access_token']}"}
    org = data["user"].get("organization_id")
    if not org:
        org = http.get("/api/v1/organizations", headers=jwt).json()["data"]["items"][0]["organization_id"]
    print("[OK] admin 登录，org =", org)

    step("创建设备")
    device_id = str(uuid.uuid4())
    resp = http.post(
        "/api/v1/devices",
        headers=jwt,
        json={"device_id": device_id, "name": "E2E Edge", "organization_id": org,
              "device_type": "EDGE", "platform": "LINUX"},
    )
    if resp.status_code not in (200, 201, 409):
        print("[FAIL] 创建设备", resp.status_code, resp.text[:200])
        sys.exit(1)
    print("[OK] 设备:", device_id)

    step("造前置事件（无创建接口，直接写库）")
    event_id = str(uuid.uuid4())
    db = SessionLocal()
    try:
        db.add(models.Event(event_id=event_id, device_id=device_id, organization_id=org,
                            risk=0.91, risk_level="CRITICAL"))
        db.commit()
    finally:
        db.close()
    print("[OK] 事件:", event_id)

    step("申请上传授权 /recordings/upload-url")
    resp = http.post(
        f"/api/v1/events/{event_id}/recordings/upload-url",
        headers=DEVICE_HEADERS,
        json={"device_id": device_id, "content_type": "video/mp4",
              "size_bytes": len(PAYLOAD), "duration_ms": 3000},
    )
    resp.raise_for_status()
    target = resp.json()["data"]
    recording_id = target["recording_id"]
    upload_url = target["upload_url"]
    print("[OK] recording_id =", recording_id)
    print("[OK] upload 方式 =", target["method"], "| URL 前缀 =", upload_url.split("?")[0][:80])

    step("预签名直传 PUT")
    put = httpx.put(upload_url, content=PAYLOAD, headers=target.get("headers") or {}, timeout=60)
    print("[OK] PUT HTTP", put.status_code)
    put.raise_for_status()

    step("完成回调 /recordings/{id}/complete")
    resp = http.post(
        f"/api/v1/recordings/{recording_id}/complete",
        headers=DEVICE_HEADERS,
        json={"device_id": device_id, "size_bytes": len(PAYLOAD), "duration_ms": 3000},
    )
    resp.raise_for_status()
    rec = resp.json()["data"]
    print("[OK] status =", rec["status"], "| size =", rec["size_bytes"],
          "| sha256 =", (rec.get("sha256") or "")[:16], "...")

    step("申请播放地址 /playback-url")
    resp = http.post(f"/api/v1/events/{event_id}/playback-url", headers=jwt)
    resp.raise_for_status()
    playback_url = resp.json()["data"]["url"]
    print("[OK] playback URL 前缀 =", playback_url.split("?")[0][:80])

    step("回读比对")
    get = httpx.get(playback_url, timeout=60)
    get.raise_for_status()
    same = get.content == PAYLOAD
    print("[OK] 回读一致" if same else "[FAIL] 回读内容不一致",
          "| 大小 =", len(get.content))

    step("清理（软删除 + 删对象）")
    http.delete(f"/api/v1/recordings/{recording_id}", headers=jwt)
    print("[OK] 已清理")
except Exception as exc:  # noqa: BLE001
    print("[FAIL]", type(exc).__name__, str(exc)[:300])
    sys.exit(1)

print("RECORDING_E2E_OK" if same else "RECORDING_E2E_FAIL")
sys.exit(0 if same else 1)