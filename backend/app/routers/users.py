"""用户管理（员工账号）。

机构管理员管理本组织员工账号：列表、创建、改角色、停用/启用。
边界：
- 家属账号不在此创建（必须走 /family 的邀请码或申请审批，才会连同照护关系一起建立）。
- 机构管理员只能管理本组织、且不能授予或修改 SYSTEM_ADMIN（避免越权提权）。
- 不允许停用或降级自己，避免把最后一个管理员锁在门外。
- 停用立即生效：每次请求回查用户状态；同时撤销该用户全部 Refresh Token。
"""
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import (
    ALL_ROLES,
    FAMILY,
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..models import User
from ..response import ok
from ..security import hash_password, revoke_all_refresh_tokens
from ..serializers import user_dict

router = APIRouter(tags=["user"], prefix="/users")

ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)
# 平台管理角色不开放给机构管理员创建/授予
ORG_ASSIGNABLE_ROLES = {ORGANIZATION_ADMIN, "CARE_STAFF", "VIEWER"}
# 员工账号入口不创建家属账号，避免出现没有照护关系的空账号
CREATABLE_ROLES = ALL_ROLES - {FAMILY}


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str
    display_name: str | None = None
    role: str
    organization_id: str | None = None


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, max_length=64)
    role: str | None = None
    is_active: bool | None = None


def _validate_password(password: str) -> None:
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise AppError(422, "AUTH_WEAK_PASSWORD", "密码至少 8 位，且需同时包含字母和数字")


def _ensure_role_allowed(actor: User, role: str | None) -> None:
    """机构管理员不得授予系统管理员；角色必须在契约枚举内。"""
    if role is None:
        return
    if role not in ALL_ROLES:
        raise AppError(
            422,
            "USER_INVALID_ROLE",
            "角色取值不合法，可选值：SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / VIEWER / FAMILY",
        )
    if actor.role != SYSTEM_ADMIN and role not in ORG_ASSIGNABLE_ROLES:
        raise AppError(403, "AUTH_FORBIDDEN", "无权授予该角色")


def _get_visible_user(db: Session, actor: User, user_id: str) -> models.User:
    target = db.get(models.User, user_id)
    scope = visible_organization(actor)
    if target is None or (scope is not None and target.organization_id != scope):
        raise AppError(404, "USER_NOT_FOUND", "用户不存在")
    if scope is not None and target.role == SYSTEM_ADMIN:
        # 机构侧账号即使同名组织也不可见
        raise AppError(404, "USER_NOT_FOUND", "用户不存在")
    return target


@router.get("")
def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    role: str | None = None,
    is_active: bool | None = None,
    keyword: str | None = None,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)

    query = db.query(models.User)
    if scope is not None:
        query = query.filter(models.User.organization_id == scope)
        query = query.filter(models.User.role != SYSTEM_ADMIN)
    if role:
        query = query.filter(models.User.role == role)
    if is_active is not None:
        query = query.filter(models.User.is_active == is_active)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(models.User.username.like(like) | models.User.display_name.like(like))

    total = query.count()
    rows = (
        query.order_by(models.User.created_at.asc(), models.User.username.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [user_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("")
def create_user(
    body: UserCreateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    if body.role not in CREATABLE_ROLES:
        raise AppError(
            422,
            "USER_INVALID_ROLE",
            "角色取值不合法，可选值：SYSTEM_ADMIN / ORGANIZATION_ADMIN / CARE_STAFF / VIEWER；家属账号需通过家属开户流程创建",
        )
    _ensure_role_allowed(user, body.role)
    _validate_password(body.password)
    if db.query(models.User).filter(models.User.username == body.username).first() is not None:
        raise AppError(409, "AUTH_USERNAME_TAKEN", "用户名已被占用")

    scope = visible_organization(user)
    organization_id = scope or body.organization_id
    if not organization_id:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "系统管理员需指定所属机构")

    target = models.User(
        username=body.username,
        password_hash=hash_password(body.password),
        display_name=body.display_name or body.username,
        role=body.role,
        organization_id=organization_id,
        is_active=True,
    )
    db.add(target)
    db.commit()
    db.refresh(target)

    record(
        action="user.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="user",
        resource_id=target.user_id,
        detail={"username": target.username, "role": target.role},
        request=request,
    )
    return ok(user_dict(target))


@router.patch("/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    target = _get_visible_user(db, user, user_id)

    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")
    if "role" in changes:
        _ensure_role_allowed(user, changes["role"])
    # 不允许停用或降级自己，避免把最后一个管理员锁在门外
    if target.user_id == user.user_id:
        if changes.get("is_active") is False:
            raise AppError(409, "USER_SELF_DISABLE", "不能停用自己的账号")
        if changes.get("role") not in (None, user.role):
            raise AppError(409, "USER_SELF_ROLE_CHANGE", "不能修改自己的角色")

    for field, value in changes.items():
        setattr(target, field, value)
    db.commit()
    db.refresh(target)
    if changes.get("is_active") is False:
        revoke_all_refresh_tokens(db, target.user_id)

    record(
        action="user.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=target.organization_id,
        resource_type="user",
        resource_id=target.user_id,
        detail={"fields": sorted(changes.keys()), "is_active": target.is_active, "role": target.role},
        request=request,
    )
    return ok(user_dict(target))

class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: str


class TransferOrganizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organization_id: str


@router.post("/{user_id}/reset-password")
def reset_user_password(
    user_id: str,
    body: ResetPasswordRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    """管理员重置本组织员工密码；旧密码与全部 Refresh Token 立即失效。"""
    target = _get_visible_user(db, user, user_id)
    _validate_password(body.new_password)
    target.password_hash = hash_password(body.new_password)
    db.commit()
    revoke_all_refresh_tokens(db, target.user_id)
    record(
        action="user.reset_password",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=target.organization_id,
        resource_type="user",
        resource_id=target.user_id,
        detail={"username": target.username},
        request=request,
    )
    return ok({"user_id": target.user_id})


@router.post("/{user_id}/transfer-organization")
def transfer_user_organization(
    user_id: str,
    body: TransferOrganizationRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    """系统管理员跨组织迁移员工账号；家属需先撤销照护关系。"""
    target = db.get(models.User, user_id)
    if target is None:
        raise AppError(404, "USER_NOT_FOUND", "用户不存在")
    if target.user_id == user.user_id:
        raise AppError(409, "USER_SELF_TRANSFER", "不能迁移自己的账号")
    if target.role in {SYSTEM_ADMIN, FAMILY}:
        raise AppError(
            409,
            "USER_TRANSFER_NOT_ALLOWED",
            "系统管理员与家属账号不支持直接迁移",
        )
    if db.get(models.Organization, body.organization_id) is None:
        raise AppError(404, "ORGANIZATION_NOT_FOUND", "机构不存在")

    previous = target.organization_id
    if previous == body.organization_id:
        return ok(user_dict(target))

    target.organization_id = body.organization_id
    db.commit()
    revoke_all_refresh_tokens(db, target.user_id)
    record(
        action="user.transfer_organization",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=body.organization_id,
        resource_type="user",
        resource_id=target.user_id,
        detail={"from": previous, "to": body.organization_id},
        request=request,
    )
    return ok(user_dict(target))
