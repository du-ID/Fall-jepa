"""SMN 渠道：开关逻辑与告警升级触发。"""
from types import SimpleNamespace

from app import notification_service, smn_provider
from app.config import settings


def test_publish_disabled_returns_false(monkeypatch):
    monkeypatch.setattr(settings, "smn_enabled", False, raising=False)
    monkeypatch.setattr(settings, "smn_topic_urn", None, raising=False)
    assert smn_provider.publish("s", "m") is False


def test_publish_swallows_sdk_error(monkeypatch):
    monkeypatch.setattr(settings, "smn_enabled", True, raising=False)
    monkeypatch.setattr(settings, "smn_topic_urn", "urn:smn:x", raising=False)

    def boom():
        raise RuntimeError("sdk unavailable")

    monkeypatch.setattr(smn_provider, "_client", boom)
    assert smn_provider.publish("s", "m") is False


def test_escalation_publishes_smn_once(monkeypatch, db):
    alarm = SimpleNamespace(
        organization_id="org-1",
        alarm_id="alarm-1",
        event_id="event-1",
        device_id="device-1",
        risk_level="CRITICAL",
    )
    monkeypatch.setattr(notification_service, "_active_users", lambda *a, **k: [])
    monkeypatch.setattr(notification_service, "_add", lambda *a, **k: 1)
    calls = []
    monkeypatch.setattr(
        smn_provider, "publish", lambda subject, message: calls.append((subject, message)) or True
    )

    created = notification_service.notify_alarm_escalated(
        db, alarm, target_role="ORGANIZATION_ADMIN", room_name="301"
    )
    assert created == 1
    assert len(calls) == 1
    assert "301" in calls[0][1]


def test_escalation_skips_smn_when_no_new_notification(monkeypatch, db):
    alarm = SimpleNamespace(
        organization_id="org-1",
        alarm_id="alarm-2",
        event_id="event-2",
        device_id="device-2",
        risk_level="CRITICAL",
    )
    monkeypatch.setattr(notification_service, "_active_users", lambda *a, **k: [])
    monkeypatch.setattr(notification_service, "_add", lambda *a, **k: 0)
    calls = []
    monkeypatch.setattr(smn_provider, "publish", lambda subject, message: calls.append(subject) or True)

    created = notification_service.notify_alarm_escalated(
        db, alarm, target_role="ORGANIZATION_ADMIN", room_name="302"
    )
    assert created == 0
    assert calls == []