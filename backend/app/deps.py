"""认证与授权依赖。

五层模型中的 ①②③ 在此落地：
  ① 认证：Bearer Access Token -> 查库校验用户状态（停用/降权立即生效）
  ② 角色：require_roles(...) 按权限矩阵限定动作
  ③ 归属：visible_organization 过滤列表；ensure_resource_access 校验单资源
"""
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .errors import AppError
from .models import CareRelationship, RevokedToken, User
from .security import decode_token

bearer_scheme = HTTPBearer(auto_error=False)

SYSTEM_ADMIN = "SYSTEM_ADMIN"
ORGANIZATION_ADMIN = "ORGANIZATION_ADMIN"
CARE_STAFF = "CARE_STAFF"
FAMILY = "FAMILY"
VIEWER = "VIEWER"

ALL_ROLES = {SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF, FAMILY, VIEWER}
# 可查看业务数据的角色；FAMILY 需叠加 care_relationship 住户范围（见 bound_resident_ids）
DATA_READ_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF, VIEWER, FAMILY)
# 设备台账不对家属开放：家属只关心绑定住户的事件与告警
DEVICE_READ_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF, VIEWER)
ALARM_ACTION_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF)
DEVICE_COMMAND_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)


def authenticate_token(db: Session, token: str) -> tuple[dict, User]:
    """校验 Access Token 并回查用户。WebSocket 建连复用同一逻辑。"""
    payload = decode_token(token)
    if payload.get("type") != "access":
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 类型不匹配")
    if db.get(RevokedToken, payload.get("jti", "")) is not None:
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 无效或已被吊销")

    user = db.get(User, payload.get("sub", ""))
    if user is None:
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 无效或已被吊销")
    if not user.is_active:
        raise AppError(403, "AUTH_ACCOUNT_DISABLED", "账号已停用")
    return payload, user


def get_current_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> dict:
    if credentials is None:
        raise AppError(401, "AUTH_UNAUTHORIZED", "未携带有效凭证")
    return authenticate_token(db, credentials.credentials)[0]


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise AppError(401, "AUTH_UNAUTHORIZED", "未携带有效凭证")
    return authenticate_token(db, credentials.credentials)[1]


def require_roles(*roles: str):
    """角色白名单依赖。角色匹配 ≠ 有权访问，仍需配合归属校验。"""

    def _guard(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise AppError(403, "AUTH_FORBIDDEN", "无权执行该操作")
        return user

    return _guard


def visible_organization(user: User) -> str | None:
    """返回用户可见的组织 ID；None 表示全局可见（仅系统管理员）。"""
    if user.role == SYSTEM_ADMIN:
        return None
    if user.organization_id is None:
        raise AppError(403, "AUTH_FORBIDDEN", "账号未归属组织")
    return user.organization_id


def ensure_resource_access(user: User, organization_id: str | None) -> None:
    """单资源归属校验。跨组织按 404 返回，避免通过状态码探测资源存在性。"""
    scope = visible_organization(user)
    if scope is None:
        return
    if organization_id != scope:
        raise AppError(404, "AUTH_RESOURCE_NOT_FOUND", "资源不存在或不可见")


def ensure_can_read_data(user: User) -> None:
    """兼容旧调用点：FAMILY 已改为按照护关系收敛，不再直接拒绝。"""
    return None


def bound_resident_ids(db: Session, user: User) -> list[str]:
    """FAMILY 可见的住户集合。非 FAMILY 角色不适用该过滤。"""
    rows = (
        db.query(CareRelationship.resident_id)
        .filter(
            CareRelationship.user_id == user.user_id,
            CareRelationship.status == "ACTIVE",
        )
        .all()
    )
    return [row[0] for row in rows]
