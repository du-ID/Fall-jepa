"""告警查询与人工处置。

状态机按契约 enums/alarm_status 严格推进，不允许跳级、不允许回退：
NEW -> ASSIGNED -> ACKNOWLEDGED -> IN_PROGRESS -> RESOLVED
Assign（抢单/指派）与 On My Way 同映射 ASSIGNED。
重复点击按幂等处理：已到达目标状态的动作返回当前结果，不再改状态或重复记账。
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models
from ..alarm_rules_service import sweep_escalations
from ..audit import record
from ..db import get_db
from ..deps import (
    ALARM_ACTION_ROLES,
    DATA_READ_ROLES,
    FAMILY,
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    bound_resident_ids,
    ensure_can_read_data,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..events_bus import bus
from ..models import User
from ..response import ok
from ..serializers import alarm_detail_dict, alarm_dict, to_ms

router = APIRouter(tags=["alarms"], prefix="/alarms")

ALARM_MANAGER_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)
EVENT_RESULTS = (
    "CONFIRMED_FALL",
    "FALSE_ALARM",
    "NEAR_FALL",
    "NO_PERSON",
    "DEVICE_ERROR",
    "UNKNOWN",
)


class AssignAlarmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignee_user_id: str | None = None


class ResolveAlarmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: str
    notes: str | None = None


class DeferAlarmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=256)
    # UTC 毫秒；不传默认 30 分钟
    deferred_until: int | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_alarm(db: Session, alarm_id: str, user: User) -> models.Alarm:
    alarm = db.query(models.Alarm).filter(models.Alarm.alarm_id == alarm_id).first()
    scope = visible_organization(user)
    # 跨组织按 404 返回，避免通过状态码差异探测资源存在性
    if alarm is None or (scope is not None and alarm.organization_id != scope):
        raise AppError(404, "ALARM_NOT_FOUND", "告警不存在")
    if user.role == FAMILY:
        event = db.query(models.Event).filter(models.Event.event_id == alarm.event_id).first()
        if event is None or event.resident_id not in bound_resident_ids(db, user):
            raise AppError(404, "ALARM_NOT_FOUND", "告警不存在")
    return alarm


def _event_of(db: Session, alarm: models.Alarm) -> models.Event | None:
    return db.query(models.Event).filter(models.Event.event_id == alarm.event_id).first()


def _event_map(db: Session, alarms: list[models.Alarm]) -> dict[str, models.Event]:
    event_ids = {a.event_id for a in alarms}
    if not event_ids:
        return {}
    rows = db.query(models.Event).filter(models.Event.event_id.in_(event_ids)).all()
    return {row.event_id: row for row in rows}


def _room_map(db: Session, events: dict[str, models.Event]) -> dict[str, str]:
    room_ids = {event.room_id for event in events.values() if event is not None and event.room_id}
    if not room_ids:
        return {}
    return {
        room.room_id: room.name
        for room in db.query(models.Room).filter(models.Room.room_id.in_(room_ids)).all()
    }


def _room_name_of(db: Session, event: models.Event | None) -> str | None:
    if event is None or not event.room_id:
        return None
    room = db.get(models.Room, event.room_id)
    return room.name if room else None


def _actions(db: Session, alarm_id: str) -> list[models.AlarmAction]:
    return (
        db.query(models.AlarmAction)
        .filter(models.AlarmAction.alarm_id == alarm_id)
        .order_by(models.AlarmAction.occurred_at.asc())
        .all()
    )


def _record_action(
    db: Session,
    alarm: models.Alarm,
    action: str,
    user: User | None = None,
    detail: str | None = None,
) -> None:
    db.add(
        models.AlarmAction(
            alarm_id=alarm.alarm_id,
            action=action,
            actor_user_id=user.user_id if user else None,
            actor_role=user.role if user else None,
            occurred_at=_now(),
            detail=detail,
        )
    )


def _ensure_handler(user: User, alarm: models.Alarm) -> None:
    """非管理员只能操作自己接手的告警；未指派的历史告警不限制。"""
    if user.role in ALARM_MANAGER_ROLES:
        return
    if alarm.assignee_user_id and alarm.assignee_user_id != user.user_id:
        raise AppError(409, "ALARM_ALREADY_CLAIMED", "该告警由其他人员处理")


def _escalation_map(db: Session, alarms: list[models.Alarm]) -> dict[str, tuple[int, int | None]]:
    """批量取升级次数与最近升级时间，避免列表逐条查询。"""
    ids = [alarm.alarm_id for alarm in alarms]
    if not ids:
        return {}
    rows = (
        db.query(models.AlarmAction.alarm_id, models.AlarmAction.occurred_at)
        .filter(
            models.AlarmAction.action == "ESCALATED",
            models.AlarmAction.alarm_id.in_(ids),
        )
        .all()
    )
    grouped: dict[str, list[datetime]] = {}
    for alarm_id, occurred_at in rows:
        grouped.setdefault(alarm_id, []).append(occurred_at)
    return {
        alarm_id: (len(times), to_ms(max(times))) for alarm_id, times in grouped.items()
    }


def _detail_response(db: Session, alarm: models.Alarm):
    event = _event_of(db, alarm)
    return ok(
        alarm_detail_dict(
            alarm,
            event,
            _actions(db, alarm.alarm_id),
            _room_name_of(db, event),
        )
    )


def _publish(alarm: models.Alarm, event: models.Event | None, action: str) -> None:
    bus.publish(
        {
            "type": "ALARM_UPDATED",
            "action": action,
            "data": alarm_dict(alarm, event),
        }
    )


def _audit_action(
    user: User, alarm: models.Alarm, action: str, request: Request, detail: dict | None = None
) -> None:
    record(
        action=action,
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=alarm.organization_id,
        resource_type="alarm",
        resource_id=alarm.alarm_id,
        detail=detail,
        request=request,
    )


@router.get("")
def list_alarms(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    alarm_status: str | None = None,
    risk_level: str | None = None,
    device_id: str | None = None,
    from_: int | None = Query(None, alias="from"),
    to: int | None = None,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    ensure_can_read_data(user)
    scope = visible_organization(user)
    # 读取时顺带执行升级扫描，保证本地无调度组件也能及时升级
    sweep_escalations(db)

    query = db.query(models.Alarm)
    # 授权范围先行收敛，越权筛选参数只会得到空集
    if scope is not None:
        query = query.filter(models.Alarm.organization_id == scope)
    elif organization_id:
        query = query.filter(models.Alarm.organization_id == organization_id)
    # 家属只看已绑定住户的告警（告警本身不带 residence，经事件表关联）
    if user.role == FAMILY:
        event_ids = db.query(models.Event.event_id).filter(
            models.Event.resident_id.in_(bound_resident_ids(db, user))
        )
        query = query.filter(models.Alarm.event_id.in_(event_ids))
    if alarm_status:
        query = query.filter(models.Alarm.alarm_status == alarm_status)
    if risk_level:
        query = query.filter(models.Alarm.risk_level == risk_level)
    if device_id:
        query = query.filter(models.Alarm.device_id == device_id)
    if from_ is not None:
        query = query.filter(models.Alarm.created_at >= datetime.fromtimestamp(from_ / 1000, timezone.utc))
    if to is not None:
        query = query.filter(models.Alarm.created_at <= datetime.fromtimestamp(to / 1000, timezone.utc))

    total = query.count()
    rows = (
        query.order_by(models.Alarm.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    events = _event_map(db, rows)
    names = _room_map(db, events)
    escalations = _escalation_map(db, rows)
    items = []
    for row in rows:
        event = events.get(row.event_id)
        level, escalated_at = escalations.get(row.alarm_id, (0, None))
        items.append(
            alarm_dict(
                row,
                event,
                names.get(event.room_id) if event is not None and event.room_id else None,
                escalation_level=level,
                escalated_at=escalated_at,
            )
        )
    return ok(
        {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/{alarm_id}")
def get_alarm(
    alarm_id: str,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    ensure_can_read_data(user)
    sweep_escalations(db)
    alarm = _load_alarm(db, alarm_id, user)
    return _detail_response(db, alarm)


@router.post("/{alarm_id}/assign")
def assign_alarm(
    alarm_id: str,
    request: Request,
    body: AssignAlarmRequest | None = Body(default=None),
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """NEW -> ASSIGNED。并发抢单时只有第一个生效，其余返回 ALARM_ALREADY_CLAIMED。"""
    alarm = _load_alarm(db, alarm_id, user)
    assignee = (body.assignee_user_id if body else None) or user.user_id

    if alarm.assignee_user_id and assignee and alarm.assignee_user_id != assignee:
        if alarm.alarm_status == "RESOLVED":
            raise AppError(409, "ALARM_ALREADY_RESOLVED", "告警已关闭")
        raise AppError(409, "ALARM_ALREADY_CLAIMED", "该告警已被其他人员接手")
    if alarm.alarm_status != "NEW":
        # 同一处理人重复点击/网络重试：直接返回当前结果
        if alarm.assignee_user_id == assignee:
            event = _event_of(db, alarm)
            return ok(alarm_dict(alarm, event, _room_name_of(db, event)))
        raise AppError(409, "ALARM_INVALID_TRANSITION", "当前状态不允许抢单")

    alarm.alarm_status = "ASSIGNED"
    alarm.assignee_user_id = assignee
    _record_action(db, alarm, "ASSIGNED", user)
    db.commit()

    event = _event_of(db, alarm)
    _publish(alarm, event, "ASSIGNED")
    _audit_action(user, alarm, "alarm.assign", request, {"assignee_user_id": alarm.assignee_user_id})
    return ok(alarm_dict(alarm, event, _room_name_of(db, event)))


@router.post("/{alarm_id}/acknowledge")
def acknowledge_alarm(
    alarm_id: str,
    request: Request,
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """ASSIGNED -> ACKNOWLEDGED（确认收到）。重复确认幂等返回。"""
    alarm = _load_alarm(db, alarm_id, user)
    _ensure_handler(user, alarm)
    event = _event_of(db, alarm)
    if alarm.alarm_status in {"ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED"}:
        return ok(alarm_dict(alarm, event, _room_name_of(db, event)))
    if alarm.alarm_status != "ASSIGNED":
        raise AppError(409, "ALARM_INVALID_TRANSITION", "仅已接手的告警可确认收到")

    alarm.alarm_status = "ACKNOWLEDGED"
    alarm.acknowledged_at = _now()
    _record_action(db, alarm, "ACKNOWLEDGED", user)
    db.commit()

    _publish(alarm, event, "ACKNOWLEDGED")
    _audit_action(user, alarm, "alarm.acknowledge", request)
    return ok(alarm_dict(alarm, event, _room_name_of(db, event)))


@router.post("/{alarm_id}/in_progress")
def start_alarm(
    alarm_id: str,
    request: Request,
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """ACKNOWLEDGED -> IN_PROGRESS（到场处理）。重复点击幂等返回。"""
    alarm = _load_alarm(db, alarm_id, user)
    _ensure_handler(user, alarm)
    event = _event_of(db, alarm)
    if alarm.alarm_status in {"IN_PROGRESS", "RESOLVED"}:
        return ok(alarm_dict(alarm, event, _room_name_of(db, event)))
    if alarm.alarm_status != "ACKNOWLEDGED":
        raise AppError(409, "ALARM_INVALID_TRANSITION", "仅已确认的告警可开始处理")

    alarm.alarm_status = "IN_PROGRESS"
    alarm.started_at = _now()
    _record_action(db, alarm, "IN_PROGRESS", user)
    db.commit()

    _publish(alarm, event, "IN_PROGRESS")
    _audit_action(user, alarm, "alarm.in_progress", request)
    return ok(alarm_dict(alarm, event, _room_name_of(db, event)))


@router.post("/{alarm_id}/resolve")
def resolve_alarm(
    alarm_id: str,
    body: ResolveAlarmRequest,
    request: Request,
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """IN_PROGRESS -> RESOLVED。必须给出处置结论 result。"""
    alarm = _load_alarm(db, alarm_id, user)
    if body.result not in EVENT_RESULTS:
        raise AppError(
            422,
            "COMMON_VALIDATION_FAILED",
            f"处置结论不合法，可选值：{' / '.join(EVENT_RESULTS)}",
        )
    _ensure_handler(user, alarm)
    if alarm.alarm_status == "RESOLVED":
        if alarm.result != body.result:
            raise AppError(409, "ALARM_ALREADY_RESOLVED", "告警已关闭，且处置结论不一致")
        return _detail_response(db, alarm)
    if alarm.alarm_status != "IN_PROGRESS":
        raise AppError(409, "ALARM_INVALID_TRANSITION", "仅处理中的告警可关闭")

    alarm.alarm_status = "RESOLVED"
    alarm.result = body.result
    alarm.notes = body.notes
    alarm.resolved_at = _now()
    _record_action(db, alarm, "RESOLVED", user, detail=body.result)
    db.commit()

    event = _event_of(db, alarm)
    _publish(alarm, event, "RESOLVED")
    _audit_action(user, alarm, "alarm.resolve", request, {"result": alarm.result})
    return _detail_response(db, alarm)

@router.post("/{alarm_id}/defer")
def defer_alarm(
    alarm_id: str,
    body: DeferAlarmRequest,
    request: Request,
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """暂时无法处理：不改状态机，在到期前暂停升级。"""
    alarm = _load_alarm(db, alarm_id, user)
    _ensure_handler(user, alarm)
    if alarm.alarm_status == "RESOLVED":
        raise AppError(409, "ALARM_ALREADY_RESOLVED", "告警已关闭")

    now = _now()
    if body.deferred_until is None:
        deferred_until = now + timedelta(minutes=30)
    else:
        deferred_until = datetime.fromtimestamp(
            body.deferred_until / 1000, timezone.utc
        )
    if deferred_until <= now:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "延后时间必须晚于当前时间")

    alarm.deferred_until = deferred_until
    alarm.defer_reason = body.reason
    _record_action(db, alarm, "DEFERRED", user, detail=body.reason)
    db.commit()

    event = _event_of(db, alarm)
    _publish(alarm, event, "DEFERRED")
    _audit_action(
        user,
        alarm,
        "alarm.defer",
        request,
        {"deferred_until": to_ms(deferred_until), "reason": body.reason},
    )
    return ok(alarm_dict(alarm, event, _room_name_of(db, event)))


@router.post("/{alarm_id}/resume")
def resume_alarm(
    alarm_id: str,
    request: Request,
    user: User = Depends(require_roles(*ALARM_ACTION_ROLES)),
    db: Session = Depends(get_db),
):
    """取消延后，恢复正常升级判定。"""
    alarm = _load_alarm(db, alarm_id, user)
    _ensure_handler(user, alarm)
    alarm.deferred_until = None
    alarm.defer_reason = None
    _record_action(db, alarm, "RESUMED", user)
    db.commit()

    event = _event_of(db, alarm)
    _publish(alarm, event, "RESUMED")
    _audit_action(user, alarm, "alarm.resume", request)
    return ok(alarm_dict(alarm, event, _room_name_of(db, event)))
