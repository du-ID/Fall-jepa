"""接入码端到端验证：机构管理员签发 EDGE 接入码 -> 公开兑换 -> 设备落库。

在容器内运行：
    docker cp /opt/falljepa/verify-enrollment.py falljepa-cloud:/app/verify-enrollment.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-enrollment.py
"""
import uuid

import httpx

BASE = "http://127.0.0.1:8000"
client = httpx.Client(base_url=BASE, timeout=15)

resp = client.post("/api/v1/auth/login", json={"username": "orgadmin", "password": "Demo@12345"})
resp.raise_for_status()
data = resp.json()["data"]
headers = {"Authorization": f"Bearer {data['access_token']}"}
print("机构管理员登录 OK, org =", data["user"].get("organization_id"))

name = f"接入验证-{uuid.uuid4().hex[:6]}"
resp = client.post("/api/v1/enrollments", headers=headers,
                   json={"target": "EDGE", "name": name, "expires_in": 600})
assert resp.status_code == 201, resp.text
created = resp.json()["data"]
enrollment_id = created["enrollment_id"]
code = created["enrollment_code"]
print("签发 OK:", enrollment_id, "| status =", created["status"], "| code 前缀 =", code[:8])

resp = client.post("/api/v1/enrollments/redeem", json={"target": "EDGE", "enrollment_code": code})
assert resp.status_code == 200, resp.text
device_id = resp.json()["data"]["device_id"]
print("兑换 OK: device_id =", device_id)

detail = client.get(f"/api/v1/enrollments/{enrollment_id}", headers=headers).json()["data"]
devices = client.get("/api/v1/devices", headers=headers, params={"page_size": 100}).json()["data"]["items"]
exists = any(item["device_id"] == device_id for item in devices)
print("详情 status =", detail["status"], "| 设备在列表 =", exists)

passed = detail["status"] == "REDEEMED" and exists
print("ENROLLMENT_E2E_OK" if passed else "ENROLLMENT_E2E_FAIL")
raise SystemExit(0 if passed else 1)