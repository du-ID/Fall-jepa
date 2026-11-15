"""MQTT 下行：命令/OTA 发布内容与状态标记。"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app import mqtt_downlink, models
from app.config import settings
from tests.helpers import login


def _capture(monkeypatch, ok=True):
    calls = []

    def fake_publish(topic, payload):
        calls.append((topic, payload))
        return ok

    monkeypatch.setattr(mqtt_downlink.mqtt_consumer, "publish_json", fake_publish)
    return calls


def test_publish_command_payload(monkeypatch):
    calls = _capture(monkeypatch, True)
    now = datetime.now(timezone.utc)
    command = SimpleNamespace(
        device_id="dev-1",
        command_id="cmd-1",
        command_type="PING",
        parameters={"x": 1},
        issued_at=now,
        expires_at=now + timedelta(minutes=5),
    )

    assert mqtt_downlink.publish_command(command) is True

    topic, payload = calls[0]
    assert topic == "falljepa/v1/device/dev-1/command"
    assert payload["message_type"] == "COMMAND"
    assert payload["device_id"] == "dev-1"
    assert payload["payload"]["command_id"] == "cmd-1"
    assert payload["payload"]["parameters"] == {"x": 1}
    assert payload["payload"]["issued_at"] == int(now.timestamp() * 1000)


def test_publish_ota_marks_sent(monkeypatch):
    calls = _capture(monkeypatch, True)
    now = datetime.now(timezone.utc)
    deployment = SimpleNamespace(
        deployment_id="dep-1",
        created_at=now,
        expires_at=now + timedelta(minutes=30),
    )
    model = SimpleNamespace(
        model_id="model-1",
        model_version="9.9.9",
        artifact_url="https://example.com/model.zip",
        sha256="a" * 64,
        size_bytes=1024,
        min_edge_version=None,
    )
    tasks = [
        SimpleNamespace(device_id="dev-1", status="PENDING"),
        SimpleNamespace(device_id="dev-2", status="PENDING"),
    ]

    assert mqtt_downlink.publish_ota(deployment, model, tasks) == 2
    assert [task.status for task in tasks] == ["SENT", "SENT"]
    assert calls[0][0] == "falljepa/v1/device/dev-1/ota"
    assert calls[0][1]["message_type"] == "MODEL_UPDATE"
    assert calls[0][1]["payload"]["deployment_id"] == "dep-1"


def _online_device(db, device_id):
    db.add(
        models.Device(
            id=device_id,
            name=f"下发测试-{device_id}",
            organization_id=settings.bootstrap_organization_id,
            device_status="ONLINE",
        )
    )
    db.commit()


def test_command_dispatch_marks_sent(client, db, monkeypatch):
    headers = {"Authorization": f"Bearer {login(client)}"}
    monkeypatch.setattr(
        "app.routers.commands.publish_command", lambda command: True
    )
    _online_device(db, "device-downlink-1")

    response = client.post(
        "/api/v1/devices/device-downlink-1/commands",
        headers=headers,
        json={"command_type": "PING"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["data"]["status"] == "SENT"


def test_command_dispatch_keeps_pending_when_mqtt_off(client, db, monkeypatch):
    headers = {"Authorization": f"Bearer {login(client)}"}
    monkeypatch.setattr(
        "app.routers.commands.publish_command", lambda command: False
    )
    _online_device(db, "device-downlink-2")

    response = client.post(
        "/api/v1/devices/device-downlink-2/commands",
        headers=headers,
        json={"command_type": "PING"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["data"]["status"] == "PENDING"