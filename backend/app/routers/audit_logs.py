"""审计日志查询。

权限矩阵 `audit.read`：SYSTEM_ADMIN 全局、ORGANIZATION_ADMIN 仅本组织，其余角色拒绝。
查询本身也会留痕，防止审计记录被无声查看。
"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from .. import models
from ..audit import record
from ..db import get_db
from ..deps import ORGANIZATION_ADMIN, SYSTEM_ADMIN, require_roles, visible_organization
from ..models import User
from ..response import ok
from ..serializers import audit_dict

router = APIRouter(tags=["audit"], prefix="/audit-logs")


@router.get("")
def list_audit_logs(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    action: str | None = None,
    result: str | None = None,
    actor_user_id: str | None = None,
    resource_type: str | None = None,
    from_: int | None = Query(None, alias="from"),
    to: int | None = None,
    user: User = Depends(require_roles(SYSTEM_ADMIN, ORGANIZATION_ADMIN)),
    db: Session = Depends(get_db),
):
    scope = visible_organization(user)

    query = db.query(models.AuditLog)
    if scope is not None:
        query = query.filter(models.AuditLog.organization_id == scope)
    if action:
        query = query.filter(models.AuditLog.action == action)
    if result:
        query = query.filter(models.AuditLog.result == result)
    if actor_user_id:
        query = query.filter(models.AuditLog.actor_user_id == actor_user_id)
    if resource_type:
        query = query.filter(models.AuditLog.resource_type == resource_type)
    if from_ is not None:
        query = query.filter(models.AuditLog.occurred_at >= from_)
    if to is not None:
        query = query.filter(models.AuditLog.occurred_at <= to)

    total = query.count()
    rows = (
        query.order_by(models.AuditLog.occurred_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    record(
        action="audit.read",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=scope,
        resource_type="audit_log",
        detail={"total": total, "page": page, "filters": {"action": action, "result": result}},
        request=request,
    )

    return ok(
        {
            "items": [audit_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )
