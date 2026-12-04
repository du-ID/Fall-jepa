"""多通道独立会话与按通道录像 URL。"""
import uuid

from app import models
from tests.helpers import auth, login

ORG = "11111111-1111-1111-1111-111111111111"


def _online_device(db, edge_base_url="http://127.0.0.1:9101"):
    device_id = str(uuid.uuid4())
    db.add(
        models.Device(
            id=device_id,
            name="Edge Cam",
            device_type="EDGE",
            organization_id=ORG,
            device_status="ONLINE",
            edge_base_url=edge_base_url,
            is_active=True,
        )
    )
    db.commit()
    return device_id


def _create(client, headers, device_id, camera_id=None):
    body = {} if camera_id is None else {"camera_id": camera_id}
    response = client.post(
        f"/api/v1/devices/{device_id}/live-sessions", headers=headers, json=body
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_distinct_cameras_get_independent_sessions(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    first = _create(client, headers, device_id, "cam-a")
    second = _create(client, headers, device_id, "cam-b")
    assert first["session_id"] != second["session_id"]
    assert first["camera_id"] == "cam-a"
    assert second["camera_id"] == "cam-b"
    assert "camera_id=cam-a" in first["preview_url"]
    assert "camera_id=cam-b" in second["preview_url"]


def test_same_camera_reuses_session(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    first = _create(client, headers, device_id, "cam-a")
    second = _create(client, headers, device_id, "cam-a")
    assert first["session_id"] == second["session_id"]
    assert second["camera_id"] == "cam-a"


def test_unspecified_camera_not_merged_with_channel(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    generic = _create(client, headers, device_id)
    channel = _create(client, headers, device_id, "cam-a")
    assert generic["session_id"] != channel["session_id"]
    assert generic["camera_id"] is None
    assert "camera_id=" not in generic["preview_url"]


def test_recording_url_includes_camera_suffix(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    data = _create(client, headers, device_id, "cam-b")
    session = db.query(models.LiveSession).filter_by(session_id=data["session_id"]).one()
    session.recording_status = "READY"
    db.commit()
    response = client.get(f"/api/v1/live-sessions/{data['session_id']}", headers=headers)
    assert response.status_code == 200, response.text
    url = response.json()["data"]["recording_url"]
    assert url is not None
    assert "__cam-b.mjpg" in url