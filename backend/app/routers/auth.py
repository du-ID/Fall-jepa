"""认证接口：登录、刷新、退出。

凭证为 JWT 双令牌：Access 短时有效，Refresh 支持轮换；Refresh 复用会被识别并
撤销该用户全部 Refresh Token。退出同时吊销当前 Access 与该用户全部 Refresh。
"""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict

from ..audit import record
from ..db import get_db
from ..errors import AppError
from ..models import User
from ..response import ok
from ..security import (
    issue_token_pair,
    revoke_access_token,
    revoke_all_refresh_tokens,
    rotate_refresh_token,
    verify_password,
)
from ..deps import get_current_payload
from sqlalchemy.orm import Session

router = APIRouter(tags=["auth"], prefix="/auth")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: str


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    # 统一错误消息，避免通过差异提示枚举账号
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError(401, "AUTH_UNAUTHORIZED", "用户名或密码错误")
    if not user.is_active:
        raise AppError(403, "AUTH_ACCOUNT_DISABLED", "账号已停用")

    record(
        action="auth.login",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="user",
        resource_id=user.user_id,
        detail={"username": user.username},
        request=request,
    )
    return ok(issue_token_pair(db, user))


@router.post("/refresh")
def refresh(body: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    pair = rotate_refresh_token(db, body.refresh_token)
    record(
        action="auth.refresh",
        actor_user_id=pair["user"]["user_id"],
        actor_role=pair["user"]["role"],
        organization_id=pair["user"]["organization_id"],
        resource_type="token",
        request=request,
    )
    return ok(pair)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    payload: dict = Depends(get_current_payload),
    db: Session = Depends(get_db),
):
    revoke_access_token(db, payload)
    revoke_all_refresh_tokens(db, payload["sub"])
    record(
        action="auth.logout",
        actor_user_id=payload["sub"],
        actor_role=payload.get("role"),
        organization_id=payload.get("org"),
        resource_type="token",
        request=request,
    )
    return Response(status_code=204)
