"""通知与移动推送：接收人计算、Outbox 落库、后台派发与回执状态机。

设计要点（与 cloud_information_flow.md 对齐）：
- 业务事务内只写 notifications 行（Outbox），提交后由后台任务投递，进程重启不丢任务；
- 发送状态区分「服务商接受 / 设备送达 / 用户点击」，业务确认仍记在告警处置动作里；
- 接收人 = 角色 + 照护关系 + 告警等级：机构管理员/护理人员按组织，家属按住户；
- 系统通知正文不含姓名等敏感信息，只带房间与等级，进入详情后仍需鉴权。
"""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from . import email_provider, models, push_provider, smn_provider
from .config import settings
from .db import SessionLocal
from .distributed_lock import redis_lock

logger = logging.getLogger(__name__)

TYPE_ALARM_CREATED = "ALARM_CREATED"
TYPE_ALARM_ESCALATED = "ALARM_ESCALATED"
TYPE_DEVICE_OFFLINE = "DEVICE_OFFLINE"
TYPE_APP_UPDATE = "APP_UPDATE"

PLATFORM_LABEL = {"ANDROID": "Android", "IOS": "iOS", "HARMONYOS": "HarmonyOS"}

# 站内 + 推送：推送失败不影响站内通知可见性
CHANNEL_PUSH = "PUSH"
CHANNEL_INAPP = "INAPP"

# 邮件告警重发登记：alarm_id -> {emails, subject, body, count, next_at}（进程内，重启清空可接受）
_email_reminders: dict[str, dict] = {}


def _emails_for(db: Session, user_ids: list[str]) -> list[str]:
    if not user_ids:
        return []
    rows = (
        db.query(models.User.email)
        .filter(models.User.user_id.in_(user_ids), models.User.email.isnot(None))
        .all()
    )
    return sorted({row[0].strip().lower() for row in rows if row[0] and "@" in row[0]})


def _send_alarm_email(db: Session, alarm: models.Alarm, *, room_name, resident_id) -> None:
    emails = _emails_for(
        db, recipients_for(db, alarm.organization_id, resident_id, alarm.risk_level)
    )
    if not emails:
        return
    subject = f"【Fall-JEPA】{alarm.risk_level} 跌倒告警"
    body = (
        f"{room_name or '未知房间'} 触发 {alarm.risk_level} 跌倒告警，请及时处置。\n"
        f"告警编号：{alarm.alarm_id}\n"
        f"时间：{_now().strftime('%Y-%m-%d %H:%M UTC')}"
    )
    email_provider.send(emails, subject, body)
    _email_reminders[alarm.alarm_id] = {
        "emails": emails,
        "subject": subject,
        "body": body,
        "count": 1,
        "next_at": _now() + timedelta(seconds=settings.email_reminder_interval_seconds),
    }


def _email_reminder_once() -> int:
    """对未处置告警按间隔重发邮件，处置或达上限即移除。返回本轮重发数。"""
    if not _email_reminders:
        return 0
    sent = 0
    now = _now()
    with SessionLocal() as db:
        for alarm_id in list(_email_reminders):
            item = _email_reminders[alarm_id]
            alarm = db.get(models.Alarm, alarm_id)
            if alarm is None or alarm.alarm_status == "RESOLVED":
                _email_reminders.pop(alarm_id, None)
                continue
            if now < item["next_at"]:
                continue
            if item["count"] >= settings.email_reminder_max:
                _email_reminders.pop(alarm_id, None)
                continue
            email_provider.send(item["emails"], item["subject"], item["body"])
            item["count"] += 1
            item["next_at"] = now + timedelta(seconds=settings.email_reminder_interval_seconds)
            sent += 1
    return sent


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active_users(db: Session, organization_id: str | None, roles: set[str]) -> list[models.User]:
    query = db.query(models.User).filter(
        models.User.is_active.is_(True), models.User.role.in_(roles)
    )
    if organization_id:
        query = query.filter(models.User.organization_id == organization_id)
    return query.all()


def recipients_for(
    db: Session,
    organization_id: str | None,
    resident_id: str | None,
    severity: str,
) -> list[str]:
    """按「角色 + 照护关系 + 等级」计算接收人，返回去重后的 user_id 列表。

    - CRITICAL：机构管理员 + 护理人员 + 绑定该住户的家属 + 系统管理员（全局关注）；
    - WARNING：护理人员 + 绑定该住户的家属；
    - 设备离线等非住户信号不触达家属（resident_id 为空）。
    """
    roles = {"ORGANIZATION_ADMIN", "CARE_STAFF"} if severity == "CRITICAL" else {"CARE_STAFF"}
    user_ids = {user.user_id for user in _active_users(db, organization_id, roles)}
    if severity == "CRITICAL":
        user_ids |= {user.user_id for user in _active_users(db, None, {"SYSTEM_ADMIN"})}
    if resident_id:
        family_ids = (
            db.query(models.CareRelationship.user_id)
            .join(models.User, models.User.user_id == models.CareRelationship.user_id)
            .filter(
                models.CareRelationship.resident_id == resident_id,
                models.CareRelationship.status == "ACTIVE",
                models.User.is_active.is_(True),
            )
            .all()
        )
        user_ids |= {row[0] for row in family_ids}
    return sorted(user_ids)


def _add(
    db: Session,
    *,
    organization_id: str | None,
    user_ids: list[str],
    notification_type: str,
    severity: str,
    title: str,
    body: str,
    dedupe_key: str,
    alarm_id: str | None = None,
    event_id: str | None = None,
    device_id: str | None = None,
    resident_id: str | None = None,
) -> int:
    """写入通知行；同用户同 dedupe_key 只保留一条，重复触发直接跳过。"""
    if not user_ids:
        return 0
    existing = {
        row[0]
        for row in db.query(models.Notification.user_id)
        .filter(
            models.Notification.user_id.in_(user_ids),
            models.Notification.dedupe_key == dedupe_key,
        )
        .all()
    }
    created = 0
    for user_id in user_ids:
        if user_id in existing:
            continue
        db.add(
            models.Notification(
                notification_id=str(uuid.uuid4()),
                organization_id=organization_id,
                user_id=user_id,
                notification_type=notification_type,
                severity=severity,
                title=title,
                body=body,
                alarm_id=alarm_id,
                event_id=event_id,
                device_id=device_id,
                resident_id=resident_id,
                dedupe_key=dedupe_key,
                channel=CHANNEL_PUSH,
                delivery_status="PENDING",
            )
        )
        created += 1
    return created


def notify_alarm_created(
    db: Session,
    alarm: models.Alarm,
    *,
    room_name: str | None = None,
    resident_id: str | None = None,
) -> int:
    """告警创建通知。标题不含姓名，正文只带房间与等级。"""
    target = room_name or "未知房间"
    created = _add(
        db,
        organization_id=alarm.organization_id,
        user_ids=recipients_for(db, alarm.organization_id, resident_id, alarm.risk_level),
        notification_type=TYPE_ALARM_CREATED,
        severity=alarm.risk_level,
        title=f"{alarm.risk_level} 跌倒告警",
        body=f"{target} 触发 {alarm.risk_level} 告警，请及时处置",
        dedupe_key=f"alarm:{alarm.alarm_id}",
        alarm_id=alarm.alarm_id,
        event_id=alarm.event_id,
        device_id=alarm.device_id,
        resident_id=resident_id,
    )
    _send_alarm_email(db, alarm, room_name=room_name, resident_id=resident_id)
    return created


def notify_alarm_escalated(
    db: Session,
    alarm: models.Alarm,
    *,
    target_role: str,
    room_name: str | None = None,
    resident_id: str | None = None,
) -> int:
    """升级通知：只发给升级目标角色，避免同一告警在多角色间重复轰炸。"""
    # 升级目标是系统管理员时不受机构过滤（系统管理员通常不归属具体机构）
    scope = None if target_role == "SYSTEM_ADMIN" else alarm.organization_id
    user_ids = [user.user_id for user in _active_users(db, scope, {target_role})]
    body = f"{room_name or '未知房间'} 的 {alarm.risk_level} 告警超时未确认，已升级至 {target_role}"
    created = _add(
        db,
        organization_id=alarm.organization_id,
        user_ids=user_ids,
        notification_type=TYPE_ALARM_ESCALATED,
        severity="CRITICAL",
        title="告警已升级",
        body=body,
        dedupe_key=f"escalated:{alarm.alarm_id}:{target_role}",
        alarm_id=alarm.alarm_id,
        event_id=alarm.event_id,
        device_id=alarm.device_id,
        resident_id=resident_id,
    )
    if created:
        # 升级为最高优先级信号，额外走 SMN 兜底（短信/邮件/语音）；失败只记日志，不影响主流程
        smn_provider.publish(subject="【Fall-JEPA】告警升级", message=body)
    return created


def notify_device_offline(db: Session, device: models.Device) -> int:
    """设备离线通知。按小时去重，避免设备反复重连刷屏。"""
    hour = _now().strftime("%Y%m%d%H")
    return _add(
        db,
        organization_id=device.organization_id,
        user_ids=recipients_for(db, device.organization_id, None, "WARNING"),
        notification_type=TYPE_DEVICE_OFFLINE,
        severity="WARNING",
        title="设备离线",
        body=f"设备 {device.name or device.id} 已离线，请检查网络与供电",
        dedupe_key=f"device-offline:{device.id}:{hour}",
        device_id=device.id,
    )


def notify_app_release(
    db: Session,
    release: models.AppRelease,
    user_ids: list[str],
    *,
    dedupe_key: str | None = None,
) -> int:
    """移动端新版本通知：只触达仍在使用旧版本的安装用户。

    与告警通知不同，接收人来自安装台账而不是角色矩阵；正文只带平台、版本与更新说明，
    不包含用户或设备信息。默认同一版本只提醒一次，按天提醒由调用方传入带日期的 dedupe_key。
    """
    if not user_ids:
        return 0
    key = dedupe_key or (
        f"app-update:{release.platform}:{release.channel}:"
        f"{release.version}:{release.build_number}"
    )
    users = (
        db.query(models.User)
        .filter(models.User.user_id.in_(user_ids), models.User.is_active.is_(True))
        .all()
    )
    if not users:
        return 0
    existing = {
        row[0]
        for row in db.query(models.Notification.user_id)
        .filter(
            models.Notification.user_id.in_([user.user_id for user in users]),
            models.Notification.dedupe_key == key,
        )
        .all()
    }
    platform = PLATFORM_LABEL.get(release.platform, release.platform)
    title = (
        f"移动端 App 必须更新至 {release.version}"
        if release.force_update
        else f"移动端 App 可更新至 {release.version}"
    )
    body = f"{platform} {release.version}（{release.build_number}）已发布"
    if release.min_supported_version:
        body += f"，{release.min_supported_version} 以下版本需强制升级"
    if release.release_notes:
        body += f"：{release.release_notes[:80]}"

    created = 0
    for user in users:
        if user.user_id in existing:
            continue
        db.add(
            models.Notification(
                notification_id=str(uuid.uuid4()),
                organization_id=user.organization_id,
                user_id=user.user_id,
                notification_type=TYPE_APP_UPDATE,
                severity="CRITICAL" if release.force_update else "WARNING",
                title=title,
                body=body,
                dedupe_key=key,
                channel=CHANNEL_PUSH,
                delivery_status="PENDING",
            )
        )
        created += 1
    return created


def _active_tokens(db: Session, user_id: str) -> list[models.PushToken]:
    """当前账号所有可用设备。多设备 fan-out：每条通知都要投递到每一台。"""
    return (
        db.query(models.PushToken)
        .filter(models.PushToken.user_id == user_id, models.PushToken.status == "ACTIVE")
        .order_by(models.PushToken.updated_at.desc())
        .all()
    )


def preference_for(db: Session, user_id: str) -> models.NotificationPreference | None:
    return db.get(models.NotificationPreference, user_id)


def _local_zone() -> tzinfo:
    """免打扰、按天聚合共用同一时区口径；tzdata 缺失时退回固定偏移。"""
    try:
        return ZoneInfo(settings.push_timezone)
    except ZoneInfoNotFoundError:  # Windows 未装 tzdata 时退回固定偏移，不影响主流程
        return timezone(timedelta(hours=settings.push_utc_offset_hours))


def local_now() -> datetime:
    return datetime.now(_local_zone())


def local_date_of(value: datetime) -> str:
    """把库里的 UTC（SQLite 读出来是 naive）时间转成本地日期。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_local_zone()).strftime("%Y-%m-%d")


def local_date_str() -> str:
    return local_now().strftime("%Y-%m-%d")


def in_quiet_hours(pref: models.NotificationPreference | None) -> bool:
    """按本地时区判断是否处于免打扰区间，支持跨零点（22 -> 7），起止相同视为关闭。"""
    if pref is None or pref.quiet_start_hour is None or pref.quiet_end_hour is None:
        return False
    start, end = pref.quiet_start_hour, pref.quiet_end_hour
    if start == end:
        return False
    hour = local_now().hour
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def suppression_reason(db: Session, item: models.Notification) -> str | None:
    """推送抑制原因（静音类型 / 静音等级 / 免打扰）。只拦推送，站内通知照常可读。"""
    pref = preference_for(db, item.user_id)
    if pref is None:
        return None
    if item.notification_type in (pref.muted_types or []):
        return "已静音该类型，仅站内"
    if item.severity in (pref.muted_levels or []):
        return "已静音该等级，仅站内"
    if in_quiet_hours(pref):
        return "免打扰时段，仅站内"
    return None


def refresh_notification_status(
    db: Session, item: models.Notification, now: datetime | None = None
) -> None:
    """按投递行聚合通知状态：多设备中任一失败不拖累其他设备的成功结果。"""
    now = now or _now()
    deliveries = (
        db.query(models.NotificationDelivery)
        .filter(models.NotificationDelivery.notification_id == item.notification_id)
        .all()
    )
    if not deliveries:
        return
    statuses = {delivery.status for delivery in deliveries}
    if item.clicked_at is not None:
        item.delivery_status = "CLICKED"
    elif statuses == {"DELIVERED"}:
        item.delivery_status = "DELIVERED"
        item.delivered_at = now
    elif statuses & {"ACCEPTED", "DELIVERED"}:
        item.delivery_status = "ACCEPTED"
    elif statuses == {"FAILED"}:
        item.delivery_status = "FAILED"
    else:
        item.delivery_status = "PENDING"

    item.attempts = sum(delivery.attempts for delivery in deliveries)
    accepted = [delivery for delivery in deliveries if delivery.provider_message_id]
    if accepted:
        item.provider_message_id = accepted[-1].provider_message_id
        if item.sent_at is None:
            # SQLite 读出的是 naive datetime，避免与 aware 时间比较，直接取首条
            item.sent_at = accepted[0].sent_at
    errors = [delivery.error for delivery in deliveries if delivery.error]
    item.error = errors[-1] if errors else None
    item.updated_at = now


def _materialize(db: Session, item: models.Notification, now: datetime) -> int:
    """首次派发前把通知展开成「每台 ACTIVE 设备一条」投递行。

    偏好检查也在这里做：静音/免打扰只把通知降级为仅站内（SKIPPED），
    不删除通知本身，控制台仍然能看到并标记已读。
    """
    reason = suppression_reason(db, item)
    if reason:
        item.channel = CHANNEL_INAPP
        item.delivery_status = "SKIPPED"
        item.error = reason
        item.updated_at = now
        return 0
    tokens = _active_tokens(db, item.user_id)
    if not tokens:
        item.delivery_status = "SKIPPED"
        item.error = "未绑定推送 Token"
        item.updated_at = now
        return 0
    for token in tokens:
        db.add(
            models.NotificationDelivery(
                delivery_id=str(uuid.uuid4()),
                notification_id=item.notification_id,
                token_id=token.token_id,
                status="PENDING",
                created_at=now,
                updated_at=now,
            )
        )
    item.channel = CHANNEL_PUSH
    item.delivery_status = "PENDING"
    item.push_token_id = tokens[0].token_id
    item.error = None
    item.updated_at = now
    return len(tokens)


def _dispatch_once(limit: int = 20) -> int:
    """多实例下用 Redis 锁保证同一轮只有一个实例投递。"""
    with redis_lock(
        "falljepa:notification-dispatch", settings.dispatch_lock_ttl_seconds
    ) as acquired:
        if not acquired:
            return 0
        return _dispatch_once_locked(limit)


def _dispatch_once_locked(limit: int = 20) -> int:
    """扫描待发送通知并投递一次。返回本轮成功提交给服务商的投递条数。"""
    now = _now()
    sent = 0
    with SessionLocal() as db:
        # 1) 物化：还没有投递行的 PENDING 通知（含重启前遗留的通知）
        pending = (
            db.query(models.Notification)
            .outerjoin(
                models.NotificationDelivery,
                models.NotificationDelivery.notification_id
                == models.Notification.notification_id,
            )
            .filter(
                models.Notification.delivery_status == "PENDING",
                models.NotificationDelivery.delivery_id.is_(None),
            )
            .order_by(models.Notification.created_at)
            .limit(limit)
            .all()
        )
        for item in pending:
            _materialize(db, item, now)
        # session 关闭了 autoflush：物化出的投递行需要显式 flush，才能在本轮 due 查询中可见
        db.flush()

        # 2) 逐台发送到期投递：
        #    PENDING 且未安排重试，或 FAILED 且重试时间已到；
        #    FAILED 且 next_retry_at 为空说明重试已耗尽，不再扫描，避免无限重试。
        due = (
            db.query(models.NotificationDelivery)
            .filter(
                or_(
                    and_(
                        models.NotificationDelivery.status == "PENDING",
                        or_(
                            models.NotificationDelivery.next_retry_at.is_(None),
                            models.NotificationDelivery.next_retry_at <= now,
                        ),
                    ),
                    and_(
                        models.NotificationDelivery.status == "FAILED",
                        models.NotificationDelivery.next_retry_at.is_not(None),
                        models.NotificationDelivery.next_retry_at <= now,
                    ),
                )
            )
            .order_by(models.NotificationDelivery.created_at)
            .limit(limit)
            .all()
        )
        for delivery in due:
            item = db.get(models.Notification, delivery.notification_id)
            if item is None:
                continue
            token = db.get(models.PushToken, delivery.token_id)
            if token is None or token.status != "ACTIVE":
                delivery.status = "FAILED"
                delivery.next_retry_at = None
                delivery.error = "推送 Token 不可用"
                delivery.updated_at = now
                refresh_notification_status(db, item, now)
                continue

            delivery.attempts += 1
            delivery.updated_at = now
            try:
                message_id = push_provider.send_push(
                    token=token.token,
                    title=item.title,
                    body=item.body,
                    data={
                        "notification_id": item.notification_id,
                        "alarm_id": item.alarm_id,
                        "event_id": item.event_id,
                        "type": item.notification_type,
                    },
                )
            except push_provider.PushTokenInvalid:
                token.status = "INVALID"
                token.updated_at = now
                delivery.status = "FAILED"
                delivery.next_retry_at = None
                delivery.error = "推送 Token 已失效"
            except Exception as exc:  # 服务商不可用：有限次退避重试，耗尽后终止
                logger.warning(
                    "推送发送失败 notification=%s token=%s: %s",
                    item.notification_id,
                    delivery.token_id,
                    exc,
                )
                delivery.status = "FAILED"
                delivery.error = str(exc)[:250]
                if delivery.attempts >= settings.push_max_attempts:
                    delivery.next_retry_at = None
                else:
                    delivery.next_retry_at = now + timedelta(
                        seconds=settings.push_retry_backoff_seconds * delivery.attempts
                    )
            else:
                delivery.status = "ACCEPTED"
                delivery.provider_message_id = message_id
                delivery.sent_at = now
                delivery.error = None
                delivery.next_retry_at = None
                sent += 1
            refresh_notification_status(db, item, now)
        db.commit()
    return sent


def _apply_delivery_receipt(
    db: Session,
    delivery: models.NotificationDelivery,
    status: str,
    error: str | None = None,
) -> models.Notification | None:
    """推进单条投递状态并聚合到通知；重复/乱序回执只允许状态前进。"""
    now = _now()
    if status == "DELIVERED":
        if delivery.status in ("ACCEPTED", "SENT"):
            delivery.status = "DELIVERED"
            delivery.delivered_at = now
        delivery.error = None
    elif status == "FAILED":
        delivery.status = "FAILED"
        delivery.next_retry_at = None
        delivery.error = (error or "服务商上报失败")[:250]
    delivery.updated_at = now
    item = db.get(models.Notification, delivery.notification_id)
    if item is not None:
        refresh_notification_status(db, item, now)
    return item


def apply_receipt(
    db: Session,
    provider_message_id: str,
    status: str,
    error: str | None = None,
) -> models.Notification | None:
    """服务商回执：按 provider_message_id 定位投递行并推进状态。"""
    delivery = (
        db.query(models.NotificationDelivery)
        .filter(models.NotificationDelivery.provider_message_id == provider_message_id)
        .first()
    )
    if delivery is None:
        return None
    return _apply_delivery_receipt(db, delivery, status, error)


def apply_receipt_by_notification(
    db: Session,
    notification_id: str,
    status: str,
    error: str | None = None,
) -> models.Notification | None:
    """按通知 ID 定位最新投递行。

    华为回执不保证 msgId 与发送时返回的 requestId 一致，但会原样回传 data，
    因此用 data 中的 notification_id 匹配更可靠。
    """
    delivery = (
        db.query(models.NotificationDelivery)
        .filter(models.NotificationDelivery.notification_id == notification_id)
        .order_by(models.NotificationDelivery.created_at.desc())
        .first()
    )
    if delivery is None:
        return None
    return _apply_delivery_receipt(db, delivery, status, error)


def mark_clicked(db: Session, notification: models.Notification) -> None:
    """用户点击系统通知：与站内已读一起推进，业务确认仍由告警处置记录。"""
    now = _now()
    if notification.delivery_status in ("ACCEPTED", "DELIVERED", "SENT"):
        notification.delivery_status = "CLICKED"
    notification.clicked_at = now
    if notification.read_at is None:
        notification.read_at = now
    notification.updated_at = now


async def dispatch_loop() -> None:
    """后台派发循环。异常只记录，不终止循环，避免通知能力静默失效。"""
    interval = max(1, settings.push_dispatch_interval_seconds)
    while True:
        await asyncio.sleep(interval)
        try:
            # 同步 HTTP 调用放线程池，避免阻塞同进程的 Mock 推送端点导致自等待
            await asyncio.to_thread(_dispatch_once)
            try:
                await asyncio.to_thread(_email_reminder_once)
            except Exception:
                logger.exception("邮件告警重发失败")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("通知派发失败")
