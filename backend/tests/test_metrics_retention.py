"""监控指标与保留期清理。"""
from datetime import datetime, timedelta, timezone

from app import models, retention_service
from app.config import settings


def test_metrics_requires_token(client, monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", None)
    assert client.get("/metrics").status_code == 404

    monkeypatch.setattr(settings, "metrics_token", "metrics-secret")
    assert client.get("/metrics").status_code == 404

    response = client.get("/metrics", headers={"X-Metrics-Token": "metrics-secret"})
    assert response.status_code == 200
    assert "falljepa_devices_online" in response.text
    assert "falljepa_notifications_pending" in response.text


def test_retention_cleanup(client, db, monkeypatch):
    now = datetime.now(timezone.utc)
    removed = []
    monkeypatch.setattr(
        retention_service.storage, "remove_object", lambda key: removed.append(key)
    )

    old_recording = models.Recording(
        event_id="event-old",
        device_id="device-1",
        organization_id="org-1",
        object_key="recordings/event-old/rec-old.mp4",
        content_type="video/mp4",
        status="UPLOADED",
        created_at=now - timedelta(days=settings.recording_retention_days + 2),
        uploaded_at=now - timedelta(days=settings.recording_retention_days + 1),
    )
    fresh_recording = models.Recording(
        event_id="event-fresh",
        device_id="device-1",
        organization_id="org-1",
        object_key="recordings/event-fresh/rec-fresh.mp4",
        content_type="video/mp4",
        status="UPLOADED",
        created_at=now,
        uploaded_at=now,
    )
    db.add_all([old_recording, fresh_recording])
    db.add(
        models.AppInstallDaily(
            organization_id="org-1",
            platform="ANDROID",
            channel="STABLE",
            app_version="1.0.0",
            build_number=1,
            stat_date=(
                now - timedelta(days=settings.app_install_retention_days + 1)
            ).date().isoformat(),
            devices=1,
        )
    )
    db.add(
        models.AppInstallDaily(
            organization_id="org-1",
            platform="ANDROID",
            channel="STABLE",
            app_version="1.0.0",
            build_number=1,
            stat_date=now.date().isoformat(),
            devices=2,
        )
    )
    db.commit()

    old_id = old_recording.recording_id
    fresh_id = fresh_recording.recording_id
    result = retention_service.cleanup_once(db)
    db.rollback()

    assert result == {"recordings": 1, "app_install_daily": 1}
    assert removed == ["recordings/event-old/rec-old.mp4"]
    assert db.get(models.Recording, old_id).status == "DELETED"
    assert db.get(models.Recording, fresh_id).status == "UPLOADED"
    assert db.query(models.AppInstallDaily).count() == 1