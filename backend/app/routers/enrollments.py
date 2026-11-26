"""设备/移动端接入码（enrollments）。

- 签发/列表/详情/撤销需机构管理员（组织隔离）；
- 兑换为公开接口：EDGE 兑换后创建设备并返回 device_id，MOBILE 兑换后创建用户并返回初始密码；
- 接入码明文仅签发时返回一次，服务端只存 SHA-256 摘要。
"""
import hashlib
import secrets
import time

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import ORGANIZATION_ADMIN, SYSTEM_ADMIN, require_roles, visible_organization
from ..errors import AppError
from ..models import User
from ..response import ok
from ..security import hash_password

router = APIRouter(tags=["enrollment"], prefix="/enrollments")

ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)
ENROLLMENT_TARGETS = {"MOBILE", "EDGE"}
MOBILE_ROLES = {"CARE_STAFF", "FAMILY", "VIEWER"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _enrollment_dict(item: models.Enrollment) -> dict:
    return {
        "enrollment_id": item.enrollment_id,
        "organization_id": item.organization_id,
        "target": item.target,
        "name": item.name,
        "role": item.role,
        "status": item.status,
        "created_at": item.created_at,
        "expires_at": item.expires_at,
        "redeemed_at": item.redeemed_at,
        "revoked_at": item.revoked_at,
        "device_id": item.device_id,
        "user_id": item.user_id,
    }


def _refresh_expiry(db: Session, item: models.Enrollment) -> models.Enrollment:
    if item.status == "PENDING" and item.expires_at <= _now_ms():
        item.status = "EXPIRED"
        db.commit()
    return item


class EnrollmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str
    name: str = Field(min_length=1, max_length=100)
    role: str | None = None
    expires_in: int = 1800


class EnrollmentRedeemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str
    enrollment_code: str


@router.get("")
def list_enrollments(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    query = db.query(models.Enrollment)
    if scope is not None:
        query = query.filter(models.Enrollment.organization_id == scope)
    total = query.count()
    rows = (
        query.order_by(models.Enrollment.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    for item in rows:
        _refresh_expiry(db, item)
    return ok(
        {
            "items": [_enrollment_dict(item) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/{enrollment_id}")
def get_enrollment(
    enrollment_id: str,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    item = db.get(models.Enrollment, enrollment_id)
    if item is None or (scope is not None and item.organization_id != scope):
        raise AppError(404, "ENROLLMENT_NOT_FOUND", "接入码不存在")
    return ok(_enrollment_dict(_refresh_expiry(db, item)))


@router.post("", status_code=201)
def create_enrollment(
    body: EnrollmentCreateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    if body.target not in ENROLLMENT_TARGETS:
        raise AppError(422, "ENROLLMENT_INVALID_TARGET", "target 必须是 MOBILE 或 EDGE")
    if not 60 <= body.expires_in <= 86400:
        raise AppError(422, "ENROLLMENT_INVALID_TTL", "expires_in 需在 60~86400 秒")
    if body.target == "MOBILE" and body.role not in MOBILE_ROLES:
        raise AppError(422, "ENROLLMENT_INVALID_ROLE", "移动端接入需授予有效角色")
    if body.target == "EDGE" and body.role:
        raise AppError(422, "ENROLLMENT_INVALID_ROLE", "EDGE 接入不能授予移动端角色")

    organization_id = visible_organization(user)
    if organization_id is None:
        raise AppError(403, "ENROLLMENT_REQUIRES_ORGANIZATION", "接入码需由机构管理员签发")

    code = secrets.token_urlsafe(24)
    now = _now_ms()
    item = models.Enrollment(
        organization_id=organization_id,
        target=body.target,
        name=body.name.strip(),
        role=body.role if body.target == "MOBILE" else None,
        status="PENDING",
        code_digest=_digest(code),
        created_by=user.user_id,
        expires_at=now + body.expires_in * 1000,
        created_at=now,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    record(
        action="enrollment.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="enrollment",
        resource_id=item.enrollment_id,
        detail={"target": body.target, "name": item.name},
        request=request,
    )
    return ok({**_enrollment_dict(item), "enrollment_code": code})


@router.post("/{enrollment_id}/revoke")
def revoke_enrollment(
    enrollment_id: str,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    item = db.get(models.Enrollment, enrollment_id)
    if item is None or (scope is not None and item.organization_id != scope):
        raise AppError(404, "ENROLLMENT_NOT_FOUND", "接入码不存在")
    _refresh_expiry(db, item)
    if item.status == "PENDING":
        item.status = "REVOKED"
        item.revoked_at = _now_ms()
        db.commit()
        db.refresh(item)
    elif item.status != "REVOKED":
        raise AppError(409, "ENROLLMENT_STATE_CONFLICT", "仅待使用的接入码可撤销")
    record(
        action="enrollment.revoke",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=item.organization_id,
        resource_type="enrollment",
        resource_id=item.enrollment_id,
        request=request,
    )
    return ok(_enrollment_dict(item))


@router.post("/redeem")
def redeem_enrollment(body: EnrollmentRedeemRequest, db: Session = Depends(get_db)):
    if body.target not in ENROLLMENT_TARGETS:
        raise AppError(422, "ENROLLMENT_INVALID_TARGET", "target 必须是 MOBILE 或 EDGE")
    item = (
        db.query(models.Enrollment)
        .filter(models.Enrollment.code_digest == _digest(body.enrollment_code))
        .first()
    )
    if item is not None:
        _refresh_expiry(db, item)
    if item is None or item.status != "PENDING" or item.target != body.target:
        raise AppError(404, "ENROLLMENT_CODE_INVALID", "接入码无效或已不可用")

    now = _now_ms()
    result = {}
    if body.target == "EDGE":
        device = models.Device(
            name=item.name,
            organization_id=item.organization_id,
            device_status="OFFLINE",
            device_type="EDGE",
            is_active=True,
        )
        db.add(device)
        db.flush()
        item.device_id = device.id
        result["device_id"] = device.id
    else:
        username = f"m_{secrets.token_hex(4)}"
        initial_password = secrets.token_urlsafe(9)
        account = models.User(
            username=username,
            password_hash=hash_password(initial_password),
            display_name=item.name,
            role=item.role or "FAMILY",
            organization_id=item.organization_id,
            is_active=True,
        )
        db.add(account)
        db.flush()
        item.user_id = account.user_id
        result.update({"user_id": account.user_id, "username": username, "initial_password": initial_password})

    item.status = "REDEEMED"
    item.redeemed_at = now
    db.commit()
    db.refresh(item)
    return ok({**_enrollment_dict(item), **result})