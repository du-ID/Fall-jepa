"""MQTT 上行解析与落库：Topic 校验、身份校验、幂等。"""
import json
import time
import uuid

from app import models
from app.mqtt_consumer import parse_topic, process_mqtt_message

DEVICE_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CAMERA_ID = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"


def _envelope(message_type, payload):
    return {
        "protocol_version": "1.0",
        "message_id": str(uuid.uuid4()),
        "message_type": message_type,
        "device_id": DEVICE_ID,
        "trace_id": str(uuid.uuid4()),
        "published_at": int(time.time() * 1000),
        "payload": payload,
    }


def test_parse_topic():
    assert parse_topic(f"falljepa/v1/device/{DEVICE_ID}/event") == (DEVICE_ID, "event")
    assert parse_topic(f"falljepa/v1/device/{DEVICE_ID}/command/result") == (
        DEVICE_ID,
        "command/result",
    )
    assert parse_topic(f"falljepa/v1/device/{DEVICE_ID}/ota/result") == (
        DEVICE_ID,
        "ota/result",
    )
    assert parse_topic("falljepa/v1/device/x/unknown") is None
    assert parse_topic("other/topic") is None


def test_heartbeat_over_mqtt(client, db):
    payload = _envelope("HEARTBEAT", {"agent_version": "1.4.0"})
    result = process_mqtt_message(
        db, f"falljepa/v1/device/{DEVICE_ID}/heartbeat", json.dumps(payload)
    )
    assert result["handled"] is True

    db.rollback()
    device = db.get(models.Device, DEVICE_ID)
    assert device is not None
    assert device.device_status == "ONLINE"


def test_device_identity_mismatch(client, db):
    payload = _envelope("HEARTBEAT", {})
    payload["device_id"] = "cccccccc-dddd-4eee-8fff-000000000000"
    result = process_mqtt_message(
        db, f"falljepa/v1/device/{DEVICE_ID}/heartbeat", json.dumps(payload)
    )
    assert result == {"handled": False, "reason": "device_identity_mismatch"}


def test_invalid_json(client, db):
    result = process_mqtt_message(
        db, f"falljepa/v1/device/{DEVICE_ID}/heartbeat", b"not-json"
    )
    assert result == {"handled": False, "reason": "invalid_json"}


def test_event_is_idempotent_over_mqtt(client, db):
    event_id = str(uuid.uuid4())
    payload = _envelope(
        "EVENT_CREATED",
        {
            "event_id": event_id,
            "camera_id": CAMERA_ID,
            "risk": 0.95,
            "risk_level": "CRITICAL",
            "model_version": "1.3.0",
            "created_at": int(time.time() * 1000),
        },
    )
    topic = f"falljepa/v1/device/{DEVICE_ID}/event"
    first = process_mqtt_message(db, topic, json.dumps(payload))
    second = process_mqtt_message(db, topic, json.dumps(payload))

    assert first["handled"] is True
    assert first["result"]["effect"] == "event_created+alarm_created"
    assert second["handled"] is True
    assert second["result"]["effect"] == "deduplicated"

    db.rollback()
    assert db.query(models.Event).filter(models.Event.event_id == event_id).count() == 1