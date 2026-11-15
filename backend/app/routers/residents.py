"""住户档案。

事件、告警、照护关系里的 resident_id 都指向这里，档案是权限与数据范围的锚点：
- 读：DATA_READ_ROLES；FAMILY 只能看到 care_relationships 绑定的住户（否则 404）。
- 写：系统管理员与机构管理员；机构管理员只能写本组织档案。
- 停用用 PATCH status=INACTIVE，不做物理删除，保留历史事件的可追溯性。
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import (
    DATA_READ_ROLES,
    FAMILY,
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    bound_resident_ids,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..models import User
from ..response import ok
from ..serializers import resident_dict

router = APIRouter(tags=["resident"], prefix="/residents")

GENDERS = {"MALE", "FEMALE", "UNKNOWN"}
STATUSES = {"ACTIVE", "INACTIVE"}
WRITE_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)


class ResidentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)
    organization_id: str | None = None
    gender: str | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    room_id: str | None = None
    bed_no: str | None = None
    care_level: str | None = None
    notes: str | None = None


class ResidentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=64)
    gender: str | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2100)
    room_id: str | None = None
    bed_no: str | None = None
    care_level: str | None = None
    status: str | None = None
    notes: str | None = None


def _validate_gender(gender: str | None) -> None:
    if gender is not None and gender not in GENDERS:
        raise AppError(422, "RESIDENT_INVALID_GENDER", "性别取值不合法，可选值：MALE / FEMALE / UNKNOWN")


def _validate_status(status: str | None) -> None:
    if status is not None and status not in STATUSES:
        raise AppError(422, "RESIDENT_INVALID_STATUS", "状态取值不合法，可选值：ACTIVE / INACTIVE")


def _validate_room(db: Session, organization_id: str, room_id: str | None) -> None:
    """房间主数据已上线，写入档案时校验房间归属，避免出现跨机构或空引用。"""
    if not room_id:
        return
    room = db.get(models.Room, room_id)
    if room is None or room.organization_id != organization_id:
        raise AppError(422, "RESIDENT_INVALID_ROOM", "房间不存在或不属于本机构")


def _get_visible_resident(db: Session, user: User, resident_id: str) -> models.Resident:
    """单资源读取：跨组织与未绑定住户统一按 404 返回。"""
    resident = db.get(models.Resident, resident_id)
    scope = visible_organization(user)
    if resident is None or (scope is not None and resident.organization_id != scope):
        raise AppError(404, "RESIDENT_NOT_FOUND", "住户不存在")
    if user.role == FAMILY and resident.resident_id not in bound_resident_ids(db, user):
        raise AppError(404, "RESIDENT_NOT_FOUND", "住户不存在")
    return resident


@router.get("")
def list_residents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)

    query = db.query(models.Resident)
    # 归属范围先行收敛；机构管理员传入他人组织 ID 只会得到空集
    if scope is not None:
        query = query.filter(models.Resident.organization_id == scope)
    elif organization_id:
        query = query.filter(models.Resident.organization_id == organization_id)
    if user.role == FAMILY:
        query = query.filter(models.Resident.resident_id.in_(bound_resident_ids(db, user)))
    if status:
        query = query.filter(models.Resident.status == status)
    if keyword:
        query = query.filter(models.Resident.name.contains(keyword))

    total = query.count()
    rows = (
        query.order_by(models.Resident.name.asc(), models.Resident.created_at.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [resident_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("")
def create_resident(
    body: ResidentCreateRequest,
    request: Request,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    _validate_gender(body.gender)
    scope = visible_organization(user)
    organization_id = scope or body.organization_id
    if not organization_id:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "系统管理员需指定所属机构")
    _validate_room(db, organization_id, body.room_id)

    resident = models.Resident(
        organization_id=organization_id,
        name=body.name.strip(),
        gender=body.gender,
        birth_year=body.birth_year,
        room_id=body.room_id,
        bed_no=body.bed_no,
        care_level=body.care_level,
        notes=body.notes,
    )
    db.add(resident)
    db.commit()
    db.refresh(resident)

    record(
        action="resident.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="resident",
        resource_id=resident.resident_id,
        detail={"name": resident.name, "room_id": resident.room_id},
        request=request,
    )
    return ok(resident_dict(resident))


@router.get("/{resident_id}")
def get_resident(
    resident_id: str,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    resident = _get_visible_resident(db, user, resident_id)
    return ok(resident_dict(resident))


@router.patch("/{resident_id}")
def update_resident(
    resident_id: str,
    body: ResidentUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    resident = _get_visible_resident(db, user, resident_id)

    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")
    if "gender" in changes:
        _validate_gender(changes["gender"])
    if "status" in changes:
        _validate_status(changes["status"])
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
    if "room_id" in changes:
        _validate_room(db, resident.organization_id, changes["room_id"])

    for field, value in changes.items():
        setattr(resident, field, value)
    resident.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(resident)

    record(
        action="resident.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=resident.organization_id,
        resource_type="resident",
        resource_id=resident.resident_id,
        detail={"fields": sorted(changes.keys()), "status": resident.status},
        request=request,
    )
    return ok(resident_dict(resident))
