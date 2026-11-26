"""MQTT 上行端到端验证：模拟 Edge 发 HEARTBEAT/DEVICE_STATUS/TELEMETRY，验证设备变 ONLINE。

在容器内运行（后端已装 paho-mqtt，与 broker 同网络）：

    docker cp /opt/falljepa/verify-edge-mqtt.py falljepa-cloud:/app/verify-edge-mqtt.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/verify-edge-mqtt.py
"""
import json
import os
import time
import uuid

import httpx
import paho.mqtt.client as mqtt

BASE = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:8000")
PASSWORD = os.environ["BOOTSTRAP_ADMIN_PASSWORD"]
MQTT_HOST = os.environ.get("MQTT_HOST", "mqtt")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
NOW = int(time.time() * 1000)

http = httpx.Client(base_url=BASE, timeout=15)
resp = http.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD})
resp.raise_for_status()
data = resp.json()["data"]
headers = {"Authorization": f"Bearer {data['access_token']}"}
org = data["user"].get("organization_id")
if not org:
    org = http.get("/api/v1/organizations", headers=headers).json()["data"]["items"][0]["organization_id"]

device_id = str(uuid.uuid4())
resp = http.post("/api/v1/devices", headers=headers, json={
    "device_id": device_id, "name": "MQTT Edge 验证",
    "organization_id": org, "device_type": "EDGE", "platform": "WINDOWS",
})
print("创建设备 HTTP", resp.status_code)
if resp.status_code not in (200, 201, 409):
    print(resp.text[:300]); raise SystemExit(1)


def envelope(message_type, payload):
    return {
        "protocol_version": "1.0", "message_id": str(uuid.uuid4()),
        "message_type": message_type, "device_id": device_id,
        "trace_id": str(uuid.uuid4()), "published_at": NOW, "payload": payload,
    }


client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                     client_id=f"verify-edge-{uuid.uuid4().hex[:6]}", protocol=mqtt.MQTTv311)
client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
client.loop_start()
time.sleep(0.5)

prefix = f"falljepa/v1/device/{device_id}"
client.publish(f"{prefix}/heartbeat", json.dumps(envelope("HEARTBEAT", {
    "agent_version": "1.1.0", "model_version": "1.0.0", "device_type": "EDGE", "platform": "WINDOWS"})), qos=1)
client.publish(f"{prefix}/status", json.dumps(envelope("DEVICE_STATUS", {
    "device_status": "ONLINE", "reported_at": NOW})), qos=1)
client.publish(f"{prefix}/telemetry", json.dumps(envelope("TELEMETRY", {
    "fps": 8.0, "cpu_percent": 12.5, "memory_percent": 40.0,
    "agent_version": "1.1.0", "model_version": "1.0.0", "inferred_at": NOW})), qos=1)
client.publish(f"{prefix}/risk", json.dumps(envelope("RISK_UPDATE", {
    "camera_id": device_id, "risk": 0.82, "risk_level": "WARNING",
    "model_version": "1.0.0", "inferred_at": NOW})), qos=1)

time.sleep(2)
client.loop_stop()
client.disconnect()

detail = http.get(f"/api/v1/devices/{device_id}", headers=headers).json()["data"]
print("device_status =", detail.get("device_status"))
print("cpu_percent   =", detail.get("cpu_percent"))
print("risk          =", detail.get("risk"), detail.get("risk_level"))
ok = detail.get("device_status") == "ONLINE"
print("EDGE_MQTT_E2E_OK" if ok else "EDGE_MQTT_E2E_FAIL")
raise SystemExit(0 if ok else 1)