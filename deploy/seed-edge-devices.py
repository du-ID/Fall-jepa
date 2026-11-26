"""为 Edge 模拟器预置 4 台设备（Room101-104），device_id 按 uuid5 规则生成。

在容器内运行（走真实 API，需 admin 口令）：

    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/seed-edge-devices.py
"""
import os
import uuid

import httpx

BASE = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
NS = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
PASSWORD = os.environ["BOOTSTRAP_ADMIN_PASSWORD"]

client = httpx.Client(base_url=BASE, timeout=20)
resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD})
resp.raise_for_status()
data = resp.json()["data"]
headers = {"Authorization": f"Bearer {data['access_token']}"}
org = data["user"].get("organization_id")
if not org:
    org = client.get("/api/v1/organizations", headers=headers).json()["data"]["items"][0]["organization_id"]

rooms = client.get("/api/v1/rooms", headers=headers).json()["data"]["items"]
room_id = rooms[0]["room_id"] if rooms else None
print("org =", org, "| room =", room_id)

created = 0
for i in range(4):
    name = f"Room{101 + i}"
    device_id = str(uuid.uuid5(NS, f"{name}:device"))
    resp = client.post(
        "/api/v1/devices",
        headers=headers,
        json={
            "device_id": device_id,
            "name": f"Edge {name}",
            "organization_id": org,
            "room_id": room_id,
            "device_type": "EDGE",
            "platform": "LINUX",
        },
    )
    print(name, device_id, resp.status_code)
    if resp.status_code in (200, 201, 409):
        created += 1

print("EDGE_DEVICES_READY", created)