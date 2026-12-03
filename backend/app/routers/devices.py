"""设备主数据与查询。

设备主键 device_id 即物理设备号。摄入流程可自动建号，管理员也可预先登记并绑定房间。
列表按组织范围服务端过滤，禁止前端过滤。
"""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import (
    DEVICE_READ_ROLES,
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..history_service import risk_history, runtime_history, to_ms
from ..models import User
from ..response import ok

router = APIRouter(tags=["devices"])

ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)
SORT_FIELDS = {
    "name": models.Device.name,
    "last_seen_at": models.Device.last_seen_at,
    "device_status": models.Device.device_status,
}


class CreateDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=36)
    name: str = Field(default="", max_length=128)
    organization_id: str | None = None
    room_id: str | None = None
    # 登记时声明接入端形态；实际值以设备心跳上报为准
    device_type: Literal["EDGE", "PC", "MOBILE"] = "EDGE"
    platform: str | None = Field(default=None, max_length=32)
    cameras: list | None = None
    edge_base_url: str | None = Field(default=None, max_length=255)


class UpdateDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=128)
    organization_id: str | None = None
    room_id: str | None = None
    cameras: list | None = None
    edge_base_url: str | None = Field(default=None, max_length=255)


def _device_dict(
    device: models.Device,
    state: models.RiskState | None,
    room_name: str | None = None,
    organization_name: str | None = None,
) -> dict:
    return {
        "device_id": device.id,
        "name": device.name,
        "organization_id": device.organization_id,
        "organization_name": organization_name,
        "room_id": device.room_id,
        "room_name": room_name,
        "device_status": device.device_status,
        "is_active": device.is_active,
        "agent_version": device.agent_version,
        "model_version": device.model_version,
        "device_type": device.device_type or "UNKNOWN",
        "platform": device.platform,
        "fps": device.fps,
        # 最近一次遥测快照：CPU/GPU/内存/磁盘/队列，未上报遥测时为 null
        "cpu_percent": device.cpu_percent,
        "gpu_percent": device.gpu_percent,
        "memory_percent": device.memory_percent,
        "disk_free_mb": device.disk_free_mb,
        "queue_depth": device.queue_depth,
        "runtime_at": to_ms(device.runtime_at),
        "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
        "risk": state.risk if state else None,
        "risk_level": state.risk_level if state else None,
        "cameras": device.cameras or [],
        "edge_base_url": device.edge_base_url,
    }


def _room_names(db: Session, devices: list[models.Device]) -> dict[str, str]:
    room_ids = {device.room_id for device in devices if device.room_id}
    if not room_ids:
        return {}
    return {
        room.room_id: room.name
        for room in db.query(models.Room).filter(models.Room.room_id.in_(room_ids)).all()
    }


def _organization_names(db: Session, devices: list[models.Device]) -> dict[str, str]:
    """批量补机构名称，避免设备列表出现裸 UUID。"""
    org_ids = {device.organization_id for device in devices if device.organization_id}
    if not org_ids:
        return {}
    return {
        org.organization_id: org.name
        for org in db.query(models.Organization)
        .filter(models.Organization.organization_id.in_(org_ids))
        .all()
    }


def _organization_name(db: Session, organization_id: str | None) -> str | None:
    if not organization_id:
        return None
    org = db.get(models.Organization, organization_id)
    return org.name if org else None


def _get_visible_device(db: Session, user: User, device_id: str) -> models.Device:
    device = db.get(models.Device, device_id)
    scope = visible_organization(user)
    # 跨组织按 404 返回，避免通过状态码差异探测资源存在性；已逻辑删除的设备同样视为不存在
    if device is None or not device.is_active or (scope is not None and device.organization_id != scope):
        raise AppError(404, "DEVICE_NOT_FOUND", "设备不存在")
    return device


def _resolve_organization(user: User, requested: str | None) -> str | None:
    """机构管理员归属固定为本组织；系统管理员保留请求值。"""
    scope = visible_organization(user)
    if scope is not None:
        if requested is not None and requested != scope:
            raise AppError(403, "AUTH_FORBIDDEN", "无权操作其他机构的设备")
        return scope
    return requested


def _check_room(db: Session, room_id: str | None, organization_id: str | None) -> models.Room | None:
    if not room_id:
        return None
    room = db.get(models.Room, room_id)
    if room is None or (organization_id is not None and room.organization_id != organization_id):
        raise AppError(422, "ROOM_ORGANIZATION_MISMATCH", "房间不存在或不属于该机构")
    return room


@router.get("/devices")
def list_devices(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    room_id: str | None = None,
    device_status: str | None = None,
    include_inactive: bool = False,
    sort: str = Query("last_seen_at"),
    order: str = Query("desc"),
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    column = SORT_FIELDS.get(sort)
    if column is None:
        raise AppError(
            422,
            "COMMON_VALIDATION_FAILED",
            "排序字段取值不合法，可选值：name / last_seen_at / device_status",
        )
    if order not in {"asc", "desc"}:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "排序方向取值不合法，可选值：asc / desc")

    query = db.query(models.Device)
    # 逻辑删除的设备默认不参与列表；仅显式 include_inactive 时展示（仍受组织范围约束）
    if not include_inactive:
        query = query.filter(models.Device.is_active.is_(True))
    # 授权范围先行收敛，越权筛选参数只会得到空集
    if scope is not None:
        query = query.filter(models.Device.organization_id == scope)
    elif organization_id:
        query = query.filter(models.Device.organization_id == organization_id)
    if room_id:
        query = query.filter(models.Device.room_id == room_id)
    if device_status:
        query = query.filter(models.Device.device_status == device_status)

    total = query.count()
    rows = (
        query.order_by(column.asc() if order == "asc" else column.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    states = {
        state.device_id: state
        for state in db.query(models.RiskState)
        .filter(models.RiskState.device_id.in_([row.id for row in rows]))
        .all()
    } if rows else {}
    names = _room_names(db, rows)
    org_names = _organization_names(db, rows)
    items = [
        _device_dict(
            row,
            states.get(row.id),
            names.get(row.room_id),
            org_names.get(row.organization_id),
        )
        for row in rows
    ]
    return ok({"items": items, "total": total, "page": page, "page_size": page_size})


@router.post("/devices")
def create_device(
    body: CreateDeviceRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    # 摄入消息信封要求 device_id 为 UUID，登记时提前校验避免建出无法上报的设备
    try:
        device_id = str(uuid.UUID(body.device_id))
    except ValueError:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "设备号需为合法 UUID")

    if db.get(models.Device, device_id) is not None:
        raise AppError(409, "DEVICE_EXISTS", "设备号已存在")

    organization_id = _resolve_organization(user, body.organization_id)
    room = _check_room(db, body.room_id, organization_id)
    if organization_id is None and room is not None:
        organization_id = room.organization_id
    if organization_id is None:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "需指定所属机构或绑定已归属机构的房间")

    device = models.Device(
        id=device_id,
        name=body.name.strip(),
        organization_id=organization_id,
        room_id=body.room_id,
        device_type=body.device_type,
        platform=(body.platform or "").strip() or None,
        device_status="OFFLINE",
        cameras=body.cameras,
    )
    db.add(device)
    db.commit()
    db.refresh(device)

    record(
        action="device.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="device",
        resource_id=device.id,
        detail={"name": device.name, "room_id": device.room_id},
        request=request,
    )
    state = db.get(models.RiskState, device.id)
    return ok(
        _device_dict(
            device,
            state,
            room.name if room else None,
            _organization_name(db, device.organization_id),
        )
    )


@router.get("/devices/{device_id}")
def get_device(
    device_id: str,
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    device = _get_visible_device(db, user, device_id)
    state = db.get(models.RiskState, device_id)
    room = db.get(models.Room, device.room_id) if device.room_id else None
    return ok(
        _device_dict(
            device,
            state,
            room.name if room else None,
            _organization_name(db, device.organization_id),
        )
    )


@router.get("/devices/{device_id}/risk-history")
def get_device_risk_history(
    device_id: str,
    minutes: int = Query(60, ge=1, le=1440),
    bucket_seconds: int = Query(60, ge=5, le=3600),
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """风险历史曲线：按 bucket 取峰值降采样，样本超过上限时自动放大 bucket。"""
    _get_visible_device(db, user, device_id)
    return ok(risk_history(db, device_id, minutes=minutes, bucket_seconds=bucket_seconds))


@router.get("/devices/{device_id}/status-history")
def get_device_status_history(
    device_id: str,
    minutes: int = Query(60, ge=1, le=1440),
    bucket_seconds: int = Query(60, ge=5, le=3600),
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """设备运行状态趋势：每 bucket 取窗口内最后一条遥测。"""
    _get_visible_device(db, user, device_id)
    return ok(runtime_history(db, device_id, minutes=minutes, bucket_seconds=bucket_seconds))


@router.patch("/devices/{device_id}")
def update_device(
    device_id: str,
    body: UpdateDeviceRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    device = _get_visible_device(db, user, device_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")

    if "name" in changes:
        if changes["name"] is None or not changes["name"].strip():
            raise AppError(422, "COMMON_VALIDATION_FAILED", "设备名称不能为空")
        changes["name"] = changes["name"].strip()

    if "organization_id" in changes:
        if changes["organization_id"] is None:
            raise AppError(422, "COMMON_VALIDATION_FAILED", "所属机构不能为空")
        # 机构管理员不可把设备改挂到其他机构
        changes["organization_id"] = _resolve_organization(user, changes["organization_id"])

    target_organization = changes.get("organization_id", device.organization_id)
    room_id = changes["room_id"] if "room_id" in changes else device.room_id
    room = _check_room(db, room_id, target_organization)
    if target_organization is None and room is not None:
        changes["organization_id"] = room.organization_id

    for field, value in changes.items():
        setattr(device, field, value)
    db.commit()
    db.refresh(device)

    record(
        action="device.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=device.organization_id,
        resource_type="device",
        resource_id=device.id,
        detail={"fields": sorted(changes.keys()), "room_id": device.room_id},
        request=request,
    )
    state = db.get(models.RiskState, device.id)
    return ok(
        _device_dict(
            device,
            state,
            room.name if room else None,
            _organization_name(db, device.organization_id),
        )
    )


@router.delete("/devices/{device_id}")
def delete_device(
    device_id: str,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    """逻辑删除设备：置 is_active=False，历史事件/告警/命令保留可追溯。"""
    device = _get_visible_device(db, user, device_id)
    device.is_active = False
    # 设备下线后不应再展示在线状态
    device.device_status = "OFFLINE"
    db.commit()
    db.refresh(device)

    record(
        action="device.delete",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=device.organization_id,
        resource_type="device",
        resource_id=device.id,
        detail={"name": device.name, "room_id": device.room_id, "soft_delete": True},
        request=request,
    )
    state = db.get(models.RiskState, device.id)
    room = db.get(models.Room, device.room_id) if device.room_id else None
    return ok(
        _device_dict(
            device,
            state,
            room.name if room else None,
            _organization_name(db, device.organization_id),
        )
    )
