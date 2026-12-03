"""实时会话 preview_url 的 camera_id 透传。"""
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


def test_preview_url_includes_camera_id(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    r = client.post(
        f"/api/v1/devices/{device_id}/live-sessions",
        headers=headers,
        json={"camera_id": "cam-2"},
    )
    assert r.status_code == 200, r.text
    preview = r.json()["data"]["preview_url"]
    assert preview.startswith("http://127.0.0.1:9101/live.mjpg?")
    assert "device_id=" in preview
    assert "camera_id=cam-2" in preview


def test_preview_url_omits_camera_id_when_absent(client, db):
    headers = auth(login(client))
    device_id = _online_device(db)
    r = client.post(
        f"/api/v1/devices/{device_id}/live-sessions",
        headers=headers,
        json={},
    )
    assert r.status_code == 200, r.text
    preview = r.json()["data"]["preview_url"]
    assert "camera_id=" not in preview