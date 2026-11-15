"""告警规则匹配、重复抑制与超时升级。

规则在事件摄入时同步评估；升级扫描由后台循环与告警列表/详情读取共同触发，
保证本地没有独立调度组件时升级也一定会发生，且重复扫描不会重复升级。
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from . import models, notification_service
from .audit import record
from .config import settings
from .db import SessionLocal
from .events_bus import bus
from .serializers import alarm_dict, to_ms

logger = logging.getLogger(__name__)

RISK_RANK = {"SAFE": 0, "WARNING": 1, "CRITICAL": 2}
ESCALATION_ACTION = "ESCALATED"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def match_rule(
    db: Session, organization_id: str | None, risk_level: str, risk: float
) -> tuple[models.AlarmRule | None, bool]:
    """返回 (命中规则, 是否走内置兜底)。

    兜底只用于「机构从未配置过规则」的场景，避免升级后历史机构不再产生告警；
    机构一旦存在规则（包括全部停用），未命中就不再建告警。
    """
    if not organization_id:
        return None, risk_level == "CRITICAL"

    rules = (
        db.query(models.AlarmRule)
        .filter(models.AlarmRule.organization_id == organization_id)
        .all()
    )
    if not rules:
        return None, risk_level == "CRITICAL"

    rank = RISK_RANK.get(risk_level, 0)
    matched = [
        rule
        for rule in rules
        if rule.status == "ACTIVE"
        and rank >= RISK_RANK.get(rule.risk_level, 99)
        and risk >= rule.min_risk
    ]
    if not matched:
        return None, False
    return max(matched, key=lambda rule: (RISK_RANK.get(rule.risk_level, 0), rule.min_risk)), False


def is_suppressed(
    db: Session, device_id: str, rule: models.AlarmRule | None, now: datetime | None = None
) -> bool:
    """同设备冷却窗口内已有告警则抑制，避免重复事件刷屏。"""
    if rule is None or rule.cooldown_seconds <= 0:
        return False
    since = (now or _now()) - timedelta(seconds=rule.cooldown_seconds)
    return (
        db.query(models.Alarm)
        .filter(models.Alarm.device_id == device_id, models.Alarm.created_at >= since)
        .first()
        is not None
    )


def _escalation_rule(db: Session, alarm: models.Alarm) -> models.AlarmRule | None:
    """按告警等级匹配升级策略：等级达到规则阈值且配置了升级时限。"""
    if not alarm.organization_id:
        return None
    rank = RISK_RANK.get(alarm.risk_level, 0)
    rules = (
        db.query(models.AlarmRule)
        .filter(
            models.AlarmRule.organization_id == alarm.organization_id,
            models.AlarmRule.status == "ACTIVE",
            or_(
                models.AlarmRule.escalate_after_seconds.isnot(None),
                models.AlarmRule.escalation_levels.isnot(None),
            ),
        )
        .all()
    )
    matched = [rule for rule in rules if rank >= RISK_RANK.get(rule.risk_level, 99)]
    if not matched:
        return None
    return max(matched, key=lambda rule: (RISK_RANK.get(rule.risk_level, 0), rule.min_risk))


def _event_room_names(db: Session, alarms: list[models.Alarm]) -> dict[str, str | None]:
    event_ids = {alarm.event_id for alarm in alarms}
    if not event_ids:
        return {}
    events = db.query(models.Event).filter(models.Event.event_id.in_(event_ids)).all()
    room_ids = {event.room_id for event in events if event.room_id}
    rooms = (
        {
            room.room_id: room.name
            for room in db.query(models.Room).filter(models.Room.room_id.in_(room_ids)).all()
        }
        if room_ids
        else {}
    )
    return {
        event.event_id: rooms.get(event.room_id) if event.room_id else None
        for event in events
    }


def escalation_levels_of(rule: models.AlarmRule | None) -> list[dict]:
    """把规则解析为按时间排序的升级级别；兼容旧的单级字段。"""
    if rule is None:
        return []
    levels = rule.escalation_levels or []
    if isinstance(levels, list) and levels:
        cleaned = [
            {
                "after_seconds": int(level.get("after_seconds") or 0),
                "target_role": str(level.get("target_role") or "ORGANIZATION_ADMIN"),
            }
            for level in levels
            if isinstance(level, dict)
        ]
        return sorted(cleaned, key=lambda item: item["after_seconds"])
    if rule.escalate_after_seconds is not None:
        return [
            {
                "after_seconds": int(rule.escalate_after_seconds),
                "target_role": rule.escalate_to_role or "ORGANIZATION_ADMIN",
            }
        ]
    return []


def sweep_escalations(db: Session, now: datetime | None = None) -> list[models.Alarm]:
    """扫描超时未确认的告警并升级一级；支持多级升级与延后处理。

    每轮最多升级一级，避免同一轮跨级跳转；下一轮扫描再继续升级。
    延后未到期的告警跳过，到期后按原 created_at 计算升级时限。
    """
    now = now or _now()
    escalated_counts: dict[str, int] = {}
    for (alarm_id,) in (
        db.query(models.AlarmAction.alarm_id)
        .filter(models.AlarmAction.action == ESCALATION_ACTION)
        .all()
    ):
        escalated_counts[alarm_id] = escalated_counts.get(alarm_id, 0) + 1

    candidates = (
        db.query(models.Alarm)
        .filter(models.Alarm.alarm_status.in_(("NEW", "ASSIGNED")))
        .all()
    )
    if not candidates:
        return []

    room_names = _event_room_names(db, candidates)
    events = {
        event.event_id: event
        for event in db.query(models.Event)
        .filter(models.Event.event_id.in_({alarm.event_id for alarm in candidates}))
        .all()
    }

    escalated: list[tuple[models.Alarm, int]] = []
    level_cache: dict[tuple[str, str], list[dict]] = {}
    for alarm in candidates:
        if alarm.deferred_until is not None:
            deferred_until = alarm.deferred_until
            if deferred_until.tzinfo is None:
                deferred_until = deferred_until.replace(tzinfo=timezone.utc)
            if now < deferred_until:
                continue

        key = (alarm.organization_id or "", alarm.risk_level)
        if key not in level_cache:
            level_cache[key] = escalation_levels_of(_escalation_rule(db, alarm))
        levels = level_cache[key]

        level_index = escalated_counts.get(alarm.alarm_id, 0)
        if level_index >= len(levels):
            continue
        level = levels[level_index]

        created_at = alarm.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        elapsed = int((now - created_at).total_seconds())
        if elapsed < level["after_seconds"]:
            continue

        target_role = level["target_role"]
        db.add(
            models.AlarmAction(
                alarm_id=alarm.alarm_id,
                action=ESCALATION_ACTION,
                occurred_at=now,
                detail=(
                    f"level={level_index + 1}; target_role={target_role}; "
                    f"after={elapsed}s"
                ),
            )
        )
        record(
            action="alarm.escalate",
            actor_role="SYSTEM",
            organization_id=alarm.organization_id,
            resource_type="alarm",
            resource_id=alarm.alarm_id,
            detail={
                "level": level_index + 1,
                "target_role": target_role,
                "elapsed_seconds": elapsed,
            },
        )
        # 与升级动作同事务写入通知（Outbox），避免升级成功但通知丢失
        event = events.get(alarm.event_id)
        notification_service.notify_alarm_escalated(
            db,
            alarm,
            target_role=target_role,
            room_name=room_names.get(alarm.event_id),
            resident_id=event.resident_id if event is not None else None,
        )
        escalated.append((alarm, level_index + 1))

    if not escalated:
        return []

    db.commit()
    for alarm, level_number in escalated:
        event = events.get(alarm.event_id)
        bus.publish(
            {
                "type": "ALARM_ESCALATED",
                "data": alarm_dict(
                    alarm,
                    event,
                    room_names.get(alarm.event_id),
                    escalation_level=level_number,
                    escalated_at=to_ms(now),
                ),
            }
        )
    return [alarm for alarm, _ in escalated]


async def escalation_loop() -> None:
    """后台升级扫描。异常只记录，不终止循环，避免升级能力静默失效。"""
    interval = max(1, settings.alarm_escalation_interval_seconds)
    while True:
        await asyncio.sleep(interval)
        try:
            with SessionLocal() as db:
                sweep_escalations(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("告警升级扫描失败")
