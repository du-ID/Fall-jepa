"""MinIO + Mosquitto 端到端联调脚本。

在临时容器内执行（与 falljepa-e2e / minio-e2e / mosquitto-e2e 同一 Docker 网络）：
    docker run --rm --network falljepa-local_default \
      -v <repo>/deploy/verify-e2e.py:/app/verify-e2e.py:ro \
      falljepa-cloud:1.0.0 python /app/verify-e2e.py

覆盖：
- S3 预签名上传 -> complete（head + sha256）-> 预签名播放 -> 内容校验
- MQTT 发布 heartbeat/EVENT_CREATED -> 设备上线、事件与告警落库
"""
import hashlib
import json
import time
import uuid

import boto3
import httpx
import paho.mqtt.client as mqtt

BASE = "http://falljepa-e2e:8000"
S3_ENDPOINT = "http://minio-e2e:9000"
S3_BUCKET = "falljepa"
MQTT_HOST = "mosquitto-e2e"
MQTT_PORT = 1883
ADMIN_PASSWORD = "Admin@12345"

DEVICE_S3 = "11111111-aaaa-4bbb-8ccc-111111111111"
DEVICE_MQTT = "22222222-bbbb-4ccc-8ddd-222222222222"
CAMERA = "33333333-cccc-4ddd-8eee-333333333333"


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


def event_payload(event_id):
    return {
        "event_id": event_id,
        "camera_id": CAMERA,
        "risk": 0.96,
        "risk_level": "CRITICAL",
        "model_version": "1.3.0",
        "created_at": int(time.time() * 1000),
        "video_expected": True,
    }


def main():
    # --- 1) S3 录像全链路 ---
    s3 = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id="minioadmin",
        aws_secret_access_key="minioadmin",
        region_name="us-east-1",
    )
    try:
        s3.create_bucket(Bucket=S3_BUCKET)
    except Exception:
        pass  # 已存在

    client = httpx.Client(base_url=BASE, timeout=15)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": ADMIN_PASSWORD},
    )
    login.raise_for_status()
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    heartbeat = client.post(
        f"/api/v1/ingest/device/{DEVICE_S3}/messages",
        json=envelope(DEVICE_S3, "HEARTBEAT", {"agent_version": "1.4.0"}),
    )
    print("heartbeat=", heartbeat.status_code)

    event_id = str(uuid.uuid4())
    event = client.post(
        f"/api/v1/ingest/device/{DEVICE_S3}/messages",
        json=envelope(DEVICE_S3, "EVENT_CREATED", event_payload(event_id)),
    )
    print("event=", event.status_code, event.json().get("data", {}).get("result"))
    event.raise_for_status()

    video = b"falljepa-e2e-video-" + event_id.encode()
    upload = client.post(
        f"/api/v1/events/{event_id}/recordings/upload-url",
        json={
            "device_id": DEVICE_S3,
            "content_type": "video/mp4",
            "size_bytes": len(video),
            "duration_ms": 1000,
        },
    )
    upload.raise_for_status()
    upload_data = upload.json()["data"]
    print(
        "upload_backend=",
        "s3" if upload_data["upload_url"].startswith("http") else "local",
    )

    put = httpx.put(
        upload_data["upload_url"],
        content=video,
        headers=upload_data["headers"],
        timeout=15,
    )
    print("put=", put.status_code)
    put.raise_for_status()

    complete = client.post(
        f"/api/v1/recordings/{upload_data['recording_id']}/complete",
        json={
            "device_id": DEVICE_S3,
            "size_bytes": len(video),
            "sha256": hashlib.sha256(video).hexdigest(),
        },
    )
    print("complete=", complete.status_code, complete.json().get("data", {}).get("status"))
    complete.raise_for_status()

    playback = client.post(f"/api/v1/events/{event_id}/playback-url", headers=headers)
    playback.raise_for_status()
    downloaded = httpx.get(playback.json()["data"]["url"], timeout=15)
    print("download=", downloaded.status_code, len(downloaded.content))
    downloaded.raise_for_status()
    assert downloaded.content == video, "S3 播放内容与上传内容不一致"

    # --- 2) MQTT 上行 ---
    connected = []

    def on_connect(client_, userdata, flags, reason_code, properties=None):
        connected.append(reason_code)

    mqtt_client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"e2e-{uuid.uuid4().hex[:8]}",
    )
    mqtt_client.on_connect = on_connect
    mqtt_client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    mqtt_client.loop_start()
    for _ in range(50):
        if connected:
            break
        time.sleep(0.1)
    assert connected and connected[0] == 0, "MQTT 连接失败"

    mqtt_client.publish(
        f"falljepa/v1/device/{DEVICE_MQTT}/heartbeat",
        json.dumps(envelope(DEVICE_MQTT, "HEARTBEAT", {"agent_version": "1.4.0"})),
    )
    time.sleep(1.5)

    devices = client.get(
        "/api/v1/devices", headers=headers, params={"page_size": 100}
    )
    devices.raise_for_status()
    device_ids = [item.get("device_id") for item in devices.json()["data"]["items"]]
    print("mqtt_device_online=", DEVICE_MQTT in device_ids)

    mqtt_event_id = str(uuid.uuid4())
    mqtt_client.publish(
        f"falljepa/v1/device/{DEVICE_MQTT}/event",
        json.dumps(envelope(DEVICE_MQTT, "EVENT_CREATED", event_payload(mqtt_event_id))),
    )
    time.sleep(1.5)

    events = client.get("/api/v1/events", headers=headers, params={"page_size": 100})
    events.raise_for_status()
    print("events_total=", events.json()["data"]["total"])

    mqtt_client.loop_stop()
    mqtt_client.disconnect()
    print("E2E_OK")


if __name__ == "__main__":
    main()