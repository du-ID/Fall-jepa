"""OTA 任务状态推进。

发布路由与设备 UPDATE_RESULT 摄入共用同一套状态机，避免两处口径不一致：
PENDING（已建任务未下发）-> SENT（设备已拉取）-> IN_PROGRESS（部分回执）
-> SUCCESS / FAILED / TIMEOUT；回滚任务全部成功时终态为 ROLLED_BACK。
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import models
from .serializers import deployment_dict, to_ms

TERMINAL_TASK = {"SUCCESS", "FAILED", "TIMEOUT"}
DEPLOYMENT_TTL = timedelta(minutes=10)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def tasks_of(db: Session, deployment_id: str) -> list[models.DeploymentTask]:
    return (
        db.query(models.DeploymentTask)
        .filter(models.DeploymentTask.deployment_id == deployment_id)
        .all()
    )


def counts_of(tasks: list[models.DeploymentTask]) -> dict:
    return {
        "target": len(tasks),
        "succeeded": sum(1 for t in tasks if t.status == "SUCCESS"),
        "failed": sum(1 for t in tasks if t.status == "FAILED"),
        "pending": sum(1 for t in tasks if t.status == "PENDING"),
        "sent": sum(1 for t in tasks if t.status == "SENT"),
    }


def recompute_status(tasks: list[models.DeploymentTask], kind: str) -> str:
    statuses = [t.status for t in tasks]
    if not statuses:
        return "FAILED"
    if all(s in TERMINAL_TASK for s in statuses):
        if "FAILED" in statuses:
            return "FAILED"
        if "TIMEOUT" in statuses:
            return "TIMEOUT"
        return "ROLLED_BACK" if kind == "ROLLBACK" else "SUCCESS"
    if all(s == "PENDING" for s in statuses):
        return "PENDING"
    if all(s == "SENT" for s in statuses):
        return "SENT"
    return "IN_PROGRESS"


def refresh_deployment(db: Session, deployment: models.Deployment) -> list[models.DeploymentTask]:
    """懒结算：超时未回执的任务置 TIMEOUT，并按任务重算部署状态（调用方提交事务）。"""
    tasks = tasks_of(db, deployment.deployment_id)
    expired = (to_ms(deployment.expires_at) or 0) < to_ms(now_utc())
    changed = False
    if expired:
        for task in tasks:
            if task.status not in TERMINAL_TASK:
                task.status = "TIMEOUT"
                task.message = task.message or "设备未在有效期内回执"
                task.updated_at = now_utc()
                changed = True
    status = recompute_status(tasks, deployment.kind)
    if status != deployment.status:
        deployment.status = status
        deployment.updated_at = now_utc()
        changed = True
    elif changed:
        deployment.updated_at = now_utc()
    return tasks


def publish_deployment(deployment: models.Deployment, model_version: str | None, tasks: list[models.DeploymentTask]) -> None:
    from .events_bus import bus

    bus.publish(
        {
            "type": "DEPLOYMENT_UPDATED",
            "data": deployment_dict(deployment, model_version, counts_of(tasks)),
        }
    )


def apply_update_result(db: Session, device_id: str, payload) -> dict:
    """处理设备 UPDATE_RESULT：推进任务、同步设备模型版本、重算部署状态。"""
    deployment_id = str(payload.deployment_id)
    deployment = db.get(models.Deployment, deployment_id)
    if deployment is None:
        return {"effect": "deployment_not_found"}
    task = (
        db.query(models.DeploymentTask)
        .filter(
            models.DeploymentTask.deployment_id == deployment_id,
            models.DeploymentTask.device_id == device_id,
        )
        .first()
    )
    if task is None:
        return {"effect": "deployment_task_not_found"}
    if task.status in TERMINAL_TASK:
        return {"effect": "duplicate_update_result"}

    result = (payload.result or "").upper()
    task.status = "SUCCESS" if result == "SUCCESS" else "FAILED"
    task.error_code = None if result == "SUCCESS" else (payload.error_code or "UPDATE_FAILED")
    task.message = None if result == "SUCCESS" else payload.message
    if payload.from_version:
        task.from_version = payload.from_version
    task.updated_at = now_utc()

    if result == "SUCCESS" and payload.model_version:
        device = db.get(models.Device, device_id)
        if device is not None:
            device.model_version = payload.model_version

    tasks = refresh_deployment(db, deployment)
    model = db.get(models.Model, deployment.model_id)
    pushes = [
        {
            "type": "DEPLOYMENT_UPDATED",
            "data": deployment_dict(deployment, model.model_version if model else None, counts_of(tasks)),
        }
    ]
    return {
        "effect": "deployment_task_succeeded" if result == "SUCCESS" else "deployment_task_failed",
        "deployment_id": deployment.deployment_id,
        "status": deployment.status,
        "_push": pushes,
    }
