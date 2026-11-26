"""风险事件查询（供 PC Manager / Mobile App 使用）。按组织范围服务端过滤。"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..audit import record

from .. import models
from ..db import get_db
from ..deps import (
    CARE_STAFF,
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
from ..history_service import event_risk_curve
from ..models import User
from ..response import ok
from ..serializers import alarm_detail_dict, event_dict, recording_dict

router = APIRouter(tags=["events"], prefix="/events")

FEEDBACK_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF)
EVENT_RESULTS = ("CONFIRMED_FALL", "FALSE_ALARM", "NEAR_FALL", "NO_PERSON", "DEVICE_ERROR", "UNKNOWN")


class EventFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: str
    notes: str | None = Field(default=None, max_length=256)


@router.post("/{event_id}/feedback")
def submit_event_feedback(
    event_id: str,
    body: EventFeedbackRequest,
    request: Request,
    user: User = Depends(require_roles(*FEEDBACK_ROLES)),
    db: Session = Depends(get_db),
):
    """人工填写事件处置结论（无关联告警的事件也适用）。"""
    if body.result not in EVENT_RESULTS:
        raise AppError(422, "EVENT_RESULT_INVALID", f"处置结论不合法，可选值：{' / '.join(EVENT_RESULTS)}")
    event = db.query(models.Event).filter(models.Event.event_id == event_id).first()
    scope = visible_organization(user)
    if event is None or (scope is not None and event.organization_id != scope):
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    event.result = body.result
    event.feedback_notes = body.notes
    db.commit()
    db.refresh(event)
    record(
        action="event.feedback",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=event.organization_id,
        resource_type="event",
        resource_id=event.event_id,
        detail={"result": body.result},
        request=request,
    )
    return ok(event_dict(event))


def _event_time(event: models.Event) -> datetime:
    """事件发生时间：优先使用设备上报的毫秒时间戳，缺失时回落到云端接收时间。"""
    if event.created_at:
        return datetime.fromtimestamp(event.created_at / 1000, tz=timezone.utc)
    received = event.received_at
    if received is None:
        return datetime.now(timezone.utc)
    return received if received.tzinfo else received.replace(tzinfo=timezone.utc)


def _event_device_id(db: Session, event: models.Event) -> str | None:
    """事件表不冗余 device_id：依次按 camera / resident 反查最新风险状态，最后按房间回落。"""
    for column in ("camera_id", "resident_id"):
        value = getattr(event, column)
        if not value:
            continue
        state = (
            db.query(models.RiskState)
            .filter(getattr(models.RiskState, column) == value)
            .first()
        )
        if state is not None:
            return state.device_id
    if event.room_id:
        device = (
            db.query(models.Device)
            .filter(
                models.Device.room_id == event.room_id,
                models.Device.is_active.is_(True),
            )
            .order_by(models.Device.name)
            .first()
        )
        if device is not None:
            return device.id
    return None


def _room_names(db: Session, rows: list[models.Event]) -> dict[str, str]:
    room_ids = {row.room_id for row in rows if row.room_id}
    if not room_ids:
        return {}
    return {
        room.room_id: room.name
        for room in db.query(models.Room).filter(models.Room.room_id.in_(room_ids)).all()
    }


@router.get("")
def list_events(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    organization_id: str | None = None,
    device_id: str | None = None,
    room_id: str | None = None,
    resident_id: str | None = None,
    risk_level: str | None = None,
    from_: int | None = Query(None, alias="from"),
    to: int | None = None,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    ensure_can_read_data(user)
    scope = visible_organization(user)

    query = db.query(models.Event)
    # 授权范围先行收敛，越权筛选参数只会得到空集，不报错泄露
    if scope is not None:
        query = query.filter(models.Event.organization_id == scope)
    elif organization_id:
        query = query.filter(models.Event.organization_id == organization_id)
    # 家属只看已绑定住户的数据；无绑定关系时 in_([]) 返回空集
    if user.role == FAMILY:
        query = query.filter(models.Event.resident_id.in_(bound_resident_ids(db, user)))
    if device_id:
        query = query.filter(models.Event.device_id == device_id)
    if room_id:
        query = query.filter(models.Event.room_id == room_id)
    if resident_id:
        query = query.filter(models.Event.resident_id == resident_id)
    if risk_level:
        query = query.filter(models.Event.risk_level == risk_level)
    if from_ is not None:
        query = query.filter(models.Event.created_at >= from_)
    if to is not None:
        query = query.filter(models.Event.created_at <= to)

    total = query.count()
    rows = (
        query.order_by(models.Event.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    names = _room_names(db, rows)
    return ok(
        {
            "items": [event_dict(row, names.get(row.room_id)) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/{event_id}")
def get_event(
    event_id: str,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    ensure_can_read_data(user)
    scope = visible_organization(user)

    event = db.query(models.Event).filter(models.Event.event_id == event_id).first()
    if event is None or (scope is not None and event.organization_id != scope):
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    if user.role == FAMILY and event.resident_id not in bound_resident_ids(db, user):
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    room = db.get(models.Room, event.room_id) if event.room_id else None
    data = event_dict(event, room.name if room else None)
    # 风险曲线取事件前后各 5 分钟的抽样历史（按 10s 峰值降采样）
    device_id = _event_device_id(db, event)
    data["risk_curve"] = (
        event_risk_curve(db, device_id, _event_time(event)) if device_id else []
    )
    timeline = [{"action": "EVENT_CREATED", "occurred_at": event.created_at}]
    alarm = db.query(models.Alarm).filter(models.Alarm.event_id == event.event_id).first()
    if alarm is not None:
        # 事件时间线由关联告警的处置动作构成，动作名加 ALARM_ 前缀区分事件本身
        for action in alarm_detail_dict(alarm, event)["actions"]:
            timeline.append(
                {
                    "action": "ALARM_" + action["action"],
                    "actor_user_id": action.get("actor_user_id"),
                    "occurred_at": action["occurred_at"],
                    "detail": action.get("detail"),
                }
            )
    data["timeline"] = timeline
    # 录像与事件一对一；未申请上传授权时为空，与契约 EventDetail.video 一致
    recording = (
        db.query(models.Recording)
        .filter(models.Recording.event_id == event.event_id)
        .first()
    )
    data["video"] = recording_dict(recording) if recording is not None else None
    return ok(data)
