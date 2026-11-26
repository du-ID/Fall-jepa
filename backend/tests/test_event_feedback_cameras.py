"""事件反馈（feedback）与设备摄像头（cameras）字段。"""
import uuid

from app import models
from tests.helpers import auth, login


def _admin(client):
    return auth(login(client))


def _event(db, event_id):
    event = models.Event(event_id=event_id, device_id="dev-1", risk=0.9, risk_level="CRITICAL")
    db.add(event)
    db.commit()
    return event


def test_event_feedback(client, db):
    event_id = f"ev-{uuid.uuid4().hex[:8]}"
    _event(db, event_id)
    r = client.post(f"/api/v1/events/{event_id}/feedback", headers=_admin(client),
                    json={"result": "CONFIRMED_FALL", "notes": "已确认"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["feedback"]["result"] == "CONFIRMED_FALL"


def test_event_feedback_invalid_result(client, db):
    event_id = f"ev-{uuid.uuid4().hex[:8]}"
    _event(db, event_id)
    r = client.post(f"/api/v1/events/{event_id}/feedback", headers=_admin(client), json={"result": "BOGUS"})
    assert r.status_code == 422


def test_device_cameras_create_and_update(client):
    headers = _admin(client)
    device_id = str(uuid.uuid4())
    payload = {
        "device_id": device_id, "name": "Camera Edge", "device_type": "EDGE",
        "organization_id": "11111111-1111-1111-1111-111111111111",
        "cameras": [{"camera_id": "cam-1", "name": "入口"}],
    }
    r = client.post("/api/v1/devices", headers=headers, json=payload)
    assert r.status_code in (200, 201), r.text
    assert r.json()["data"]["cameras"][0]["camera_id"] == "cam-1"

    r2 = client.patch(f"/api/v1/devices/{device_id}", headers=headers,
                      json={"cameras": [{"camera_id": "cam-2", "name": "走廊"}]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["cameras"][0]["camera_id"] == "cam-2"