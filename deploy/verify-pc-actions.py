"""PC 登录后核心操作端到端验证：告警四步 / 事件 feedback / 实时预览。

在容器内运行：
    docker cp /opt/falljepa/verify-pc-actions.py falljepa-cloud:/app/verify-pc-actions.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-pc-actions.py
"""
import time
import uuid
from urllib.parse import urlparse

import httpx

from app import models
from app.db import SessionLocal

BASE = "http://127.0.0.1:8000"
client = httpx.Client(base_url=BASE, timeout=20)
data = client.post("/api/v1/auth/login", json={"username": "orgadmin", "password": "Demo@12345"}).json()["data"]
headers = {"Authorization": "Bearer " + data["access_token"]}
org = data["user"].get("organization_id")

event_id = str(uuid.uuid4())
device_id = str(uuid.uuid4())
db = SessionLocal()
db.add(models.Event(event_id=event_id, device_id=device_id, organization_id=org, risk=0.9, risk_level="CRITICAL"))
db.flush()
db.add(models.Alarm(event_id=event_id, device_id=device_id, organization_id=org,
                    alarm_status="NEW", risk=0.9, risk_level="CRITICAL"))
db.commit()
db.close()

alarms = client.get("/api/v1/alarms", headers=headers, params={"alarm_status": "NEW", "page_size": 50}).json()["data"]["items"]
alarm = next(item for item in alarms if item.get("event_id") == event_id)
alarm_id = alarm["alarm_id"]

steps = {}
for action in ("assign", "acknowledge", "in_progress"):
    steps[action] = client.post(f"/api/v1/alarms/{alarm_id}/{action}", headers=headers).status_code
steps["resolve"] = client.post(f"/api/v1/alarms/{alarm_id}/resolve", headers=headers,
                               json={"result": "CONFIRMED_FALL", "notes": "PC 联调"}).status_code
final_status = client.get(f"/api/v1/alarms/{alarm_id}", headers=headers).json()["data"]["alarm_status"]
print("告警四步:", steps, "| 最终状态:", final_status)

fr = client.post(f"/api/v1/events/{event_id}/feedback", headers=headers,
                 json={"result": "CONFIRMED_FALL", "notes": "PC 联调"})
print("事件 feedback:", fr.status_code)

ok_preview = False
devices = client.get("/api/v1/devices", headers=headers, params={"page_size": 50}).json()["data"]["items"]
online = [d for d in devices if d.get("device_status") == "ONLINE"]
if online:
    target = online[0]
    session = client.post(f"/api/v1/devices/{target['device_id']}/live-sessions", headers=headers, json={}).json()["data"]
    sid, preview, status = session["session_id"], session["preview_url"], session["status"]
    for _ in range(20):
        if status == "ACTIVE":
            break
        time.sleep(0.5)
        status = client.get(f"/api/v1/live-sessions/{sid}", headers=headers).json()["data"]["status"]
    head = b""
    try:
        parsed = urlparse(preview)
        with httpx.stream("GET", f"https://nginx{parsed.path}?{parsed.query}", verify=False, timeout=15) as resp:
            for chunk in resp.iter_bytes():
                head += chunk
                if len(head) >= 4096:
                    break
        client.post(f"/api/v1/live-sessions/{sid}/leave", headers=headers)
    except Exception as exc:  # noqa: BLE001
        print("预览拉流异常:", exc)
    ok_preview = status == "ACTIVE" and b"\xff\xd8" in head
    print("实时预览: 会话", status, "| 含JPEG", b"\xff\xd8" in head, "(设备", target["name"], ")")
else:
    print("实时预览: 无在线设备")

ok = all(v == 200 for v in steps.values()) and final_status == "RESOLVED" and fr.status_code == 200 and ok_preview
print("PC_ACTIONS_OK" if ok else "PC_ACTIONS_FAIL")
raise SystemExit(0 if ok else 1)