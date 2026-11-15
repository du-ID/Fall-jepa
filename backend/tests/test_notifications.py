"""通知 Outbox：物化、无 Token 降级、投递聚合与回执幂等。"""
import uuid

import pytest

from app import models, notification_service
from app.config import settings
from tests.helpers import event_payload, ingest, login

CAMERA_ID = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"


def _admin_headers(client):
    return {"Authorization": f"Bearer {login(client)}"}


def _create_event(client, device_id):
    event_id = str(uuid.uuid4())
    response = ingest(client, device_id, "EVENT_CREATED", event_payload(event_id, CAMERA_ID))
    assert response.status_code == 202
    return event_id


def _admin_notifications(db, event_id):
    admin = db.query(models.User).filter(models.User.username == "admin").one()
    return (
        db.query(models.Notification)
        .filter(
            models.Notification.user_id == admin.user_id,
            models.Notification.event_id == event_id,
        )
        .all()
    )


def test_notification_created_with_alarm(client, db):
    event_id = _create_event(client, "55555555-5555-4555-8555-555555555555")
    db.expire_all()
    rows = _admin_notifications(db, event_id)
    assert len(rows) == 1
    assert rows[0].delivery_status == "PENDING"
    assert rows[0].notification_type == "ALARM_CREATED"


def test_without_push_token_is_skipped(client, db):
    event_id = _create_event(client, "66666666-6666-4666-8666-666666666666")
    notification_service._dispatch_once()

    db.expire_all()
    row = _admin_notifications(db, event_id)[0]
    assert row.delivery_status == "SKIPPED"
    assert "未绑定推送 Token" in (row.error or "")


def test_push_accepted_then_delivered(client, db, monkeypatch):
    headers = _admin_headers(client)
    token_response = client.post(
        "/api/v1/push-tokens",
        headers=headers,
        json={"token": "verify-token-0001", "platform": "ANDROID"},
    )
    assert token_response.status_code == 201

    monkeypatch.setattr(
        notification_service.push_provider,
        "send_push",
        lambda **kwargs: "provider-msg-0001",
    )

    event_id = _create_event(client, "77777777-7777-4777-8777-777777777777")
    assert notification_service._dispatch_once() >= 1

    db.expire_all()
    row = _admin_notifications(db, event_id)[0]
    assert row.delivery_status == "ACCEPTED"
    assert row.provider_message_id == "provider-msg-0001"

    delivered = client.post(
        "/api/v1/push/receipts",
        headers={"X-Push-Secret": settings.push_secret},
        json={"provider_message_id": "provider-msg-0001", "status": "DELIVERED"},
    )
    assert delivered.status_code == 200
    assert delivered.json()["data"]["delivery_status"] == "DELIVERED"

    # 重复回执幂等，状态不倒退
    repeat = client.post(
        "/api/v1/push/receipts",
        headers={"X-Push-Secret": settings.push_secret},
        json={"provider_message_id": "provider-msg-0001", "status": "DELIVERED"},
    )
    assert repeat.status_code == 200
    assert repeat.json()["data"]["delivery_status"] == "DELIVERED"


def test_receipt_requires_push_secret(client):
    response = client.post(
        "/api/v1/push/receipts",
        headers={"X-Push-Secret": "wrong-secret"},
        json={"provider_message_id": "unknown", "status": "DELIVERED"},
    )
    assert response.status_code == 403


def test_muted_type_degrades_to_inapp(client, db):
    headers = _admin_headers(client)
    preference = client.put(
        "/api/v1/notification-preferences",
        headers=headers,
        json={"muted_types": ["ALARM_CREATED"]},
    )
    assert preference.status_code == 200

    event_id = _create_event(client, "88888888-8888-4888-8888-888888888888")
    notification_service._dispatch_once()

    db.expire_all()
    row = _admin_notifications(db, event_id)[0]
    assert row.delivery_status == "SKIPPED"
    assert "已静音该类型" in (row.error or "")