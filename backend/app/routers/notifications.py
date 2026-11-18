"""通知与移动推送接口。

- 推送 Token 由 App 注册 / 解绑，同一用户可多设备，Token 全局唯一；
- 通知列表只返回当前账号自己的通知，家属天然按照护关系收敛；
- 偏好 / 免打扰只影响推送，站内通知始终可见；
- 回执接口由推送服务商回调，用共享密钥校验，不接受用户令牌。
"""
from datetime import datetime, timezone
from typing import Literal
import json
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models, notification_service
from ..audit import record
from ..config import settings
from ..db import get_db
from ..deps import (
    ensure_resource_access,
    get_current_user,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..response import ok
from ..serializers import (
    notification_dict,
    notification_preference_dict,
    push_token_dict,
)

router = APIRouter(tags=["notifications"])

PUSH_FAILURE = "PUSH_SECRET_INVALID"
# 运维视图与重发属于管理动作，护理人员只能看自己的通知
PUSH_ADMIN_ROLES = ("SYSTEM_ADMIN", "ORGANIZATION_ADMIN")


class PushTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=8, max_length=256)
    platform: Literal["ANDROID", "IOS", "HARMONYOS", "WEB"] = "ANDROID"
    app_version: str | None = Field(default=None, max_length=32)


class ReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_message_id: str = Field(min_length=1, max_length=64)
    status: Literal["ACCEPTED", "DELIVERED", "FAILED"]
    error: str | None = Field(default=None, max_length=250)


class PreferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    muted_types: list[Literal["ALARM_CREATED", "ALARM_ESCALATED", "DEVICE_OFFLINE", "APP_UPDATE"]] = Field(
        default_factory=list
    )
    muted_levels: list[Literal["CRITICAL", "WARNING", "SAFE"]] = Field(default_factory=list)
    quiet_start_hour: int | None = Field(default=None, ge=0, le=23)
    quiet_end_hour: int | None = Field(default=None, ge=0, le=23)

    @model_validator(mode="after")
    def _check_quiet_pair(self):
        if (self.quiet_start_hour is None) != (self.quiet_end_hour is None):
            raise ValueError("免打扰起止小时需同时设置或同时清空")
        return self


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/push-tokens", status_code=201)
def register_push_token(
    payload: PushTokenRequest,
    request: Request,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """注册或刷新推送 Token。Token 归属其他账号时拒绝，避免跨用户串推。"""
    now = _now()
    token = db.query(models.PushToken).filter(models.PushToken.token == payload.token).first()
    if token is not None and token.user_id != user.user_id:
        raise AppError(409, "PUSH_TOKEN_CONFLICT", "该推送 Token 已绑定其他账号")

    if token is None:
        token = models.PushToken(
            token_id=str(uuid.uuid4()),
            user_id=user.user_id,
            token=payload.token,
            platform=payload.platform,
            app_version=payload.app_version,
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
        db.add(token)
    else:
        # 重装 / 刷新 Token 后重新激活，方便失效 Token 恢复使用
        token.platform = payload.platform
        token.app_version = payload.app_version
        token.status = "ACTIVE"
        token.updated_at = now
    db.commit()
    record(
        action="push_token.register",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="push_token",
        resource_id=token.token_id,
        detail={"platform": token.platform},
        request=request,
    )
    return ok(push_token_dict(token))


@router.get("/push-tokens")
def list_push_tokens(
    user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    tokens = (
        db.query(models.PushToken)
        .filter(models.PushToken.user_id == user.user_id)
        .order_by(models.PushToken.updated_at.desc())
        .all()
    )
    return ok({"items": [push_token_dict(item) for item in tokens], "total": len(tokens)})


@router.get("/notification-preferences")
def get_notification_preferences(
    user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """读取当前账号的推送偏好；未设置过返回空默认值。"""
    return ok(
        notification_preference_dict(
            notification_service.preference_for(db, user.user_id), user.user_id
        )
    )


@router.put("/notification-preferences")
def update_notification_preferences(
    payload: PreferenceRequest,
    request: Request,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """更新静音类型 / 静音等级 / 免打扰时段。只影响推送，站内通知不受影响。"""
    pref = notification_service.preference_for(db, user.user_id)
    if pref is None:
        pref = models.NotificationPreference(user_id=user.user_id, updated_at=_now())
        db.add(pref)
    pref.muted_types = sorted(set(payload.muted_types))
    pref.muted_levels = sorted(set(payload.muted_levels))
    pref.quiet_start_hour = payload.quiet_start_hour
    pref.quiet_end_hour = payload.quiet_end_hour
    pref.updated_at = _now()
    db.commit()
    record(
        action="notification.preference.update",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="notification_preference",
        resource_id=user.user_id,
        detail={
            "muted_types": pref.muted_types,
            "muted_levels": pref.muted_levels,
            "quiet_start_hour": pref.quiet_start_hour,
            "quiet_end_hour": pref.quiet_end_hour,
        },
        request=request,
    )
    return ok(notification_preference_dict(pref, user.user_id))


@router.delete("/push-tokens/{token_id}")
def revoke_push_token(
    token_id: str,
    request: Request,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = db.get(models.PushToken, token_id)
    if token is None or token.user_id != user.user_id:
        raise AppError(404, "AUTH_RESOURCE_NOT_FOUND", "推送 Token 不存在")
    token.status = "REVOKED"
    token.updated_at = _now()
    db.commit()
    record(
        action="push_token.revoke",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="push_token",
        resource_id=token.token_id,
        request=request,
    )
    return ok(push_token_dict(token))


@router.get("/notifications")
def list_notifications(
    status: str | None = Query(default=None, description="PENDING/ACCEPTED/DELIVERED/CLICKED/FAILED/SKIPPED"),
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(models.Notification).filter(models.Notification.user_id == user.user_id)
    if status:
        query = query.filter(models.Notification.delivery_status == status)
    if unread_only:
        query = query.filter(models.Notification.read_at.is_(None))
    total = query.count()
    rows = (
        query.order_by(models.Notification.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    unread = (
        db.query(models.Notification)
        .filter(
            models.Notification.user_id == user.user_id,
            models.Notification.read_at.is_(None),
        )
        .count()
    )
    return ok(
        {
            "items": [notification_dict(item) for item in rows],
            "total": total,
            "unread": unread,
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/notifications/unread-count")
def unread_count(
    user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    count = (
        db.query(models.Notification)
        .filter(
            models.Notification.user_id == user.user_id,
            models.Notification.read_at.is_(None),
        )
        .count()
    )
    return ok({"unread": count})


@router.post("/notifications/{notification_id}/read")
def mark_read(
    notification_id: str,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.get(models.Notification, notification_id)
    if item is None or item.user_id != user.user_id:
        raise AppError(404, "AUTH_RESOURCE_NOT_FOUND", "通知不存在")
    if item.read_at is None:
        item.read_at = _now()
        item.updated_at = _now()
        db.commit()
    return ok(notification_dict(item))


@router.post("/notifications/read-all")
def mark_all_read(
    user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    now = _now()
    updated = (
        db.query(models.Notification)
        .filter(
            models.Notification.user_id == user.user_id,
            models.Notification.read_at.is_(None),
        )
        .update({models.Notification.read_at: now, models.Notification.updated_at: now})
    )
    db.commit()
    return ok({"updated": updated})


@router.post("/notifications/{notification_id}/click")
def click_notification(
    notification_id: str,
    request: Request,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """用户点击系统通知：记录 CLICKED 并顺带置已读。"""
    item = db.get(models.Notification, notification_id)
    if item is None or item.user_id != user.user_id:
        raise AppError(404, "AUTH_RESOURCE_NOT_FOUND", "通知不存在")
    notification_service.mark_clicked(db, item)
    db.commit()
    record(
        action="notification.click",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="notification",
        resource_id=item.notification_id,
        request=request,
    )
    return ok(notification_dict(item))


@router.post("/notifications/{notification_id}/resend")
def resend_notification(
    notification_id: str,
    request: Request,
    user: models.User = Depends(require_roles(*PUSH_ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    """重发通知：清空旧投递行并回到 PENDING，下一轮派发会按当前 Token 重新扇出。"""
    item = db.get(models.Notification, notification_id)
    if item is None:
        raise AppError(404, "AUTH_RESOURCE_NOT_FOUND", "通知不存在")
    ensure_resource_access(user, item.organization_id)

    db.query(models.NotificationDelivery).filter(
        models.NotificationDelivery.notification_id == item.notification_id
    ).delete(synchronize_session=False)
    now = _now()
    item.delivery_status = "PENDING"
    item.channel = notification_service.CHANNEL_PUSH
    item.attempts = 0
    item.error = None
    item.push_token_id = None
    item.provider_message_id = None
    item.sent_at = None
    item.delivered_at = None
    item.next_retry_at = None
    item.updated_at = now
    db.commit()
    record(
        action="notification.resend",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="notification",
        resource_id=item.notification_id,
        request=request,
    )
    return ok(notification_dict(item))


@router.post("/push/receipts")
def push_receipt(
    payload: ReceiptRequest,
    x_push_secret: str | None = Header(default=None, alias="X-Push-Secret"),
    db: Session = Depends(get_db),
):
    """服务商送达回执。只认共享密钥，不接受用户令牌，幂等且不倒退状态。"""
    if x_push_secret != settings.push_secret:
        raise AppError(403, PUSH_FAILURE, "推送服务密钥不匹配")

    if payload.status == "ACCEPTED":
        return ok({"provider_message_id": payload.provider_message_id, "updated": False})

    item = notification_service.apply_receipt(
        db, payload.provider_message_id, payload.status, payload.error
    )
    if item is None:
        raise AppError(404, "PUSH_MESSAGE_NOT_FOUND", "未找到对应的通知消息")
    db.commit()
    return ok(notification_dict(item))


class HuaweiReceiptStatus(BaseModel):
    """华为回执单条状态；extra=allow 兼容华为后续新增字段。"""

    model_config = ConfigDict(extra="allow")
    status: int
    msgId: str | None = None
    data: str | None = None


class HuaweiReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    statuses: list[HuaweiReceiptStatus] = Field(default_factory=list)


def _huawei_receipt_status(status: int) -> tuple[str, str | None]:
    """华为 status=0 表示成功送达，其余按失败处理。"""
    if status == 0:
        return "DELIVERED", None
    return "FAILED", f"华为回执状态 {status}"


@router.post("/push/huawei/receipts")
def huawei_push_receipt(
    payload: HuaweiReceiptRequest,
    token: str | None = Query(default=None),
    x_push_secret: str | None = Header(default=None, alias="X-Push-Secret"),
    db: Session = Depends(get_db),
):
    """华为 Push Kit 送达回执。

    AGC 回调无法附加自定义 Header，因此支持 URL 上的 token 或 X-Push-Secret；
    msgId 与发送时 requestId 不一定一致，优先用 data 中回传的 notification_id 关联。
    """
    provided = x_push_secret or token
    if provided != settings.push_secret:
        raise AppError(403, PUSH_FAILURE, "推送服务密钥不匹配")

    updated = 0
    for item in payload.statuses:
        status, error = _huawei_receipt_status(item.status)
        notification_id = None
        if item.data:
            try:
                parsed = json.loads(item.data)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                notification_id = parsed.get("notification_id")

        result = None
        if notification_id:
            result = notification_service.apply_receipt_by_notification(
                db, str(notification_id), status, error
            )
        elif item.msgId:
            result = notification_service.apply_receipt(db, item.msgId, status, error)
        if result is not None:
            updated += 1

    db.commit()
    return ok({"updated": updated})


@router.get("/push/stats")
def push_stats(
    user: models.User = Depends(require_roles(*PUSH_ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    """推送运维视图：通知 / 投递 / Token 分组计数与失败率，按组织收敛。"""
    scope = visible_organization(user)

    nq = db.query(models.Notification)
    if scope:
        nq = nq.filter(models.Notification.organization_id == scope)
    notify_by_status = {
        row[0]: row[1]
        for row in nq.with_entities(
            models.Notification.delivery_status, func.count()
        )
        .group_by(models.Notification.delivery_status)
        .all()
    }
    notify_by_type = {
        row[0]: row[1]
        for row in nq.with_entities(models.Notification.notification_type, func.count())
        .group_by(models.Notification.notification_type)
        .all()
    }
    unread = nq.filter(models.Notification.read_at.is_(None)).count()

    dq = db.query(models.NotificationDelivery).join(
        models.Notification,
        models.Notification.notification_id == models.NotificationDelivery.notification_id,
    )
    if scope:
        dq = dq.filter(models.Notification.organization_id == scope)
    delivery_by_status = {
        row[0]: row[1]
        for row in dq.with_entities(models.NotificationDelivery.status, func.count())
        .group_by(models.NotificationDelivery.status)
        .all()
    }
    delivery_total = sum(delivery_by_status.values())
    failed = delivery_by_status.get("FAILED", 0)
    retrying = dq.filter(
        models.NotificationDelivery.status == "FAILED",
        models.NotificationDelivery.next_retry_at.is_not(None),
    ).count()

    tq = db.query(models.PushToken).join(
        models.User, models.User.user_id == models.PushToken.user_id
    )
    if scope:
        tq = tq.filter(models.User.organization_id == scope)
    token_by_status = {
        row[0]: row[1]
        for row in tq.with_entities(models.PushToken.status, func.count())
        .group_by(models.PushToken.status)
        .all()
    }
    active_users = (
        tq.filter(models.PushToken.status == "ACTIVE")
        .with_entities(func.count(func.distinct(models.PushToken.user_id)))
        .scalar()
        or 0
    )

    return ok(
        {
            "notifications": {
                "total": sum(notify_by_status.values()),
                "unread": unread,
                "by_status": notify_by_status,
                "by_type": notify_by_type,
            },
            "deliveries": {
                "total": delivery_total,
                "by_status": delivery_by_status,
                "failure_rate": round(failed / delivery_total, 4) if delivery_total else 0.0,
                "retrying": retrying,
            },
            "tokens": {
                "active": token_by_status.get("ACTIVE", 0),
                "by_status": token_by_status,
                "active_users": active_users,
            },
            "generated_at": int(_now().timestamp() * 1000),
        }
    )
