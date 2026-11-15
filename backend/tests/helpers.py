"""测试公共工具：登录、消息信封与摄入调用。"""
import time
import uuid


def login(client, username="admin", password="Admin@12345"):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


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


def ingest(client, device_id, message_type, payload):
    response = client.post(
        f"/api/v1/ingest/device/{device_id}/messages",
        json=envelope(device_id, message_type, payload),
    )
    return response


def heartbeat_payload():
    return {"agent_version": "1.4.0", "device_type": "EDGE", "platform": "LINUX"}


def event_payload(event_id, camera_id, risk=0.95, risk_level="CRITICAL", created_at=None):
    return {
        "event_id": event_id,
        "camera_id": camera_id,
        "risk": risk,
        "risk_level": risk_level,
        "model_version": "1.3.0",
        "created_at": created_at or int(time.time() * 1000),
        "video_expected": True,
    }


def risk_payload(camera_id, inferred_at, risk=0.9, risk_level="CRITICAL"):
    return {
        "camera_id": camera_id,
        "risk": risk,
        "risk_level": risk_level,
        "model_version": "1.3.0",
        "inferred_at": inferred_at,
    }