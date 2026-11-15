"""设备命令下发与回执追踪。

本地没有 MQTT 下行通道，模拟 Edge 通过轮询 `/devices/{device_id}/commands/pending`
拉取待执行命令并回传 COMMAND_RESULT。上云后把「轮询取命令」替换为 MQTT 订阅，
两端语义一致：命令下发不等于执行成功，status 必须由回执推进。
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from falljepa_contracts import CommandType

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import (
    DEVICE_COMMAND_ROLES,
    DEVICE_READ_ROLES,
    require_roles,
    visible_organization,
)
from ..device_auth import ensure_device_token
from ..errors import AppError
from ..events_bus import bus
from ..models import User
from ..mqtt_downlink import publish_command
from ..response import ok
from ..serializers import command_dict, to_ms

router = APIRouter(tags=["commands"])

COMMAND_TTL = timedelta(minutes=5)


class CreateCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_type: CommandType
    parameters: dict | None = None
    command_id: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_device(db: Session, device_id: str, user: User) -> models.Device:
    device = db.get(models.Device, device_id)
    scope = visible_organization(user)
    if device is None or (scope is not None and device.organization_id != scope):
        raise AppError(404, "DEVICE_NOT_FOUND", "设备不存在")
    return device


@router.post("/devices/{device_id}/commands", status_code=202)
def create_command(
    device_id: str,
    body: CreateCommandRequest,
    request: Request,
    user: User = Depends(require_roles(*DEVICE_COMMAND_ROLES)),
    db: Session = Depends(get_db),
):
    device = _load_device(db, device_id, user)
    if device.device_status == "OFFLINE":
        raise AppError(409, "DEVICE_OFFLINE", "设备离线，无法执行该操作")

    command = models.Command(
        device_id=device_id,
        command_type=body.command_type.value,
        parameters=body.parameters,
        task_status="PENDING",
        issued_at=_now(),
        expires_at=_now() + COMMAND_TTL,
    )
    if body.command_id:
        command.command_id = body.command_id
        # 客户端重试复用同一 command_id：已存在则直接返回原任务
        existing = db.get(models.Command, body.command_id)
        if existing is not None:
            return ok(command_dict(existing))
    db.add(command)
    db.commit()

    # MQTT 双通道：发布成功标记 SENT，轮询接口只取 PENDING，避免同一命令被重复下发
    if publish_command(command):
        command.task_status = "SENT"
        db.commit()

    data = command_dict(command)
    bus.publish({"type": "COMMAND_CREATED", "data": data})
    record(
        action="command.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=device.organization_id,
        resource_type="command",
        resource_id=command.command_id,
        detail={"device_id": device_id, "command_type": command.command_type},
        request=request,
    )
    return ok(data)


@router.get("/devices/{device_id}/commands")
def list_commands(
    device_id: str,
    limit: int = Query(20, ge=1, le=200),
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    _load_device(db, device_id, user)

    rows = (
        db.query(models.Command)
        .filter(models.Command.device_id == device_id)
        .order_by(models.Command.issued_at.desc())
        .limit(limit)
        .all()
    )
    return ok({"items": [command_dict(row) for row in rows], "total": len(rows)})


@router.get("/devices/{device_id}/commands/pending")
def pending_commands(device_id: str, request: Request, db: Session = Depends(get_db)):
    """设备侧通道：取出待执行命令并标记 SENT，已过期的标记 TIMEOUT。

    这是设备端接口，走设备令牌认证，不使用用户 JWT。
    """
    ensure_device_token(request)
    rows = (
        db.query(models.Command)
        .filter(models.Command.device_id == device_id)
        .filter(models.Command.task_status == "PENDING")
        .order_by(models.Command.issued_at.asc())
        .all()
    )
    now = _now()
    delivered = []
    for command in rows:
        expires_at = command.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < now:
            command.task_status = "TIMEOUT"
            bus.publish({"type": "COMMAND_UPDATED", "data": command_dict(command)})
            continue
        command.task_status = "SENT"
        delivered.append(command)
    db.commit()
    return ok({"items": [command_dict(c) for c in delivered], "total": len(delivered)})


@router.get("/commands/{command_id}")
def get_command(
    command_id: str,
    user: User = Depends(require_roles(*DEVICE_READ_ROLES)),
    db: Session = Depends(get_db),
):
    command = db.get(models.Command, command_id)
    if command is None:
        raise AppError(404, "COMMAND_NOT_FOUND", "命令不存在")
    _load_device(db, command.device_id, user)
    return ok(command_dict(command))
