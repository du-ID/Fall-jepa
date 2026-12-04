"""ORM -> 契约 JSON 的字段映射。

契约时间统一为 UTC Unix 毫秒整数；SQLite 读回的 datetime 为 naive，
此处在序列化时统一补 UTC 时区，避免按本地时区解释导致偏移。
"""
from datetime import datetime, timezone

from . import models


def to_ms(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def event_dict(event: models.Event, room_name: str | None = None) -> dict:
    return {
        "event_id": event.event_id,
        "device_id": event.device_id,
        "camera_id": event.camera_id,
        "resident_id": event.resident_id,
        "room_id": event.room_id,
        "room_name": room_name,
        "risk": event.risk,
        "risk_level": event.risk_level,
        "model_version": event.model_version,
        "created_at": event.created_at,
        "received_at": to_ms(event.received_at),
        "feedback": (
            {"result": event.result, "notes": event.feedback_notes}
            if event.result
            else None
        ),
    }


def recording_dict(recording: models.Recording) -> dict:
    return {
        "recording_id": recording.recording_id,
        "event_id": recording.event_id,
        "device_id": recording.device_id,
        "status": recording.status,
        "object_key": recording.object_key,
        "content_type": recording.content_type,
        "size_bytes": recording.size_bytes,
        "duration_ms": recording.duration_ms,
        "sha256": recording.sha256,
        "created_at": to_ms(recording.created_at),
        "uploaded_at": to_ms(recording.uploaded_at),
    }


def live_session_dict(
    session: models.LiveSession,
    viewer_count: int = 0,
    recording_url: str | None = None,
) -> dict:
    return {
        "session_id": session.session_id,
        "device_id": session.device_id,
        "camera_id": session.camera_id,
        "organization_id": session.organization_id,
        "requester_user_id": session.requester_user_id,
        "status": session.status,
        "created_at": to_ms(session.created_at),
        "expires_at": to_ms(session.expires_at),
        "activated_at": to_ms(session.activated_at),
        "ended_at": to_ms(session.ended_at),
        "end_reason": session.end_reason,
        # 会话级画质参数：多观看者共用同一路流，参数以首个申请者为准
        "width": session.width,
        "height": session.height,
        "fps": session.fps,
        "jpeg_quality": session.quality,
        "viewer_count": viewer_count,
        # 录像留存（Edge 录制后回传）
        "recording_status": session.recording_status,
        "recording_size_bytes": session.recording_size_bytes,
        "recording_duration_ms": session.recording_duration_ms,
        "recording_url": recording_url,
    }


def alarm_dict(
    alarm: models.Alarm,
    event: models.Event | None = None,
    room_name: str | None = None,
    escalation_level: int = 0,
    escalated_at: int | None = None,
) -> dict:
    return {
        "alarm_id": alarm.alarm_id,
        "event_id": alarm.event_id,
        "camera_id": alarm.camera_id or (event.camera_id if event else None),
        "trigger_type": alarm.trigger_type,
        "device_id": alarm.device_id,
        "alarm_status": alarm.alarm_status,
        "risk": alarm.risk,
        "risk_level": alarm.risk_level,
        "organization_id": alarm.organization_id,
        "resident_id": event.resident_id if event else None,
        "room_id": event.room_id if event else None,
        "room_name": room_name,
        "assignee_user_id": alarm.assignee_user_id,
        "deferred_until": to_ms(alarm.deferred_until),
        "defer_reason": alarm.defer_reason,
        "escalation_level": escalation_level,
        "escalated_at": escalated_at,
        "created_at": to_ms(alarm.created_at),
        "acknowledged_at": to_ms(alarm.acknowledged_at),
        "resolved_at": to_ms(alarm.resolved_at),
    }


def alarm_detail_dict(
    alarm: models.Alarm,
    event: models.Event | None,
    actions: list[models.AlarmAction] | None = None,
    room_name: str | None = None,
) -> dict:
    data = alarm_dict(alarm, event, room_name)
    data["result"] = alarm.result
    data["notes"] = alarm.notes
    created = to_ms(alarm.created_at)
    acknowledged = to_ms(alarm.acknowledged_at)
    resolved = to_ms(alarm.resolved_at)
    # 响应耗时 = 创建 -> 确认收到；处理耗时 = 确认 -> 关闭，用于考核与统计
    data["response_ms"] = acknowledged - created if acknowledged is not None and created is not None else None
    data["handle_ms"] = resolved - acknowledged if resolved is not None and acknowledged is not None else None

    if actions:
        timeline = [
            {
                "action": item.action,
                "actor_user_id": item.actor_user_id,
                "occurred_at": to_ms(item.occurred_at),
                "detail": item.detail,
            }
            for item in actions
        ]
        # 历史告警没有 CREATED 动作行，补一条保持时间线完整
        if not any(item["action"] == "CREATED" for item in timeline):
            timeline.insert(0, {"action": "CREATED", "occurred_at": created})
        data["actions"] = timeline
        escalations = [item for item in timeline if item["action"] == "ESCALATED"]
        data["escalation_level"] = len(escalations)
        data["escalated_at"] = escalations[-1]["occurred_at"] if escalations else None
        return data

    # 兼容升级前的告警：按时间戳推导时间线
    legacy = [{"action": "CREATED", "occurred_at": created}]
    if alarm.assignee_user_id:
        legacy.append(
            {
                "action": "ASSIGNED",
                "actor_user_id": alarm.assignee_user_id,
                "occurred_at": acknowledged if acknowledged is not None else created,
            }
        )
    if alarm.acknowledged_at:
        legacy.append(
            {
                "action": "ACKNOWLEDGED",
                "actor_user_id": alarm.assignee_user_id,
                "occurred_at": acknowledged,
            }
        )
    if alarm.started_at:
        legacy.append(
            {
                "action": "IN_PROGRESS",
                "actor_user_id": alarm.assignee_user_id,
                "occurred_at": to_ms(alarm.started_at),
            }
        )
    if alarm.resolved_at:
        legacy.append(
            {
                "action": "RESOLVED",
                "actor_user_id": alarm.assignee_user_id,
                "occurred_at": resolved,
                "detail": alarm.result,
            }
        )
    data["actions"] = legacy
    return data


def alarm_rule_dict(rule: models.AlarmRule) -> dict:
    return {
        "rule_id": rule.rule_id,
        "organization_id": rule.organization_id,
        "name": rule.name,
        "risk_level": rule.risk_level,
        "min_risk": rule.min_risk,
        "cooldown_seconds": rule.cooldown_seconds,
        "sustained_seconds": rule.sustained_seconds,
        "sustained_min_hit_ratio": rule.sustained_min_hit_ratio,
        "escalate_after_seconds": rule.escalate_after_seconds,
        "escalate_to_role": rule.escalate_to_role,
        "escalation_levels": rule.escalation_levels or [],
        "status": rule.status,
        "created_at": to_ms(rule.created_at),
        "updated_at": to_ms(rule.updated_at),
    }


def command_dict(command: models.Command) -> dict:
    return {
        "command_id": command.command_id,
        "device_id": command.device_id,
        "command_type": command.command_type,
        "parameters": command.parameters,
        "status": command.task_status,
        "result": command.result,
        "error_code": command.error_code,
        "message": command.message,
        "issued_at": to_ms(command.issued_at),
        "expires_at": to_ms(command.expires_at),
        "finished_at": to_ms(command.finished_at),
    }


def user_dict(user: models.User) -> dict:
    return {
        "user_id": user.user_id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "organization_id": user.organization_id,
        "is_active": user.is_active,
        "created_at": to_ms(user.created_at),
    }


def push_token_dict(token: models.PushToken) -> dict:
    return {
        "token_id": token.token_id,
        "platform": token.platform,
        "app_version": token.app_version,
        "status": token.status,
        "created_at": to_ms(token.created_at),
        "updated_at": to_ms(token.updated_at),
    }


def notification_dict(item: models.Notification) -> dict:
    return {
        "notification_id": item.notification_id,
        "type": item.notification_type,
        "severity": item.severity,
        "title": item.title,
        "body": item.body,
        "alarm_id": item.alarm_id,
        "event_id": item.event_id,
        "device_id": item.device_id,
        "resident_id": item.resident_id,
        "delivery_status": item.delivery_status,
        "read": item.read_at is not None,
        "attempts": item.attempts,
        "error": item.error,
        "read_at": to_ms(item.read_at),
        "clicked_at": to_ms(item.clicked_at),
        "sent_at": to_ms(item.sent_at),
        "delivered_at": to_ms(item.delivered_at),
        "created_at": to_ms(item.created_at),
    }


def notification_preference_dict(
    pref: models.NotificationPreference | None, user_id: str
) -> dict:
    """未设置过偏好时返回空默认值，前端无需区分「没有记录」和「全部关闭」。"""
    return {
        "user_id": user_id,
        "muted_types": list(pref.muted_types or []) if pref else [],
        "muted_levels": list(pref.muted_levels or []) if pref else [],
        "quiet_start_hour": pref.quiet_start_hour if pref else None,
        "quiet_end_hour": pref.quiet_end_hour if pref else None,
        "updated_at": to_ms(pref.updated_at) if pref else None,
    }


def organization_dict(organization: models.Organization) -> dict:
    return {
        "organization_id": organization.organization_id,
        "code": organization.code,
        "name": organization.name,
        "status": organization.status,
        "created_at": to_ms(organization.created_at),
        "updated_at": to_ms(organization.updated_at),
    }


def room_dict(room: models.Room) -> dict:
    return {
        "room_id": room.room_id,
        "organization_id": room.organization_id,
        "name": room.name,
        "floor_no": room.floor_no,
        "status": room.status,
        "created_at": to_ms(room.created_at),
        "updated_at": to_ms(room.updated_at),
    }


def resident_dict(resident: models.Resident) -> dict:
    return {
        "resident_id": resident.resident_id,
        "organization_id": resident.organization_id,
        "name": resident.name,
        "gender": resident.gender,
        "birth_year": resident.birth_year,
        "room_id": resident.room_id,
        "bed_no": resident.bed_no,
        "care_level": resident.care_level,
        "status": resident.status,
        "notes": resident.notes,
        "created_at": to_ms(resident.created_at),
        "updated_at": to_ms(resident.updated_at),
    }


def model_dict(model: models.Model) -> dict:
    return {
        "model_id": model.model_id,
        "model_version": model.model_version,
        "lifecycle": model.lifecycle,
        "artifact_url": model.artifact_url,
        "sha256": model.sha256,
        "size_bytes": model.size_bytes,
        "min_edge_version": model.min_edge_version,
        "dataset_version": model.dataset_version,
        "metrics": model.metrics,
        "created_at": to_ms(model.created_at),
    }


def deployment_dict(
    deployment: models.Deployment,
    model_version: str | None = None,
    counts: dict | None = None,
) -> dict:
    counts = counts or {}
    return {
        "deployment_id": deployment.deployment_id,
        "model_id": deployment.model_id,
        "model_version": model_version,
        "status": deployment.status,
        "kind": deployment.kind,
        "canary_percent": deployment.canary_percent,
        "target_device_count": counts.get("target", 0),
        "succeeded_device_count": counts.get("succeeded", 0),
        "failed_device_count": counts.get("failed", 0),
        "pending_device_count": counts.get("pending", 0),
        "sent_device_count": counts.get("sent", 0),
        "reason": deployment.reason,
        "timeout_at": to_ms(deployment.expires_at),
        "created_at": to_ms(deployment.created_at),
        "updated_at": to_ms(deployment.updated_at),
    }


def deployment_target_dict(task: models.DeploymentTask, device_name: str | None = None) -> dict:
    return {
        "device_id": task.device_id,
        "device_name": device_name,
        "status": task.status,
        "from_version": task.from_version,
        "error_code": task.error_code,
        "message": task.message,
        "updated_at": to_ms(task.updated_at),
    }


def app_release_dict(release: models.AppRelease) -> dict:
    return {
        "app_release_id": release.app_release_id,
        "platform": release.platform,
        "channel": release.channel,
        "version": release.version,
        "build_number": release.build_number,
        "artifact_url": release.artifact_url,
        "sha256": release.sha256,
        "size_bytes": release.size_bytes,
        "release_notes": release.release_notes,
        "force_update": release.force_update,
        "min_supported_version": release.min_supported_version,
        "min_os_version": release.min_os_version,
        "status": release.status,
        "rollout_percent": release.rollout_percent,
        "target_organization_ids": release.target_organization_ids or [],
        "rollout_plan": release.rollout_plan,
        "published_at": to_ms(release.published_at),
        "created_by": release.created_by,
        "created_at": to_ms(release.created_at),
    }


def app_install_dict(install: models.AppInstall, user: models.User | None = None) -> dict:
    return {
        "install_id": install.install_id,
        "install_key": install.install_key,
        "user_id": install.user_id,
        "username": user.username if user else None,
        "display_name": user.display_name if user else None,
        "platform": install.platform,
        "channel": install.channel,
        "app_version": install.app_version,
        "build_number": install.build_number,
        "os_version": install.os_version,
        "device_model": install.device_model,
        "first_seen_at": to_ms(install.first_seen_at),
        "last_seen_at": to_ms(install.last_seen_at),
    }


def audit_dict(log: models.AuditLog) -> dict:
    return {
        "audit_id": log.audit_id,
        "actor_user_id": log.actor_user_id,
        "actor_role": log.actor_role,
        "organization_id": log.organization_id,
        "action": log.action,
        "resource_type": log.resource_type,
        "resource_id": log.resource_id,
        "result": log.result,
        "occurred_at": log.occurred_at,
        "trace_id": log.trace_id,
        "client_ip": log.client_ip,
        "client_type": log.client_type,
        "detail": log.detail,
    }
