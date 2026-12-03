"""消息分发：校验信封 -> 按 message_type 路由 -> 落库 / 幂等 / 简单告警规则。

这是 IoTDA 到业务服务的「消费适配层」核心。当前经 REST 摄入，将来接
MQTT/IoTDA 时复用同一套 handle_message，只需在传输层增加 MQTT 消费者。
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from falljepa_contracts import (
    CommandMessage,
    CommandResultMessage,
    DeviceStatusMessage,
    EventCreatedMessage,
    HeartbeatMessage,
    ModelUpdateMessage,
    RiskUpdateMessage,
    TelemetryMessage,
    UpdateResultMessage,
)

from . import models, notification_service
from .alarm_rules_service import is_suppressed, match_rule
from .config import settings
from .history_service import record_risk_sample, record_runtime_sample
from .ota_service import apply_update_result
from .serializers import alarm_dict, command_dict

# message_type -> Pydantic 消息模型（与契约 message_type 枚举一致）
MESSAGE_MODELS = {
    "HEARTBEAT": HeartbeatMessage,
    "DEVICE_STATUS": DeviceStatusMessage,
    "TELEMETRY": TelemetryMessage,
    "RISK_UPDATE": RiskUpdateMessage,
    "EVENT_CREATED": EventCreatedMessage,
    "COMMAND": CommandMessage,
    "COMMAND_RESULT": CommandResultMessage,
    "MODEL_UPDATE": ModelUpdateMessage,
    "UPDATE_RESULT": UpdateResultMessage,
}


class UnsupportedMessageType(ValueError):
    pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def validate(raw: dict):
    """按 message_type 校验消息；未知类型或非法内容抛出异常。"""
    msg_type = raw.get("message_type")
    model = MESSAGE_MODELS.get(msg_type)
    if model is None:
        raise UnsupportedMessageType(f"不支持的消息类型：{msg_type!r}")
    return model.model_validate(raw)


def handle_message(db: Session, raw: dict) -> dict:
    msg = validate(raw)
    t = msg.message_type

    if t == "HEARTBEAT":
        return _heartbeat(db, msg)
    if t == "DEVICE_STATUS":
        return _device_status(db, msg)
    if t == "TELEMETRY":
        return _telemetry(db, msg)
    if t == "RISK_UPDATE":
        return _risk_update(db, msg)
    if t == "EVENT_CREATED":
        return _event_created(db, msg)
    if t == "COMMAND_RESULT":
        return _command_result(db, msg)
    # 升级结果：推进 OTA 任务并重算部署状态（UPDATE_RESULT 只由设备回传）
    if t == "UPDATE_RESULT":
        result = apply_update_result(db, str(msg.device_id), msg.payload)
        result["handled"] = True
        result["message_type"] = t
        return result
    # COMMAND / MODEL_UPDATE 为云端下行消息，本服务不消费
    return {"handled": False, "message_type": t, "note": "下行消息，非本服务摄入"}


def _get_or_create_device(db: Session, device_id: str) -> models.Device:
    device_id = str(device_id)
    device = db.get(models.Device, device_id)
    if device is None:
        # 本地部署：新设备默认归入演示组织，便于验证组织级数据隔离
        device = models.Device(
            id=device_id,
            name=device_id,
            organization_id=settings.bootstrap_organization_id,
        )
        db.add(device)
    return device


def _heartbeat(db: Session, msg: HeartbeatMessage) -> dict:
    device = _get_or_create_device(db, msg.device_id)
    device.last_seen_at = now_utc()
    device.device_status = "ONLINE"
    p = msg.payload
    if p.agent_version:
        device.agent_version = p.agent_version
    if p.model_version:
        device.model_version = p.model_version
    if p.device_type:
        device.device_type = p.device_type
    if p.platform:
        device.platform = p.platform
    return {"device_id": device.id, "effect": "heartbeat"}


def _device_status(db: Session, msg: DeviceStatusMessage) -> dict:
    device = _get_or_create_device(db, msg.device_id)
    previous = device.device_status
    device.device_status = msg.payload.device_status.value
    device.last_seen_at = now_utc()
    # 状态由在线转为离线才通知，重复上报不重复打扰
    if device.device_status == "OFFLINE" and previous != "OFFLINE":
        notification_service.notify_device_offline(db, device)
    return {"device_id": device.id, "effect": "device_status", "status": device.device_status}


def _telemetry(db: Session, msg: TelemetryMessage) -> dict:
    device = _get_or_create_device(db, msg.device_id)
    p = msg.payload
    if p.fps is not None:
        device.fps = p.fps
    if p.agent_version:
        device.agent_version = p.agent_version
    if p.model_version:
        device.model_version = p.model_version
    # 最新运行状态快照：列表/详情直接读取，避免每次查询再回表
    device.cpu_percent = p.cpu_percent
    device.gpu_percent = p.gpu_percent
    device.memory_percent = p.memory_percent
    device.disk_free_mb = p.disk_free_mb
    device.queue_depth = p.queue_depth
    device.runtime_at = now_utc()
    device.last_seen_at = now_utc()
    sampled = record_runtime_sample(db, device, p)
    return {"device_id": device.id, "effect": "telemetry", "sampled": sampled}


def _risk_update(db: Session, msg: RiskUpdateMessage) -> dict:
    p = msg.payload
    did = str(msg.device_id)
    state = db.get(models.RiskState, did)
    # 乱序补传保护：较旧的推理时间不得覆盖较新的实时状态，也不进入历史采样
    if (
        state is not None
        and state.inferred_at is not None
        and p.inferred_at is not None
        and p.inferred_at < state.inferred_at
    ):
        return {
            "device_id": did,
            "effect": "risk_update_stale",
            "latest_inferred_at": state.inferred_at,
        }
    if state is None:
        state = models.RiskState(device_id=did)
        db.add(state)
    state.camera_id = str(p.camera_id) if p.camera_id else None
    state.resident_id = str(p.resident_id) if p.resident_id else None
    state.risk = p.risk
    state.risk_level = p.risk_level.value
    state.model_version = p.model_version
    state.inferred_at = p.inferred_at
    state.received_at = now_utc()
    inferred_at = p.inferred_at
    if inferred_at is None:
        inferred_at = int(now_utc().timestamp() * 1000)
    sampled = record_risk_sample(
        db,
        device_id=did,
        camera_id=state.camera_id,
        resident_id=state.resident_id,
        risk=p.risk,
        risk_level=state.risk_level,
        model_version=p.model_version,
        inferred_at=inferred_at,
    )

    effect = "risk_update"
    pushes = []
    device = db.get(models.Device, did)
    rule, _fallback = match_rule(
        db, device.organization_id if device else None, state.risk_level, p.risk
    )
    sustained = rule.sustained_seconds if rule is not None else None
    if rule is not None and sustained and sustained > 0:
        window_start = inferred_at - sustained * 1000
        samples = (
            db.query(models.RiskSample)
            .filter(
                models.RiskSample.device_id == did,
                models.RiskSample.inferred_at >= window_start,
            )
            .all()
        )
        hit_ratio = getattr(rule, "sustained_min_hit_ratio", 1.0)
        hit_ratio = 1.0 if hit_ratio is None else float(hit_ratio)
        hits = sum(1 for sample in samples if sample.risk >= rule.min_risk)
        covered = (
            len(samples) >= 2
            and hits / len(samples) >= hit_ratio
            and (inferred_at - min(sample.inferred_at for sample in samples))
            >= sustained * 1000
        )
        if covered:
            since = now_utc() - timedelta(seconds=rule.cooldown_seconds or sustained)
            duplicate = (
                db.query(models.Alarm)
                .filter(
                    models.Alarm.device_id == did,
                    models.Alarm.trigger_type == "SUSTAINED_RISK",
                    models.Alarm.created_at >= since,
                )
                .first()
            )
            if duplicate is None:
                alarm = models.Alarm(
                    alarm_id=str(uuid.uuid4()),
                    event_id=None,
                    trigger_type="SUSTAINED_RISK",
                    camera_id=state.camera_id,
                    device_id=did,
                    organization_id=device.organization_id if device else None,
                    alarm_status="NEW",
                    risk=max(sample.risk for sample in samples),
                    risk_level=state.risk_level,
                    created_at=now_utc(),
                )
                db.add(alarm)
                db.add(
                    models.AlarmAction(
                        alarm_id=alarm.alarm_id,
                        action="CREATED",
                        occurred_at=alarm.created_at,
                        detail=(
                            f"rule={rule.name}; sustained={sustained}s; "
                            f"samples={len(samples)}"
                        ),
                    )
                )
                notification_service.notify_alarm_created(
                    db, alarm, resident_id=state.resident_id
                )
                pushes.append(
                    {"type": "ALARM_CREATED", "data": alarm_dict(alarm, None)}
                )
                effect = "risk_update+sustained_alarm_created"

    result = {
        "device_id": did,
        "effect": effect,
        "risk_level": state.risk_level,
        "sampled": sampled,
    }
    if pushes:
        result["_push"] = pushes
    return result


def _event_created(db: Session, msg: EventCreatedMessage) -> dict:
    p = msg.payload
    # 幂等：event_id 已存在则跳过，不重复建单
    existing = db.query(models.Event).filter(models.Event.event_id == str(p.event_id)).first()
    if existing is not None:
        return {"event_id": str(p.event_id), "effect": "deduplicated"}

    device = _get_or_create_device(db, msg.device_id)
    room_id = str(p.room_id) if p.room_id else (device.room_id or None)
    resident_id = str(p.resident_id) if p.resident_id else None
    if resident_id is None and room_id:
        resident = (
            db.query(models.Resident)
            .filter(models.Resident.room_id == room_id)
            .first()
        )
        resident_id = str(resident.resident_id) if resident else None
    event = models.Event(
        event_id=str(p.event_id),
        device_id=str(msg.device_id),
        organization_id=device.organization_id,
        camera_id=str(p.camera_id) if p.camera_id else None,
        resident_id=resident_id,
        room_id=room_id,
        risk=p.risk,
        risk_level=p.risk_level.value,
        model_version=p.model_version,
        created_at=p.created_at,
    )
    db.add(event)
    effect = "event_created"
    pushes = []

    # 告警规则：等级/风险阈值命中才建单；同设备冷却窗口内只保留首条
    rule, fallback = match_rule(db, device.organization_id, p.risk_level.value, p.risk)
    if rule is not None or fallback:
        if is_suppressed(db, str(msg.device_id), rule):
            return {"event_id": str(p.event_id), "effect": "event_created+alarm_suppressed"}
        alarm = models.Alarm(
            alarm_id=str(uuid.uuid4()),
            event_id=str(p.event_id),
            device_id=str(msg.device_id),
            organization_id=device.organization_id,
            alarm_status="NEW",
            risk=p.risk,
            risk_level=p.risk_level.value,
            created_at=now_utc(),
        )
        db.add(alarm)
        db.add(
            models.AlarmAction(
                alarm_id=alarm.alarm_id,
                action="CREATED",
                occurred_at=alarm.created_at,
                detail=(
                    f"rule={rule.name}; risk_level={alarm.risk_level}"
                    if rule is not None
                    else f"rule=builtin-default; risk_level={alarm.risk_level}"
                ),
            )
        )
        effect = "event_created+alarm_created"
        pushes.append({"type": "ALARM_CREATED", "data": alarm_dict(alarm, event)})
        # 与告警同事务写通知（Outbox），提交后由后台任务投递
        room = db.get(models.Room, event.room_id) if event.room_id else None
        notification_service.notify_alarm_created(
            db, alarm, room_name=room.name if room else None, resident_id=event.resident_id
        )

    return {"event_id": str(p.event_id), "effect": effect, "_push": pushes}


def _command_result(db: Session, msg: CommandResultMessage) -> dict:
    """回执推进命令状态：SUCCESS -> SUCCESS，FAILED -> FAILED。未知命令按幂等忽略。"""
    p = msg.payload
    command_id = str(p.command_id)
    command = db.get(models.Command, command_id)
    if command is None:
        return {"command_id": command_id, "effect": "command_not_found"}

    command.task_status = "SUCCESS" if p.result.value == "SUCCESS" else "FAILED"
    command.result = p.result.value
    command.error_code = p.error_code
    command.message = p.message
    command.finished_at = now_utc()
    return {
        "command_id": command_id,
        "effect": "command_result",
        "status": command.task_status,
        "_push": [{"type": "COMMAND_UPDATED", "data": command_dict(command)}],
    }
