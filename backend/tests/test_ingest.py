"""设备摄入：首次建号、事件幂等、风险乱序保护。"""
import uuid

from app import models
from tests.helpers import event_payload, heartbeat_payload, ingest, risk_payload

DEVICE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CAMERA_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def test_heartbeat_creates_device(client, db):
    response = ingest(client, DEVICE_ID, "HEARTBEAT", heartbeat_payload())
    assert response.status_code == 202
    assert response.json()["data"]["result"]["effect"] == "heartbeat"

    db.expire_all()
    device = db.get(models.Device, DEVICE_ID)
    assert device is not None
    assert device.device_status == "ONLINE"
    assert device.agent_version == "1.4.0"


def test_event_created_is_idempotent(client, db):
    event_id = str(uuid.uuid4())
    payload = event_payload(event_id, CAMERA_ID)

    first = ingest(client, DEVICE_ID, "EVENT_CREATED", payload)
    second = ingest(client, DEVICE_ID, "EVENT_CREATED", payload)

    assert first.status_code == 202
    assert first.json()["data"]["result"]["effect"] == "event_created+alarm_created"
    assert second.status_code == 202
    assert second.json()["data"]["result"]["effect"] == "deduplicated"

    db.expire_all()
    assert db.query(models.Event).filter(models.Event.event_id == event_id).count() == 1
    # 一事件一告警
    assert db.query(models.Alarm).filter(models.Alarm.event_id == event_id).count() == 1


def test_stale_risk_update_is_dropped(client, db):
    first = ingest(client, DEVICE_ID, "RISK_UPDATE", risk_payload(CAMERA_ID, 2_000))
    second = ingest(client, DEVICE_ID, "RISK_UPDATE", risk_payload(CAMERA_ID, 1_000, risk=0.1))

    assert first.json()["data"]["result"]["effect"] == "risk_update"
    assert second.json()["data"]["result"]["effect"] == "risk_update_stale"

    db.expire_all()
    state = db.get(models.RiskState, DEVICE_ID)
    assert state.risk == 0.9
    assert state.inferred_at == 2_000


def test_device_identity_mismatch_is_rejected(client):
    other_device = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    response = client.post(
        f"/api/v1/ingest/device/{DEVICE_ID}/messages",
        json={
            "protocol_version": "1.0",
            "message_id": str(uuid.uuid4()),
            "message_type": "HEARTBEAT",
            "device_id": other_device,
            "trace_id": str(uuid.uuid4()),
            "published_at": 1,
            "payload": heartbeat_payload(),
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "DEVICE_IDENTITY_MISMATCH"