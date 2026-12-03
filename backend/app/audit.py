"""审计写入。

设计约束：
- 审计必须独立于业务事务（主事务回滚不丢审计），因此自开会话提交。
- 审计失败不能影响业务响应，只记录错误日志。
- 拒绝事件由统一异常处理调用 record_denied，覆盖 P-16 的「所有拒绝都要留痕」。
"""
import logging
import time

import jwt
from fastapi import Request

from .config import settings
from .db import SessionLocal
from .models import AuditLog
from .trace import current_trace_id

logger = logging.getLogger(__name__)


def _client_ip(request: Request | None) -> str | None:
    if request is None or request.client is None:
        return None
    return request.client.host


# 控制台按自身形态声明，Edge 采集端使用设备令牌；只接受白名单，避免任意值污染审计
CLIENT_TYPES = {"console-pc", "console-mobile", "edge-agent"}


def _client_type(request: Request | None) -> str | None:
    if request is None:
        return None
    value = (request.headers.get("x-client-type") or "").strip().lower()
    return value if value in CLIENT_TYPES else None


def record(
    *,
    action: str,
    result: str = "SUCCESS",
    actor_user_id: str | None = None,
    actor_role: str | None = None,
    organization_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    detail: dict | None = None,
    request: Request | None = None,
    trace_id: str | None = None,
) -> None:
    try:
        with SessionLocal() as db:
            db.add(
                AuditLog(
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    organization_id=organization_id,
                    action=(action or "")[:64],
                    resource_type=resource_type,
                    resource_id=resource_id,
                    result=result,
                    occurred_at=int(time.time() * 1000),
                    trace_id=trace_id or current_trace_id(),
                    client_ip=_client_ip(request),
                    client_type=_client_type(request),
                    detail=detail,
                )
            )
            db.commit()
    except Exception:  # 审计失败不得影响主流程
        logger.exception("审计写入失败：action=%s", action)


def _actor_from_token(token: str) -> tuple[str | None, str | None, str | None]:
    """尽力解析令牌身份；令牌无效时返回空，用于记录「未认证的拒绝」。"""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"verify_exp": False},
        )
    except Exception:
        return None, None, None
    return payload.get("sub"), payload.get("role"), payload.get("org")


def record_denied(
    request: Request, code: str, status_code: int, resource_type: str | None = None
) -> None:
    actor_user_id = actor_role = organization_id = None
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        actor_user_id, actor_role, organization_id = _actor_from_token(header[7:].strip())

    path = request.url.path
    record(
        action=f"{request.method} {path}",
        result="DENIED",
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        organization_id=organization_id,
        resource_type=resource_type,
        detail={
            "code": code,
            "status": status_code,
            "path": path,
            "query": str(request.url.query),
        },
        request=request,
    )
