"""华为 Push Kit 回执：按 data.notification_id 关联、状态映射与幂等。"""
from datetime import datetime, timezone

from app import models
from app.config import settings


def _seed_notification(db, notification_id, delivery_status="ACCEPTED", provider_id="req-1"):
    now = datetime.now(timezone.utc)
    admin = db.query(models.User).filter(models.User.username == "admin").one()
    token = models.PushToken(
        token_id=f"token-{notification_id}",
        user_id=admin.user_id,
        token=f"hw-token-{notification_id}",
        platform="ANDROID",
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    db.add(token)
    db.add(
        models.Notification(
            notification_id=notification_id,
            organization_id=admin.organization_id,
            user_id=admin.user_id,
            notification_type="ALARM_CREATED",
            severity="CRITICAL",
            title="告警",
            body="房间 301 跌倒",
            dedupe_key=f"dedupe-{notification_id}",
            channel="PUSH",
            delivery_status=delivery_status,
            provider_message_id=provider_id,
            created_at=now,
            updated_at=now,
        )
    )
    db.add(
        models.NotificationDelivery(
            delivery_id=f"delivery-{notification_id}",
            notification_id=notification_id,
            token_id=token.token_id,
            status=delivery_status,
            provider_message_id=provider_id,
            attempts=1,
            created_at=now,
            updated_at=now,
        )
    )
    db.commit()



def test_huawei_receipt_marks_delivered(client, db):
    _seed_notification(db, "notif-hw-1")

    response = client.post(
        f"/api/v1/push/huawei/receipts?token={settings.push_secret}",
        json={"statuses": [{"status": 0, "msgId": "msg-1", "data": '{"notification_id": "notif-hw-1"}'}]},
    )
    assert response.status_code == 200
    assert response.json()["data"]["updated"] == 1

    db.rollback()
    notification = db.get(models.Notification, "notif-hw-1")
    delivery = db.get(models.NotificationDelivery, "delivery-notif-hw-1")
    assert notification.delivery_status == "DELIVERED"
    assert delivery.status == "DELIVERED"


def test_huawei_receipt_is_idempotent(client, db):
    _seed_notification(db, "notif-hw-2")
    body = {"statuses": [{"status": 0, "data": '{"notification_id": "notif-hw-2"}'}]}

    first = client.post(
        f"/api/v1/push/huawei/receipts?token={settings.push_secret}", json=body
    )
    second = client.post(
        f"/api/v1/push/huawei/receipts?token={settings.push_secret}", json=body
    )
    assert first.status_code == 200
    assert second.status_code == 200

    db.rollback()
    assert db.get(models.Notification, "notif-hw-2").delivery_status == "DELIVERED"


def test_huawei_receipt_failure_status(client, db):
    _seed_notification(db, "notif-hw-3")

    response = client.post(
        f"/api/v1/push/huawei/receipts?token={settings.push_secret}",
        json={"statuses": [{"status": 2, "data": '{"notification_id": "notif-hw-3"}'}]},
    )
    assert response.status_code == 200

    db.rollback()
    delivery = db.get(models.NotificationDelivery, "delivery-notif-hw-3")
    assert delivery.status == "FAILED"
    assert "2" in (delivery.error or "")


def test_huawei_receipt_falls_back_to_msg_id(client, db):
    _seed_notification(db, "notif-hw-4", provider_id="req-hw-4")

    response = client.post(
        "/api/v1/push/huawei/receipts",
        headers={"X-Push-Secret": settings.push_secret},
        json={"statuses": [{"status": 0, "msgId": "req-hw-4"}]},
    )
    assert response.status_code == 200
    assert response.json()["data"]["updated"] == 1

    db.rollback()
    assert db.get(models.Notification, "notif-hw-4").delivery_status == "DELIVERED"


def test_huawei_receipt_requires_secret(client):
    response = client.post(
        "/api/v1/push/huawei/receipts",
        json={"statuses": [{"status": 0}]},
    )
    assert response.status_code == 403