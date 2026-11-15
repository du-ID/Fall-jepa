"""组织与房间主数据。

组织是平台级边界（系统管理员维护），房间是机构内空间（机构管理员维护），
住户档案的 room_id 指向 rooms，设备/事件/告警的组织归属沿用字符串引用。

约定：
- 不提供物理删除，停用用 status=INACTIVE；房间停用不影响历史住户引用。
- 机构管理员只能看到并管理本组织房间，跨组织统一 404。
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import (
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..models import User
from ..response import ok
from ..serializers import organization_dict, room_dict

router = APIRouter(tags=["organization"], prefix="/organizations")
room_router = APIRouter(tags=["room"], prefix="/rooms")

STATUSES = {"ACTIVE", "INACTIVE"}
ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)


class OrganizationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)


class OrganizationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=64)
    status: str | None = None


class RoomCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)
    organization_id: str | None = None
    floor_no: int | None = Field(default=None, ge=-5, le=200)


class RoomUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=64)
    floor_no: int | None = Field(default=None, ge=-5, le=200)
    status: str | None = None


def _validate_status(status: str | None) -> None:
    if status is not None and status not in STATUSES:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "状态取值不合法，可选值：ACTIVE / INACTIVE")


def _get_visible_organization(db: Session, user: User, organization_id: str) -> models.Organization:
    organization = db.get(models.Organization, organization_id)
    scope = visible_organization(user)
    if organization is None or (scope is not None and organization.organization_id != scope):
        raise AppError(404, "ORGANIZATION_NOT_FOUND", "机构不存在")
    return organization


def _get_visible_room(db: Session, user: User, room_id: str) -> models.Room:
    room = db.get(models.Room, room_id)
    scope = visible_organization(user)
    if room is None or (scope is not None and room.organization_id != scope):
        raise AppError(404, "ROOM_NOT_FOUND", "房间不存在")
    return room


def _ensure_room_name_free(db: Session, organization_id: str, name: str, exclude: str | None = None) -> None:
    query = db.query(models.Room).filter(
        models.Room.organization_id == organization_id, models.Room.name == name
    )
    if exclude:
        query = query.filter(models.Room.room_id != exclude)
    if query.first() is not None:
        raise AppError(409, "ROOM_NAME_TAKEN", "本机构已存在同名房间")


@router.get("")
def list_organizations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: str | None = None,
    keyword: str | None = None,
    user: User = Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    """机构列表属于平台级视角，仅系统管理员可访问。"""
    query = db.query(models.Organization)
    if status:
        query = query.filter(models.Organization.status == status)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(
            models.Organization.name.like(like) | models.Organization.code.like(like)
        )

    total = query.count()
    rows = (
        query.order_by(models.Organization.code.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [organization_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("")
def create_organization(
    body: OrganizationCreateRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    code = body.code.strip().upper()
    if db.query(models.Organization).filter(models.Organization.code == code).first() is not None:
        raise AppError(409, "ORGANIZATION_CODE_TAKEN", "机构编码已被占用")

    organization = models.Organization(code=code, name=body.name.strip())
    db.add(organization)
    db.commit()
    db.refresh(organization)

    record(
        action="organization.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization.organization_id,
        resource_type="organization",
        resource_id=organization.organization_id,
        detail={"code": organization.code, "name": organization.name},
        request=request,
    )
    return ok(organization_dict(organization))


@router.get("/{organization_id}")
def get_organization(
    organization_id: str,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    organization = _get_visible_organization(db, user, organization_id)
    return ok(organization_dict(organization))


@router.patch("/{organization_id}")
def update_organization(
    organization_id: str,
    body: OrganizationUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    organization = _get_visible_organization(db, user, organization_id)

    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")
    _validate_status(changes.get("status"))
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()

    for field, value in changes.items():
        setattr(organization, field, value)
    organization.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(organization)

    record(
        action="organization.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization.organization_id,
        resource_type="organization",
        resource_id=organization.organization_id,
        detail={"fields": sorted(changes.keys()), "status": organization.status},
        request=request,
    )
    return ok(organization_dict(organization))


@room_router.get("")
def list_rooms(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)

    query = db.query(models.Room)
    if scope is not None:
        query = query.filter(models.Room.organization_id == scope)
    elif organization_id:
        query = query.filter(models.Room.organization_id == organization_id)
    if status:
        query = query.filter(models.Room.status == status)
    if keyword:
        query = query.filter(models.Room.name.contains(keyword))

    total = query.count()
    rows = (
        query.order_by(models.Room.floor_no.asc(), models.Room.name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    names = {
        org.organization_id: org.name
        for org in db.query(models.Organization)
        .filter(models.Organization.organization_id.in_({row.organization_id for row in rows}))
        .all()
    }
    items = []
    for row in rows:
        item = room_dict(row)
        item["organization_name"] = names.get(row.organization_id)
        items.append(item)
    return ok({"items": items, "total": total, "page": page, "page_size": page_size})


@room_router.post("")
def create_room(
    body: RoomCreateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    organization_id = scope or body.organization_id
    if not organization_id:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "系统管理员需指定所属机构")
    if db.get(models.Organization, organization_id) is None:
        raise AppError(404, "ORGANIZATION_NOT_FOUND", "机构不存在")

    name = body.name.strip()
    _ensure_room_name_free(db, organization_id, name)

    room = models.Room(organization_id=organization_id, name=name, floor_no=body.floor_no)
    db.add(room)
    db.commit()
    db.refresh(room)

    record(
        action="room.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="room",
        resource_id=room.room_id,
        detail={"name": room.name, "floor_no": room.floor_no},
        request=request,
    )
    return ok(room_dict(room))


@room_router.patch("/{room_id}")
def update_room(
    room_id: str,
    body: RoomUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    room = _get_visible_room(db, user, room_id)

    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")
    _validate_status(changes.get("status"))
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
        _ensure_room_name_free(db, room.organization_id, changes["name"], exclude=room.room_id)

    for field, value in changes.items():
        setattr(room, field, value)
    room.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(room)

    record(
        action="room.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=room.organization_id,
        resource_type="room",
        resource_id=room.room_id,
        detail={"fields": sorted(changes.keys()), "status": room.status},
        request=request,
    )
    return ok(room_dict(room))
