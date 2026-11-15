"""告警状态机：创建、顺序推进、跳级拒绝与幂等。"""
import uuid

from app import models
from tests.helpers import event_payload, ingest, login

CAMERA_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


def _create_alarm(client, db, device_id):
    event_id = str(uuid.uuid4())
    response = ingest(client, device_id, "EVENT_CREATED", event_payload(event_id, CAMERA_ID))
    assert response.status_code == 202
    db.rollback()
    alarm = db.query(models.Alarm).filter(models.Alarm.event_id == event_id).one()
    assert alarm.alarm_status == "NEW"
    return alarm.alarm_id


def test_alarm_lifecycle_in_order(client, db):
    alarm_id = _create_alarm(client, db, "11111111-1111-4111-8111-111111111111")
    headers = {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}

    assigned = client.post(f"/api/v1/alarms/{alarm_id}/assign", headers=headers)
    assert assigned.status_code == 200
    assert assigned.json()["data"]["alarm_status"] == "ASSIGNED"

    acknowledged = client.post(f"/api/v1/alarms/{alarm_id}/acknowledge", headers=headers)
    assert acknowledged.status_code == 200
    assert acknowledged.json()["data"]["alarm_status"] == "ACKNOWLEDGED"

    in_progress = client.post(f"/api/v1/alarms/{alarm_id}/in_progress", headers=headers)
    assert in_progress.status_code == 200
    assert in_progress.json()["data"]["alarm_status"] == "IN_PROGRESS"

    resolved = client.post(
        f"/api/v1/alarms/{alarm_id}/resolve",
        headers=headers,
        json={"result": "CONFIRMED_FALL", "notes": "已现场确认"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["data"]["alarm_status"] == "RESOLVED"

    db.rollback()
    alarm = db.query(models.Alarm).filter(models.Alarm.alarm_id == alarm_id).one()
    assert alarm.result == "CONFIRMED_FALL"
    actions = [
        row.action
        for row in db.query(models.AlarmAction)
        .filter(models.AlarmAction.alarm_id == alarm_id)
        .order_by(models.AlarmAction.occurred_at)
        .all()
    ]
    assert actions == ["CREATED", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED"]


def test_skip_state_is_rejected(client, db):
    alarm_id = _create_alarm(client, db, "22222222-2222-4222-8222-222222222222")
    headers = {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}

    # NEW -> ACKNOWLEDGED 跳级
    response = client.post(f"/api/v1/alarms/{alarm_id}/acknowledge", headers=headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALARM_INVALID_TRANSITION"


def test_assign_is_idempotent(client, db):
    alarm_id = _create_alarm(client, db, "33333333-3333-4333-8333-333333333333")
    headers = {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}

    first = client.post(f"/api/v1/alarms/{alarm_id}/assign", headers=headers)
    second = client.post(f"/api/v1/alarms/{alarm_id}/assign", headers=headers)
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["data"]["alarm_status"] == "ASSIGNED"

    db.rollback()
    assert (
        db.query(models.AlarmAction)
        .filter(
            models.AlarmAction.alarm_id == alarm_id,
            models.AlarmAction.action == "ASSIGNED",
        )
        .count()
        == 1
    )


def test_invalid_resolve_result_is_422(client, db):
    alarm_id = _create_alarm(client, db, "44444444-4444-4444-8444-444444444444")
    headers = {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}
    client.post(f"/api/v1/alarms/{alarm_id}/assign", headers=headers)
    client.post(f"/api/v1/alarms/{alarm_id}/acknowledge", headers=headers)
    client.post(f"/api/v1/alarms/{alarm_id}/in_progress", headers=headers)

    response = client.post(
        f"/api/v1/alarms/{alarm_id}/resolve",
        headers=headers,
        json={"result": "NOT_A_RESULT"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "COMMON_VALIDATION_FAILED"