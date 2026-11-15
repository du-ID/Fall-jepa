"""MQTT 下行端到端验证：命令与 OTA 是否能被设备侧订阅收到。

在临时容器内执行（与 falljepa-downlink-e2e / mosquitto-e2e 同网络）：
    docker run --rm --network falljepa-local_default \
      -v <repo>/deploy/verify-mqtt-downlink.py:/app/verify-mqtt-downlink.py:ro \
      falljepa-cloud:1.0.0 python /app/verify-mqtt-downlink.py
"""
import json
import time
import uuid

import httpx
import paho.mqtt.client as mqtt

BASE = "http://falljepa-downlink-e2e:8000"
MQTT_HOST = "mosquitto-e2e"
MQTT_PORT = 1883
ADMIN_PASSWORD = "Admin@12345"
DEVICE = "44444444-aaaa-4bbb-8ccc-444444444444"
CAMERA = "55555555-bbbb-4ccc-8ddd-555555555555"


def envelope(device_id, message_type, payload):
    return {
        "protocol_version": "1.0",
        "message_id": str(uuid.uuid4()),
        "message_type": message_type,
        "device_id": device_id,
        "trace_id": str(uuid.uuid4()),
        "published_at": int(time.time() * 1000),
        "payload": payload,
    }


def wait_for(messages, suffix, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        for topic, payload in messages:
            if topic.endswith(suffix):
                return topic, payload
        time.sleep(0.2)
    raise AssertionError(f"未在 {timeout}s 内收到 {suffix} 消息：{messages}")


def main():
    client = httpx.Client(base_url=BASE, timeout=15)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": ADMIN_PASSWORD},
    )
    login.raise_for_status()
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 设备上线（REST 摄入，MQTT 下行只需要设备存在）
    heartbeat = client.post(
        f"/api/v1/ingest/device/{DEVICE}/messages",
        json=envelope(DEVICE, "HEARTBEAT", {"agent_version": "1.4.0"}),
    )
    print("heartbeat=", heartbeat.status_code)

    messages = []

    def on_message(client_, userdata, message):
        messages.append((message.topic, json.loads(message.payload)))

    mqtt_client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"downlink-{uuid.uuid4().hex[:8]}",
    )
    mqtt_client.on_message = on_message
    mqtt_client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    mqtt_client.loop_start()
    mqtt_client.subscribe(
        [
            (f"falljepa/v1/device/{DEVICE}/command", 1),
            (f"falljepa/v1/device/{DEVICE}/ota", 1),
        ],
        qos=1,
    )
    time.sleep(1.0)

    # 命令下行
    command = client.post(
        f"/api/v1/devices/{DEVICE}/commands",
        headers=headers,
        json={"command_type": "PING"},
    )
    command.raise_for_status()
    command_data = command.json()["data"]
    print("command_status=", command_data["status"])
    command_id = command_data["command_id"]

    topic, message = wait_for(messages, "/command")
    print("command_topic=", topic)
    print("command_type=", message["message_type"])
    assert message["message_type"] == "COMMAND"
    assert message["device_id"] == DEVICE
    assert message["payload"]["command_id"] == command_id
    assert message["payload"]["command_type"] == "PING"

    # OTA 下行
    model = client.post(
        "/api/v1/models",
        headers=headers,
        json={
            "model_version": "1.2.3",
            "artifact_url": "https://example.com/model.zip",
            "sha256": "a" * 64,
            "size_bytes": 1024,
        },
    )
    model.raise_for_status()
    model_id = model.json()["data"]["model_id"]

    deployment = client.post(
        f"/api/v1/models/{model_id}/deploy",
        headers=headers,
        json={"device_ids": [DEVICE], "canary_percent": 100},
    )
    deployment.raise_for_status()
    print("deployment_status=", deployment.json()["data"]["status"])

    topic, message = wait_for(messages, "/ota")
    print("ota_topic=", topic)
    print("ota_type=", message["message_type"])
    assert message["message_type"] == "MODEL_UPDATE"
    assert message["device_id"] == DEVICE
    assert message["payload"]["model_version"] == "1.2.3"
    assert message["payload"]["deployment_id"]

    mqtt_client.loop_stop()
    mqtt_client.disconnect()
    print("DOWNLINK_E2E_OK")


if __name__ == "__main__":
    main()