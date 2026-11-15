"""模型注册、发布/回滚与 OTA 进度查询。

本地没有 MQTT 下行通道，Edge 轮询 /devices/{id}/model-updates/pending 获取
MODEL_UPDATE 意图（与 asyncapi 契约等价），执行完成后用 UPDATE_RESULT 回执；
上云后把轮询换成 MQTT 订阅即可，状态机与接口不变。
"""
import math

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..device_auth import ensure_device_token
from ..deps import DEVICE_READ_ROLES, SYSTEM_ADMIN, require_roles
from ..errors import AppError
from ..mqtt_downlink import publish_ota
from ..ota_service import (
    DEPLOYMENT_TTL,
    counts_of,
    now_utc,
    publish_deployment,
    refresh_deployment,
)
from ..response import ok
from ..serializers import deployment_dict, deployment_target_dict, model_dict, to_ms

router = APIRouter(tags=["models"])

LIFECYCLES = {"CANDIDATE", "CANARY", "PRODUCTION", "DEPRECATED"}
VERSION_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+$"


class RegisterModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_version: str = Field(pattern=VERSION_PATTERN)
    artifact_url: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(ge=1)
    min_edge_version: str | None = Field(default=None, pattern=VERSION_PATTERN)
    dataset_version: str | None = Field(default=None, max_length=64)
    metrics: dict | None = None


class DeployModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_ids: list[str] = Field(min_length=1)
    canary_percent: int = Field(default=100, ge=0, le=100)


class RollbackModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_ids: list[str] = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=256)


def _version_tuple(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def _load_devices(db: Session, device_ids: list[str]) -> list[models.Device]:
    """按请求顺序返回设备；重复 ID 去重，含已停用/不存在的设备直接 404。"""
    unique_ids = list(dict.fromkeys(device_ids))
    rows = (
        db.query(models.Device)
        .filter(models.Device.id.in_(unique_ids), models.Device.is_active.is_(True))
        .all()
    )
    by_id = {row.id: row for row in rows}
    missing = [device_id for device_id in unique_ids if device_id not in by_id]
    if missing:
        raise AppError(404, "DEVICE_NOT_FOUND", f"设备不存在或已停用：{', '.join(missing[:3])}")
    return [by_id[device_id] for device_id in unique_ids]


def _check_edge_compatibility(model: models.Model, devices: list[models.Device]) -> None:
    """发布前校验设备 Agent 版本是否满足模型最低要求（不满足则整体拒绝）。"""
    required = _version_tuple(model.min_edge_version)
    if required is None:
        return
    incompatible = []
    for device in devices:
        current = _version_tuple(device.agent_version)
        if current is None or current < required:
            incompatible.append(f"{device.id}({device.agent_version or '未知'})")
    if incompatible:
        raise AppError(
            409,
            "MODEL_EDGE_VERSION_TOO_LOW",
            f"设备 Agent 版本低于模型要求的 {model.min_edge_version}：{', '.join(incompatible[:3])}",
        )


def _create_deployment(
    db: Session,
    model: models.Model,
    devices: list[models.Device],
    kind: str,
    canary_percent: int,
    requested_by: str,
    reason: str | None = None,
) -> tuple[models.Deployment, list[models.DeploymentTask]]:
    deployment = models.Deployment(
        model_id=model.model_id,
        kind=kind,
        status="PENDING",
        canary_percent=canary_percent,
        reason=reason,
        requested_by=requested_by,
        expires_at=now_utc() + DEPLOYMENT_TTL,
        updated_at=now_utc(),
    )
    db.add(deployment)
    db.flush()
    tasks = [
        models.DeploymentTask(
            deployment_id=deployment.deployment_id,
            device_id=device.id,
            status="PENDING",
            from_version=device.model_version,
            updated_at=now_utc(),
        )
        for device in devices
    ]
    db.add_all(tasks)
    return deployment, tasks


@router.get("/models")
def list_models(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    lifecycle: str | None = None,
    user=Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    query = db.query(models.Model)
    if lifecycle:
        if lifecycle not in LIFECYCLES:
            raise AppError(422, "INVALID_LIFECYCLE", "生命周期取值非法")
        query = query.filter(models.Model.lifecycle == lifecycle)
    total = query.count()
    rows = (
        query.order_by(models.Model.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [model_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("/models")
def register_model(
    body: RegisterModelRequest,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    exists = (
        db.query(models.Model)
        .filter(models.Model.model_version == body.model_version)
        .first()
    )
    if exists is not None:
        raise AppError(409, "MODEL_VERSION_EXISTS", "该模型版本已注册")
    model = models.Model(
        model_version=body.model_version,
        lifecycle="CANDIDATE",
        artifact_url=body.artifact_url.strip(),
        sha256=body.sha256,
        size_bytes=body.size_bytes,
        min_edge_version=body.min_edge_version,
        dataset_version=(body.dataset_version or "").strip() or None,
        metrics=body.metrics,
    )
    db.add(model)
    db.commit()
    record(
        action="model.register",
        actor_user_id=user.user_id,
        actor_role=user.role,
        resource_type="model",
        resource_id=model.model_id,
        detail={"model_version": model.model_version, "sha256": model.sha256},
        request=request,
    )
    return ok(model_dict(model))


@router.post("/models/{model_id}/deploy")
def deploy_model(
    model_id: str,
    body: DeployModelRequest,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    model = db.get(models.Model, model_id)
    if model is None:
        raise AppError(404, "MODEL_NOT_FOUND", "模型不存在")
    devices = _load_devices(db, body.device_ids)

    # 灰度：按设备号排序取前 N 台，保证同一请求结果可复现
    if body.canary_percent < 100:
        count = max(1, math.ceil(len(devices) * body.canary_percent / 100))
        devices = sorted(devices, key=lambda d: d.id)[:count]
    _check_edge_compatibility(model, devices)

    deployment, tasks = _create_deployment(
        db,
        model,
        devices,
        kind="DEPLOY",
        canary_percent=body.canary_percent,
        requested_by=user.user_id,
    )
    if body.canary_percent < 100:
        model.lifecycle = "CANARY"
    else:
        db.query(models.Model).filter(
            models.Model.lifecycle == "PRODUCTION",
            models.Model.model_id != model.model_id,
        ).update({"lifecycle": "DEPRECATED"})
        model.lifecycle = "PRODUCTION"
    db.commit()

    # MQTT 双通道：发布成功标记 SENT，轮询只取 PENDING；失败保持 PENDING
    if publish_ota(deployment, model, tasks):
        db.commit()

    data = deployment_dict(deployment, model.model_version, counts_of(tasks))
    publish_deployment(deployment, model.model_version, tasks)
    record(
        action="model.deploy",
        actor_user_id=user.user_id,
        actor_role=user.role,
        resource_type="deployment",
        resource_id=deployment.deployment_id,
        detail={
            "model_version": model.model_version,
            "device_count": len(tasks),
            "canary_percent": body.canary_percent,
        },
        request=request,
    )
    return ok(data)


@router.post("/models/{model_id}/rollback")
def rollback_model(
    model_id: str,
    body: RollbackModelRequest,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    current = db.get(models.Model, model_id)
    if current is None:
        raise AppError(404, "MODEL_NOT_FOUND", "模型不存在")
    target = (
        db.query(models.Model)
        .filter(
            models.Model.model_id != current.model_id,
            models.Model.lifecycle.in_(["PRODUCTION", "DEPRECATED"]),
            models.Model.created_at < current.created_at,
        )
        .order_by(models.Model.created_at.desc())
        .first()
    )
    if target is None:
        raise AppError(409, "MODEL_ROLLBACK_TARGET_NOT_FOUND", "没有可回滚的历史版本")
    devices = _load_devices(db, body.device_ids)
    _check_edge_compatibility(target, devices)

    deployment, tasks = _create_deployment(
        db,
        target,
        devices,
        kind="ROLLBACK",
        canary_percent=100,
        requested_by=user.user_id,
        reason=body.reason,
    )
    current.lifecycle = "DEPRECATED"
    target.lifecycle = "PRODUCTION"
    db.commit()

    # MQTT 双通道：发布成功标记 SENT，轮询只取 PENDING；失败保持 PENDING
    if publish_ota(deployment, target, tasks):
        db.commit()

    data = deployment_dict(deployment, target.model_version, counts_of(tasks))
    publish_deployment(deployment, target.model_version, tasks)
    record(
        action="model.rollback",
        actor_user_id=user.user_id,
        actor_role=user.role,
        resource_type="deployment",
        resource_id=deployment.deployment_id,
        detail={
            "from_version": current.model_version,
            "to_version": target.model_version,
            "device_count": len(tasks),
            "reason": body.reason,
        },
        request=request,
    )
    return ok(data)


@router.get("/models/{model_id}/deployments")
def list_model_deployments(
    model_id: str,
    limit: int = Query(20, ge=1, le=100),
    user=Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    model = db.get(models.Model, model_id)
    if model is None:
        raise AppError(404, "MODEL_NOT_FOUND", "模型不存在")
    rows = (
        db.query(models.Deployment)
        .filter(models.Deployment.model_id == model_id)
        .order_by(models.Deployment.created_at.desc())
        .limit(limit)
        .all()
    )
    items = []
    changed = False
    for deployment in rows:
        before = deployment.status
        tasks = refresh_deployment(db, deployment)
        changed = changed or before != deployment.status
        items.append(deployment_dict(deployment, model.model_version, counts_of(tasks)))
    if changed:
        db.commit()
    return ok({"items": items, "total": len(items)})


@router.get("/deployments/{deployment_id}")
def get_deployment(
    deployment_id: str,
    user=Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    deployment = db.get(models.Deployment, deployment_id)
    if deployment is None:
        raise AppError(404, "DEPLOYMENT_NOT_FOUND", "部署任务不存在")
    tasks = refresh_deployment(db, deployment)
    db.commit()
    model = db.get(models.Model, deployment.model_id)
    device_rows = (
        db.query(models.Device)
        .filter(models.Device.id.in_([task.device_id for task in tasks]))
        .all()
    )
    names = {row.id: row.name for row in device_rows}
    data = deployment_dict(deployment, model.model_version if model else None, counts_of(tasks))
    data["targets"] = [deployment_target_dict(task, names.get(task.device_id)) for task in tasks]
    return ok(data)


@router.get("/devices/{device_id}/model-updates/pending")
def pending_model_updates(
    device_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """设备令牌通道：拉取待执行更新并置 SENT；无任务时返回空列表。"""
    ensure_device_token(request)
    device = db.get(models.Device, device_id)
    if device is None:
        raise AppError(404, "DEVICE_NOT_FOUND", "设备不存在")

    tasks = (
        db.query(models.DeploymentTask, models.Deployment)
        .join(models.Deployment, models.Deployment.deployment_id == models.DeploymentTask.deployment_id)
        .filter(
            models.DeploymentTask.device_id == device_id,
            models.DeploymentTask.status.in_(["PENDING", "SENT"]),
        )
        .all()
    )
    items = []
    affected = []
    for task, deployment in tasks:
        refresh_deployment(db, deployment)
        if task.status != "PENDING":
            affected.append((deployment, task))
            continue
        model = db.get(models.Model, deployment.model_id)
        if model is None:
            task.status = "FAILED"
            task.error_code = "MODEL_NOT_FOUND"
            task.message = "关联模型不存在"
            task.updated_at = now_utc()
            continue
        task.status = "SENT"
        task.updated_at = now_utc()
        items.append(
            {
                "deployment_id": deployment.deployment_id,
                "model_id": model.model_id,
                "model_version": model.model_version,
                "artifact_url": model.artifact_url,
                "sha256": model.sha256,
                "size_bytes": model.size_bytes,
                "min_edge_version": model.min_edge_version,
                "from_version": task.from_version,
                "expires_at": to_ms(deployment.expires_at),
            }
        )
        affected.append((deployment, task))

    seen = set()
    for deployment, _task in affected:
        if deployment.deployment_id in seen:
            continue
        seen.add(deployment.deployment_id)
        tasks_all = refresh_deployment(db, deployment)
        deployment.updated_at = now_utc()
        model = db.get(models.Model, deployment.model_id)
        publish_deployment(deployment, model.model_version if model else None, tasks_all)
    db.commit()
    return ok({"items": items, "total": len(items)})
