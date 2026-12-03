"""家属开户：机构管理员代开户 + 邀请码注册 + 申请审核激活。

三条通道最终都落到同一组关系表：
- 代开户：机构管理员在 PC 端直接建家属账号并绑定住户，家属无需自助操作。
- 邀请码：机构管理员为住户生成一次性码，家属凭码自助注册并自动绑定。
- 申请：家属提交 PENDING 申请，机构管理员审批后发放一次性激活码，家属激活时建号。

安全要点：邀请码/激活码只存 SHA-256 哈希、一次性使用、带有效期；
审批前不创建 User；家属的数据范围完全由 care_relationships 决定。
代开户为管理动作，需 ADMIN_ROLES，且住户必须在调用者可见组织内。
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..config import settings
from ..db import get_db
from ..deps import (
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    get_current_user,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..models import User
from ..response import ok
from ..security import hash_password, issue_token_pair

router = APIRouter(tags=["family"])

FAMILY = "FAMILY"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resident_id: str
    organization_id: str | None = None
    relation: str = "FAMILY"
    expires_in_days: int = 7


class RegisterByInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    username: str
    password: str
    display_name: str | None = None
    email: str | None = Field(default=None, max_length=128)


class FamilyApplicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resident_id: str
    applicant_name: str
    phone: str
    username: str
    relation: str = "FAMILY"
    note: str | None = None
    organization_id: str | None = None


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str


class ActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    activation_code: str
    password: str


def _gen_code(length: int = 8) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def _aware(value: datetime | None) -> datetime | None:
    """SQLite 读回 naive datetime，统一按 UTC 解释后再比较。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _to_ms(value: datetime | None) -> int | None:
    value = _aware(value)
    return int(value.timestamp() * 1000) if value else None


def _validate_password(password: str) -> None:
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise AppError(422, "AUTH_WEAK_PASSWORD", "密码至少 8 位，且需同时包含字母和数字")


def _ensure_username_free(db: Session, username: str) -> None:
    if db.query(User).filter(User.username == username).first() is not None:
        raise AppError(409, "AUTH_USERNAME_TAKEN", "用户名已被占用")


def _create_family_user(
    db: Session,
    *,
    username: str,
    password: str,
    display_name: str,
    organization_id: str,
    resident_id: str,
    relation: str,
    granted_by: str | None,
    email: str | None = None,
) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        display_name=display_name,
        email=(email.strip().lower() if email and email.strip() else None),
        role=FAMILY,
        organization_id=organization_id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        models.CareRelationship(
            user_id=user.user_id,
            resident_id=resident_id,
            organization_id=organization_id,
            relation=relation,
            status="ACTIVE",
            granted_by=granted_by,
        )
    )
    return user


def _application_dict(app: models.FamilyApplication) -> dict:
    return {
        "application_id": app.application_id,
        "organization_id": app.organization_id,
        "resident_id": app.resident_id,
        "applicant_name": app.applicant_name,
        "phone": app.phone,
        "username": app.username,
        "relation": app.relation,
        "note": app.note,
        "status": app.status,
        "reject_reason": app.reject_reason,
        "reviewed_by": app.reviewed_by,
        "reviewed_at": _to_ms(app.reviewed_at),
        "created_at": _to_ms(app.created_at),
    }


@router.post("/family/invitations")
def create_invitation(
    body: InvitationRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    """机构管理员为住户生成一次性邀请码，明文只在本次响应返回。"""
    scope = visible_organization(user)
    organization_id = scope or body.organization_id
    if not organization_id:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "系统管理员需指定所属机构")
    if body.expires_in_days < 1 or body.expires_in_days > 30:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "有效期天数需在 1-30 之间")

    code = _gen_code()
    expires_at = datetime.now(timezone.utc) + timedelta(days=body.expires_in_days)
    db.add(
        models.InviteCode(
            code_hash=_hash_code(code),
            organization_id=organization_id,
            resident_id=body.resident_id,
            relation=body.relation,
            created_by=user.user_id,
            expires_at=expires_at,
        )
    )
    db.commit()
    record(
        action="family_invitation.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="resident",
        resource_id=body.resident_id,
        detail={"expires_in_days": body.expires_in_days},
        request=request,
    )
    return ok(
        {
            "code": code,
            "resident_id": body.resident_id,
            "organization_id": organization_id,
            "relation": body.relation,
            "expires_at": _to_ms(expires_at),
        }
    )


@router.post("/auth/register-by-invite")
def register_by_invite(body: RegisterByInviteRequest, request: Request, db: Session = Depends(get_db)):
    """家属凭邀请码自助注册，成功后直接返回令牌并自动建立照护关系。"""
    invite = db.query(models.InviteCode).filter(
        models.InviteCode.code_hash == _hash_code(body.code)
    ).first()
    if invite is None or invite.used_by is not None:
        raise AppError(401, "FAMILY_INVITE_INVALID", "邀请码无效或已被使用")
    if _aware(invite.expires_at) < datetime.now(timezone.utc):
        raise AppError(401, "FAMILY_INVITE_EXPIRED", "邀请码已过期")

    _validate_password(body.password)
    _ensure_username_free(db, body.username)

    user = _create_family_user(
        db,
        username=body.username,
        password=body.password,
        display_name=body.display_name or body.username,
        organization_id=invite.organization_id,
        resident_id=invite.resident_id,
        relation=invite.relation,
        granted_by=invite.created_by,
        email=body.email,
    )
    invite.used_by = user.user_id
    invite.used_at = datetime.now(timezone.utc)
    db.commit()

    record(
        action="auth.register",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="user",
        resource_id=user.user_id,
        detail={"channel": "invite", "resident_id": invite.resident_id},
        request=request,
    )
    return ok(issue_token_pair(db, user))


@router.post("/family-applications")
def create_application(body: FamilyApplicationRequest, request: Request, db: Session = Depends(get_db)):
    """家属提交开户申请，等待机构管理员审批。"""
    organization_id = body.organization_id or settings.bootstrap_organization_id
    if not organization_id:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "缺少所属机构")

    _ensure_username_free(db, body.username)
    pending = (
        db.query(models.FamilyApplication)
        .filter(
            models.FamilyApplication.phone == body.phone,
            models.FamilyApplication.organization_id == organization_id,
            models.FamilyApplication.status == "PENDING",
        )
        .first()
    )
    if pending is not None:
        raise AppError(409, "FAMILY_APPLICATION_EXISTS", "该手机号已有待审核申请")

    app = models.FamilyApplication(
        organization_id=organization_id,
        resident_id=body.resident_id,
        applicant_name=body.applicant_name,
        phone=body.phone,
        username=body.username,
        relation=body.relation,
        note=body.note,
        status="PENDING",
    )
    db.add(app)
    db.commit()

    record(
        action="family_application.create",
        actor_role=FAMILY,
        organization_id=organization_id,
        resource_type="family_application",
        resource_id=app.application_id,
        detail={"phone": body.phone, "resident_id": body.resident_id},
        request=request,
    )
    return ok(_application_dict(app))


@router.get("/family-applications")
def list_applications(
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    query = db.query(models.FamilyApplication)
    if scope is not None:
        query = query.filter(models.FamilyApplication.organization_id == scope)
    if status:
        query = query.filter(models.FamilyApplication.status == status)
    total = query.count()
    rows = (
        query.order_by(models.FamilyApplication.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok({"items": [_application_dict(a) for a in rows], "total": total, "page": page, "page_size": page_size})


@router.post("/family-applications/{application_id}/approve")
def approve_application(
    application_id: str,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    """审批通过：生成一次性激活码（明文仅本次返回），此时尚未创建 User。"""
    app = db.query(models.FamilyApplication).filter(
        models.FamilyApplication.application_id == application_id
    ).first()
    scope = visible_organization(user)
    if app is None or (scope is not None and app.organization_id != scope):
        raise AppError(404, "FAMILY_APPLICATION_NOT_FOUND", "申请不存在")
    if app.status != "PENDING":
        raise AppError(409, "FAMILY_APPLICATION_STATE_INVALID", "仅待审核申请可审批")

    activation_code = _gen_code()
    app.activation_code_hash = _hash_code(activation_code)
    app.activation_expires_at = datetime.now(timezone.utc) + timedelta(days=3)
    app.status = "APPROVED"
    app.reviewed_by = user.user_id
    app.reviewed_at = datetime.now(timezone.utc)
    db.commit()

    record(
        action="family_application.approve",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=app.organization_id,
        resource_type="family_application",
        resource_id=app.application_id,
        request=request,
    )
    return ok(
        {
            "application_id": app.application_id,
            "username": app.username,
            "activation_code": activation_code,
            "expires_at": _to_ms(app.activation_expires_at),
        }
    )


@router.post("/family-applications/{application_id}/reject")
def reject_application(
    application_id: str,
    body: RejectRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    app = db.query(models.FamilyApplication).filter(
        models.FamilyApplication.application_id == application_id
    ).first()
    scope = visible_organization(user)
    if app is None or (scope is not None and app.organization_id != scope):
        raise AppError(404, "FAMILY_APPLICATION_NOT_FOUND", "申请不存在")
    if app.status != "PENDING":
        raise AppError(409, "FAMILY_APPLICATION_STATE_INVALID", "仅待审核申请可驳回")

    app.status = "REJECTED"
    app.reject_reason = body.reason
    app.reviewed_by = user.user_id
    app.reviewed_at = datetime.now(timezone.utc)
    db.commit()

    record(
        action="family_application.reject",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=app.organization_id,
        resource_type="family_application",
        resource_id=app.application_id,
        detail={"reason": body.reason},
        request=request,
    )
    return ok(_application_dict(app))


@router.post("/auth/activate")
def activate(body: ActivateRequest, request: Request, db: Session = Depends(get_db)):
    """家属用激活码完成建号，同时绑定照护关系并直接登录。"""
    app = (
        db.query(models.FamilyApplication)
        .filter(
            models.FamilyApplication.username == body.username,
            models.FamilyApplication.status == "APPROVED",
        )
        .order_by(models.FamilyApplication.reviewed_at.desc())
        .first()
    )
    if app is None or app.activation_code_hash != _hash_code(body.activation_code):
        raise AppError(401, "FAMILY_ACTIVATION_INVALID", "激活码无效")
    if _aware(app.activation_expires_at) is None or _aware(app.activation_expires_at) < datetime.now(timezone.utc):
        raise AppError(401, "FAMILY_ACTIVATION_EXPIRED", "激活码已过期")

    _validate_password(body.password)
    _ensure_username_free(db, body.username)

    user = _create_family_user(
        db,
        username=body.username,
        password=body.password,
        display_name=app.applicant_name,
        organization_id=app.organization_id,
        resident_id=app.resident_id,
        relation=app.relation,
        granted_by=app.reviewed_by,
    )
    app.status = "ACTIVATED"
    app.activation_code_hash = None
    db.commit()

    record(
        action="auth.activate",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="user",
        resource_id=user.user_id,
        detail={"channel": "application", "application_id": app.application_id},
        request=request,
    )
    return ok(issue_token_pair(db, user))


@router.get("/family/me/bindings")
def my_bindings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前账号的照护关系（家属用于确认自己绑定了哪些住户）。"""
    rows = (
        db.query(models.CareRelationship)
        .filter(models.CareRelationship.user_id == user.user_id)
        .all()
    )
    return ok(
        {
            "items": [
                {
                    "relationship_id": r.relationship_id,
                    "resident_id": r.resident_id,
                    "organization_id": r.organization_id,
                    "relation": r.relation,
                    "status": r.status,
                    "granted_by": r.granted_by,
                    "created_at": _to_ms(r.created_at),
                }
                for r in rows
            ]
        }
    )

class RevokeRelationshipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=256)


@router.post("/family/relationships/{relationship_id}/revoke")
def revoke_relationship(
    relationship_id: str,
    body: RevokeRelationshipRequest,
    request: Request,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    """撤销家属与住户的照护关系；撤销后家属立即失去该住户的数据范围。"""
    relationship = db.get(models.CareRelationship, relationship_id)
    scope = visible_organization(user)
    if relationship is None or (
        scope is not None and relationship.organization_id != scope
    ):
        raise AppError(404, "CARE_RELATIONSHIP_NOT_FOUND", "照护关系不存在")
    if relationship.status == "REVOKED":
        return ok({"relationship_id": relationship_id, "status": "REVOKED"})

    relationship.status = "REVOKED"
    db.commit()
    record(
        action="care_relationship.revoke",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=relationship.organization_id,
        resource_type="care_relationship",
        resource_id=relationship.relationship_id,
        detail={
            "user_id": relationship.user_id,
            "resident_id": relationship.resident_id,
            "reason": body.reason,
        },
        request=request,
    )
    return ok(
        {
            "relationship_id": relationship.relationship_id,
            "user_id": relationship.user_id,
            "resident_id": relationship.resident_id,
            "status": "REVOKED",
        }
    )

class FamilyAccountCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resident_id: str
    username: str = Field(min_length=1, max_length=64)
    password: str
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=128)
    relation: str = "FAMILY"


def _binding_dict(
    relationship: models.CareRelationship,
    resident_names: dict[str, str],
) -> dict:
    return {
        "relationship_id": relationship.relationship_id,
        "resident_id": relationship.resident_id,
        "resident_name": resident_names.get(relationship.resident_id),
        "relation": relationship.relation,
        "status": relationship.status,
        "created_at": _to_ms(relationship.created_at),
    }


@router.get("/family/accounts")
def list_family_accounts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = None,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    """机构管理员查看本组织家属账号及其住户绑定，用于 PC 端家属管理页。"""
    scope = visible_organization(user)
    query = db.query(User).filter(User.role == FAMILY)
    if scope is not None:
        query = query.filter(User.organization_id == scope)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        query = query.filter(or_(User.username.like(like), User.display_name.like(like)))

    total = query.count()
    rows = (
        query.order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    user_ids = [row.user_id for row in rows]
    relationships = (
        db.query(models.CareRelationship)
        .filter(models.CareRelationship.user_id.in_(user_ids))
        .all()
        if user_ids
        else []
    )
    resident_ids = {item.resident_id for item in relationships}
    resident_names = (
        {
            item.resident_id: item.name
            for item in db.query(models.Resident)
            .filter(models.Resident.resident_id.in_(resident_ids))
            .all()
        }
        if resident_ids
        else {}
    )
    grouped: dict[str, list[dict]] = {}
    for item in relationships:
        grouped.setdefault(item.user_id, []).append(_binding_dict(item, resident_names))

    return ok(
        {
            "items": [
                {
                    "user_id": row.user_id,
                    "username": row.username,
                    "display_name": row.display_name,
                    "organization_id": row.organization_id,
                    "is_active": row.is_active,
                    "created_at": _to_ms(row.created_at),
                    "bindings": grouped.get(row.user_id, []),
                }
                for row in rows
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("/family/accounts", status_code=201)
def create_family_account(
    body: FamilyAccountCreateRequest,
    request: Request,
    user: User = Depends(require_roles(ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    """机构管理员在 PC 端直接创建家属账号并绑定住户，无需邀请码/激活码。

    只允许机构管理员：系统管理员负责建机构与机构管理员，不直接处理机构业务。
    """
    scope = visible_organization(user)
    resident = db.get(models.Resident, body.resident_id)
    if (
        resident is None
        or resident.status != "ACTIVE"
        or (scope is not None and resident.organization_id != scope)
    ):
        raise AppError(404, "RESIDENT_NOT_FOUND", "住户不存在")

    _validate_password(body.password)
    _ensure_username_free(db, body.username)

    created = _create_family_user(
        db,
        username=body.username,
        password=body.password,
        display_name=body.display_name or body.username,
        organization_id=resident.organization_id,
        resident_id=resident.resident_id,
        relation=body.relation or "FAMILY",
        granted_by=user.user_id,
        email=body.email,
    )
    db.commit()
    db.refresh(created)

    relationship = (
        db.query(models.CareRelationship)
        .filter(
            models.CareRelationship.user_id == created.user_id,
            models.CareRelationship.resident_id == resident.resident_id,
        )
        .first()
    )
    record(
        action="family.account.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=resident.organization_id,
        resource_type="user",
        resource_id=created.user_id,
        detail={"resident_id": resident.resident_id, "relation": body.relation},
        request=request,
    )

    return ok(
        {
            "user": {
                "user_id": created.user_id,
                "username": created.username,
                "display_name": created.display_name,
                "role": created.role,
                "organization_id": created.organization_id,
                "is_active": created.is_active,
                "created_at": _to_ms(created.created_at),
            },
            "binding": _binding_dict(relationship, {resident.resident_id: resident.name})
            if relationship is not None
            else None,
        }
    )
