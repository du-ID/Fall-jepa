"""持续 N 秒高风险：规则字段、无事件告警与冷却抑制。"""
import time
import uuid

from app import models
from app.config import settings
from tests.helpers import event_payload, heartbeat_payload, ingest, login, risk_payload

DEVICE = "66666666-aaaa-4bbb-8ccc-666666666666"
CAMERA = "77777777-bbbb-4ccc-8ddd-777777777777"


def _seed_rule(db, sustained_seconds=20):
    org = settings.bootstrap_organization_id
    # 移除 seed 的默认规则，避免 match_rule 选到更具体的默认规则
    db.query(models.AlarmRule).filter(
        models.AlarmRule.organization_id == org
    ).delete()
    db.add(
        models.AlarmRule(
            organization_id=org,
            name="持续风险规则",
            risk_level="CRITICAL",
            min_risk=0.8,
            cooldown_seconds=60,
            sustained_seconds=sustained_seconds,
            status="ACTIVE",
        )
    )
    db.commit()


def test_sustained_risk_creates_eventless_alarm(client, db):
    _seed_rule(db, sustained_seconds=20)
    assert ingest(client, DEVICE, "HEARTBEAT", heartbeat_payload()).status_code == 202

    now_ms = int(time.time() * 1000)
    first = ingest(
        client, DEVICE, "RISK_UPDATE", risk_payload(CAMERA, now_ms - 20_000, 0.9)
    )
    second = ingest(
        client, DEVICE, "RISK_UPDATE", risk_payload(CAMERA, now_ms - 10_000, 0.9)
    )
    third = ingest(client, DEVICE, "RISK_UPDATE", risk_payload(CAMERA, now_ms, 0.9))

    assert first.json()["data"]["result"]["effect"] == "risk_update"
    assert second.json()["data"]["result"]["effect"] == "risk_update"
    assert (
        third.json()["data"]["result"]["effect"]
        == "risk_update+sustained_alarm_created"
    )

    db.rollback()
    alarms = (
        db.query(models.Alarm)
        .filter(
            models.Alarm.device_id == DEVICE,
            models.Alarm.trigger_type == "SUSTAINED_RISK",
        )
        .all()
    )
    assert len(alarms) == 1
    alarm = alarms[0]
    assert alarm.event_id is None
    assert alarm.camera_id == CAMERA
    assert alarm.risk >= 0.8

    # 冷却窗口内重复持续风险不重复建单
    fourth = ingest(
        client, DEVICE, "RISK_UPDATE", risk_payload(CAMERA, now_ms + 1_000, 0.9)
    )
    assert fourth.json()["data"]["result"]["effect"] == "risk_update"

    db.rollback()
    assert (
        db.query(models.Alarm)
        .filter(
            models.Alarm.device_id == DEVICE,
            models.Alarm.trigger_type == "SUSTAINED_RISK",
        )
        .count()
        == 1
    )


def test_alarm_rule_accepts_sustained_seconds(client):
    headers = {"Authorization": f"Bearer {login(client)}"}
    response = client.post(
        "/api/v1/alarm-rules",
        headers=headers,
        json={
            "name": "持续 30 秒规则",
            "organization_id": settings.bootstrap_organization_id,
            "risk_level": "CRITICAL",
            "min_risk": 0.8,
            "sustained_seconds": 30,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["sustained_seconds"] == 30