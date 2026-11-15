"""多级升级与暂时无法处理。"""
import uuid
from datetime import datetime, timedelta, timezone

from app import models
from app.alarm_rules_service import sweep_escalations
from app.config import settings
from tests.helpers import login


def _seed_alarm(db, created_at, organization_id=None):
    alarm = models.Alarm(
        alarm_id=str(uuid.uuid4()),
        event_id=str(uuid.uuid4()),
        device_id="device-escalation",
        organization_id=organization_id or settings.bootstrap_organization_id,
        alarm_status="NEW",
        risk=0.95,
        risk_level="CRITICAL",
        created_at=created_at,
    )
    db.add(alarm)
    db.commit()
    return alarm.alarm_id


def _seed_rule(db, levels, organization_id=None):
    organization_id = organization_id or settings.bootstrap_organization_id
    (
        db.query(models.AlarmRule)
        .filter(models.AlarmRule.organization_id == organization_id)
        .delete()
    )
    rule = models.AlarmRule(
        organization_id=organization_id,
        name=f"rule-{uuid.uuid4().hex[:8]}",
        risk_level="CRITICAL",
        min_risk=0.0,
        cooldown_seconds=0,
        status="ACTIVE",
        escalation_levels=levels,
    )
    db.add(rule)
    db.commit()
    return rule.rule_id


def test_multi_level_escalation(client, db):
    now = datetime.now(timezone.utc)
    _seed_rule(
        db,
        [
            {"after_seconds": 60, "target_role": "ORGANIZATION_ADMIN"},
            {"after_seconds": 120, "target_role": "SYSTEM_ADMIN"},
        ],
    )
    alarm_id = _seed_alarm(db, now - timedelta(minutes=10))

    first = sweep_escalations(db, now)
    second = sweep_escalations(db, now)
    third = sweep_escalations(db, now)

    assert len(first) == 1
    assert len(second) == 1
    assert third == []

    db.rollback()
    actions = (
        db.query(models.AlarmAction)
        .filter(
            models.AlarmAction.alarm_id == alarm_id,
            models.AlarmAction.action == "ESCALATED",
        )
        .order_by(models.AlarmAction.occurred_at)
        .all()
    )
    assert len(actions) == 2
    assert "level=1" in actions[0].detail
    assert "level=2" in actions[1].detail


def test_defer_suspends_escalation_then_resume(client, db):
    now = datetime.now(timezone.utc)
    _seed_rule(db, [{"after_seconds": 0, "target_role": "ORGANIZATION_ADMIN"}])
    alarm_id = _seed_alarm(db, now)

    headers = {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}
    deferred = client.post(
        f"/api/v1/alarms/{alarm_id}/defer",
        headers=headers,
        json={"reason": "现场无人，稍后处理"},
    )
    assert deferred.status_code == 200, deferred.text
    assert deferred.json()["data"]["defer_reason"] == "现场无人，稍后处理"

    db.rollback()
    assert sweep_escalations(db, now) == []

    resumed = client.post(f"/api/v1/alarms/{alarm_id}/resume", headers=headers)
    assert resumed.status_code == 200, resumed.text

    db.rollback()
    assert len(sweep_escalations(db, now)) == 1


def test_alarm_rule_accepts_escalation_levels(client):
    headers = {"Authorization": f"Bearer {login(client)}"}
    created = client.post(
        "/api/v1/alarm-rules",
        headers=headers,
        json={
            "name": "多级升级规则",
            "organization_id": settings.bootstrap_organization_id,
            "risk_level": "CRITICAL",
            "min_risk": 0.8,
            "cooldown_seconds": 0,
            "escalation_levels": [
                {"after_seconds": 60, "target_role": "ORGANIZATION_ADMIN"},
                {"after_seconds": 300, "target_role": "SYSTEM_ADMIN"},
            ],
        },
    )
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert len(data["escalation_levels"]) == 2

    invalid = client.post(
        "/api/v1/alarm-rules",
        headers=headers,
        json={
            "name": "非法递减",
            "organization_id": settings.bootstrap_organization_id,
            "risk_level": "CRITICAL",
            "min_risk": 0.8,
            "escalation_levels": [
                {"after_seconds": 300, "target_role": "ORGANIZATION_ADMIN"},
                {"after_seconds": 60, "target_role": "SYSTEM_ADMIN"},
            ],
        },
    )
    assert invalid.status_code == 422