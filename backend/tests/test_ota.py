"""模型 OTA：部署状态聚合与超时懒结算。"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import models
from app.ota_service import recompute_status, refresh_deployment

try:
    from app.serializers import to_ms
except ImportError:  # pragma: no cover - 兼容不同导出位置
    to_ms = None


def _task(status):
    return SimpleNamespace(status=status)


def test_recompute_status_branches():
    assert recompute_status([_task("PENDING"), _task("PENDING")], "DEPLOY") == "PENDING"
    assert recompute_status([_task("SENT"), _task("SENT")], "DEPLOY") == "SENT"
    assert recompute_status([_task("SUCCESS"), _task("SENT")], "DEPLOY") == "IN_PROGRESS"
    assert recompute_status([_task("SUCCESS"), _task("SUCCESS")], "DEPLOY") == "SUCCESS"
    assert recompute_status([_task("FAILED"), _task("SUCCESS")], "DEPLOY") == "FAILED"
    assert recompute_status([_task("TIMEOUT"), _task("SUCCESS")], "DEPLOY") == "TIMEOUT"
    assert (
        recompute_status([_task("SUCCESS"), _task("SUCCESS")], "ROLLBACK") == "ROLLED_BACK"
    )


def test_expired_deployment_is_settled_lazily(client, db):
    now = datetime.now(timezone.utc)

    db.add(
        models.Model(
            model_id="model-ota-0001",
            model_version="9.9.9",
            lifecycle="PUBLISHED",
            artifact_url="https://example.com/model.zip",
            sha256="b" * 64,
            size_bytes=1024,
        )
    )
    db.add(
        models.Deployment(
            deployment_id="deployment-ota-0001",
            model_id="model-ota-0001",
            kind="DEPLOY",
            status="SENT",
            canary_percent=100,
            created_at=now - timedelta(minutes=30),
            expires_at=now - timedelta(minutes=1),
            updated_at=now - timedelta(minutes=30),
        )
    )
    db.add(
        models.DeploymentTask(
            deployment_id="deployment-ota-0001",
            device_id="99999999-9999-4999-8999-999999999999",
            status="SENT",
            updated_at=now - timedelta(minutes=30),
        )
    )
    db.commit()

    deployment = db.get(models.Deployment, "deployment-ota-0001")
    tasks = refresh_deployment(db, deployment)
    db.commit()

    assert [task.status for task in tasks] == ["TIMEOUT"]
    assert deployment.status == "TIMEOUT"