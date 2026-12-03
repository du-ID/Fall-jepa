"""告警规则与升级策略。

按机构维护「什么等级/风险触发告警、多久内抑制重复、多久未确认升级给谁」。
不提供物理删除，停用用 status=INACTIVE；跨机构统一 404。
"""
from datetime import datetime, timezone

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
from ..serializers import alarm_rule_dict

router = APIRouter(tags=["alarm_rule"], prefix="/alarm-rules")

ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)
RISK_LEVELS = {"WARNING", "CRITICAL"}
ESCALATE_ROLES = {"ORGANIZATION_ADMIN", "SYSTEM_ADMIN"}
STATUSES = {"ACTIVE", "INACTIVE"}


class EscalationLevel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    after_seconds: int = Field(ge=0, le=86400)
    target_role: str = "ORGANIZATION_ADMIN"


class AlarmRuleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)
    organization_id: str | None = None
    risk_level: str
    min_risk: float = Field(default=0.0, ge=0, le=1)
    cooldown_seconds: int = Field(default=300, ge=0, le=86400)
    sustained_seconds: int | None = Field(default=None, ge=0, le=3600)
    sustained_min_hit_ratio: float = Field(default=1.0, ge=0, le=1)
    escalate_after_seconds: int | None = Field(default=120, ge=0, le=86400)
    escalate_to_role: str = "ORGANIZATION_ADMIN"
    escalation_levels: list[EscalationLevel] | None = Field(default=None, max_length=5)
    status: str = "ACTIVE"


class AlarmRuleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=64)
    risk_level: str | None = None
    min_risk: float | None = Field(default=None, ge=0, le=1)
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)
    sustained_seconds: int | None = Field(default=None, ge=0, le=3600)
    sustained_min_hit_ratio: float | None = Field(default=None, ge=0, le=1)
    escalate_after_seconds: int | None = Field(default=None, ge=0, le=86400)
    escalate_to_role: str | None = None
    escalation_levels: list[EscalationLevel] | None = Field(default=None, max_length=5)
    status: str | None = None


def _validate_fields(changes: dict) -> None:
    if "risk_level" in changes and changes["risk_level"] not in RISK_LEVELS:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "触发等级取值不合法，可选值：WARNING / CRITICAL")
    if "status" in changes and changes["status"] not in STATUSES:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "状态取值不合法，可选值：ACTIVE / INACTIVE")
    if "escalate_to_role" in changes and changes["escalate_to_role"] not in ESCALATE_ROLES:
        raise AppError(
            422,
            "COMMON_VALIDATION_FAILED",
            "升级角色取值不合法，可选值：ORGANIZATION_ADMIN / SYSTEM_ADMIN",
        )
    levels = changes.get("escalation_levels")
    if levels is not None:
        last_after = -1
        for level in levels:
            role = level.get("target_role")
            if role not in ESCALATE_ROLES:
                raise AppError(
                    422,
                    "COMMON_VALIDATION_FAILED",
                    "升级角色取值不合法，可选值：ORGANIZATION_ADMIN / SYSTEM_ADMIN",
                )
            after = int(level.get("after_seconds") or 0)
            if after < last_after:
                raise AppError(422, "COMMON_VALIDATION_FAILED", "升级时限必须按级别递增")
            last_after = after


def _ensure_name_free(
    db: Session, organization_id: str, name: str, exclude: str | None = None
) -> None:
    query = db.query(models.AlarmRule).filter(
        models.AlarmRule.organization_id == organization_id,
        models.AlarmRule.name == name,
    )
    if exclude:
        query = query.filter(models.AlarmRule.rule_id != exclude)
    if query.first() is not None:
        raise AppError(409, "ALARM_RULE_NAME_TAKEN", "本机构已存在同名告警规则")


def _load_rule(db: Session, user: User, rule_id: str) -> models.AlarmRule:
    rule = db.query(models.AlarmRule).filter(models.AlarmRule.rule_id == rule_id).first()
    scope = visible_organization(user)
    if rule is None or (scope is not None and rule.organization_id != scope):
        raise AppError(404, "ALARM_RULE_NOT_FOUND", "告警规则不存在")
    return rule


def _organization_names(db: Session, rules: list[models.AlarmRule]) -> dict[str, str]:
    ids = {rule.organization_id for rule in rules}
    if not ids:
        return {}
    return {
        org.organization_id: org.name
        for org in db.query(models.Organization)
        .filter(models.Organization.organization_id.in_(ids))
        .all()
    }


@router.get("")
def list_alarm_rules(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    status: str | None = None,
    risk_level: str | None = None,
    keyword: str | None = None,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)
    query = db.query(models.AlarmRule)
    if scope is not None:
        query = query.filter(models.AlarmRule.organization_id == scope)
    elif organization_id:
        query = query.filter(models.AlarmRule.organization_id == organization_id)
    if status:
        query = query.filter(models.AlarmRule.status == status)
    if risk_level:
        query = query.filter(models.AlarmRule.risk_level == risk_level)
    if keyword:
        query = query.filter(models.AlarmRule.name.contains(keyword))

    total = query.count()
    rows = (
        query.order_by(models.AlarmRule.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    names = _organization_names(db, rows)
    items = []
    for row in rows:
        item = alarm_rule_dict(row)
        item["organization_name"] = names.get(row.organization_id)
        items.append(item)
    return ok({"items": items, "total": total, "page": page, "page_size": page_size})


@router.post("")
def create_alarm_rule(
    body: AlarmRuleCreateRequest,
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

    changes = body.model_dump()
    changes.pop("organization_id", None)
    changes["name"] = changes["name"].strip()
    _validate_fields(changes)
    _ensure_name_free(db, organization_id, changes["name"])

    rule = models.AlarmRule(organization_id=organization_id, **changes)
    db.add(rule)
    db.commit()
    db.refresh(rule)

    record(
        action="alarm_rule.create",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=organization_id,
        resource_type="alarm_rule",
        resource_id=rule.rule_id,
        detail={
            "name": rule.name,
            "risk_level": rule.risk_level,
            "min_risk": rule.min_risk,
            "cooldown_seconds": rule.cooldown_seconds,
            "sustained_seconds": rule.sustained_seconds,
            "escalate_after_seconds": rule.escalate_after_seconds,
            "escalate_to_role": rule.escalate_to_role,
        },
        request=request,
    )
    return ok(alarm_rule_dict(rule))


@router.get("/{rule_id}")
def get_alarm_rule(
    rule_id: str,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    return ok(alarm_rule_dict(_load_rule(db, user, rule_id)))


@router.patch("/{rule_id}")
def update_alarm_rule(
    rule_id: str,
    body: AlarmRuleUpdateRequest,
    request: Request,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    rule = _load_rule(db, user, rule_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "至少需要提供一个待更新字段")
    _validate_fields(changes)
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
        _ensure_name_free(db, rule.organization_id, changes["name"], exclude=rule.rule_id)

    for field, value in changes.items():
        setattr(rule, field, value)
    rule.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(rule)

    record(
        action="alarm_rule.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=rule.organization_id,
        resource_type="alarm_rule",
        resource_id=rule.rule_id,
        detail={"fields": sorted(changes.keys()), "status": rule.status},
        request=request,
    )
    return ok(alarm_rule_dict(rule))
