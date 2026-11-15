"""认证原语：密码哈希、JWT 签发/校验、Refresh Token 轮换。

密码用标准库 PBKDF2-HMAC-SHA256（不引入额外密码库），格式：
    pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>
JWT 用 PyJWT，HS256。密钥来自配置，禁止硬编码在代码中。
"""
import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy.orm import Session

from .config import settings
from .errors import AppError
from .models import RefreshToken, RevokedToken, User

_PBKDF2_ITERATIONS = 120_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored.split("$")
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _encode(user: User, token_type: str, jti: str, ttl: timedelta) -> str:
    now = _now()
    payload = {
        "sub": user.user_id,
        "role": user.role,
        "org": user.organization_id,
        "type": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """解码并校验签名/过期，失败统一转 AUTH_TOKEN_INVALID。"""
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError:
        raise AppError(401, "AUTH_TOKEN_EXPIRED", "Access Token 已过期，请刷新")
    except jwt.InvalidTokenError:
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 无效或已被吊销")


def issue_token_pair(db: Session, user: User) -> dict:
    """签发 Access + Refresh，并把 Refresh 的 jti 登记入库以便轮换/吊销。"""
    access_jti = str(uuid.uuid4())
    refresh_jti = str(uuid.uuid4())
    access_ttl = timedelta(minutes=settings.access_token_ttl_minutes)
    refresh_ttl = timedelta(days=settings.refresh_token_ttl_days)

    db.add(
        RefreshToken(
            jti=refresh_jti,
            user_id=user.user_id,
            expires_at=_now() + refresh_ttl,
        )
    )
    db.commit()

    return {
        "access_token": _encode(user, "access", access_jti, access_ttl),
        "refresh_token": _encode(user, "refresh", refresh_jti, refresh_ttl),
        "expires_in": int(access_ttl.total_seconds()),
        "user": user_summary(user),
    }


def rotate_refresh_token(db: Session, refresh_token: str) -> dict:
    """校验 Refresh Token 并轮换；检测到复用则撤销该用户全部 Refresh Token。"""
    payload = decode_token(refresh_token)
    if payload.get("type") != "refresh":
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 类型不匹配")

    jti = payload.get("jti")
    record = db.get(RefreshToken, jti) if jti else None
    if record is None:
        raise AppError(401, "AUTH_TOKEN_INVALID", "Token 无效或已被吊销")
    if record.revoked:
        db.query(RefreshToken).filter(
            RefreshToken.user_id == record.user_id, RefreshToken.revoked.is_(False)
        ).update({"revoked": True})
        db.commit()
        raise AppError(401, "AUTH_REFRESH_REUSED", "Refresh Token 已被使用，请重新登录")

    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise AppError(403, "AUTH_ACCOUNT_DISABLED", "账号已停用")

    new_pair = issue_token_pair(db, user)
    new_jti = decode_token(new_pair["refresh_token"])["jti"]
    record.revoked = True
    record.replaced_by = new_jti
    db.commit()
    return new_pair


def revoke_access_token(db: Session, payload: dict) -> None:
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return
    if db.get(RevokedToken, jti) is None:
        db.add(
            RevokedToken(
                jti=jti,
                expires_at=datetime.fromtimestamp(exp, timezone.utc),
            )
        )
    db.commit()


def revoke_all_refresh_tokens(db: Session, user_id: str) -> None:
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id, RefreshToken.revoked.is_(False)
    ).update({"revoked": True})
    db.commit()


def user_summary(user: User) -> dict:
    return {
        "user_id": user.user_id,
        "display_name": user.display_name or user.username,
        "role": user.role,
        "organization_id": user.organization_id,
    }
