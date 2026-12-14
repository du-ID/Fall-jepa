"""Project authorized PC state into the EquiGuard interface and save display profiles."""

from copy import deepcopy
from datetime import datetime
from math import isfinite
import re
import unicodedata

from .widgets import OPERATORS, ROLE, STATUS, local_time, parse_time


ROOM_PROFILE_KEY = "equiguard_rooms"
ACCOUNT_PROFILE_KEY = "equiguard_profile"
ROOM_LIMITS = {"name": 24, "person": 16, "caregiver": 16, "note": 80}
RISK_STATUS = {
    "SAFE": ("safe", "安全"),
    "WARNING": ("warning", "预警"),
    "CRITICAL": ("high", "高危"),
}


def _workspace(window):
    workspace = window.pages.workspaces
    workspace.sync()
    return workspace


def _signed_in(window):
    state = window.state
    return bool(
        window.controller and (state.get("user") or {}).get("user_id")
        and state.get("diagnostics", {}).get("auth") != "UNAUTHORIZED"
    )


def _cameras(state):
    return [
        (device, camera)
        for device in state.get("devices", [])
        for camera in device.get("cameras", [])
        if isinstance(camera.get("camera_id"), str) and camera["camera_id"]
    ]


def _room_profiles(workspace):
    value = workspace.saved.get(ROOM_PROFILE_KEY)
    return value if isinstance(value, dict) else {}


def _profile_for(profiles, device, camera):
    saved = profiles.get(camera["camera_id"])
    if not isinstance(saved, dict) or saved.get("device_id") != device.get("device_id"):
        return {}
    return saved


def _apply_room(record, profile, *, resident=False):
    if isinstance(profile.get("name"), str):
        record["room_name"] = profile["name"]
    if (
        isinstance(profile.get("person"), str)
        and (not record.get("resident_id") or record.get("resident_id") == profile.get("resident_id"))
    ):
        record["name" if resident else "resident_name"] = profile["person"]
    for field in ("caregiver", "note"):
        if isinstance(profile.get(field), str):
            record[field] = profile[field]
    if record.get("handler_user_id") and "caregiver" in profile:
        record["handler_display_name"] = profile["caregiver"]


def apply_profiles(window):
    """Overlay local display names onto a fresh snapshot while retaining all entity IDs."""
    if not _signed_in(window):
        return
    workspace = _workspace(window)
    profiles = _room_profiles(workspace)
    state = window.state
    by_camera = {}
    by_device = {}
    by_resident = {}
    for device, camera in _cameras(state):
        profile = _profile_for(profiles, device, camera)
        by_device.setdefault(device.get("device_id"), []).append(profile)
        if camera.get("resident_id"):
            by_resident.setdefault(camera["resident_id"], []).append(profile)
        if profile:
            _apply_room(camera, profile)
            by_camera[camera["camera_id"]] = profile
    for resident in state.get("residents", []):
        profile = by_camera.get(resident.get("camera_id"))
        if profile is None and not resident.get("camera_id"):
            options = by_resident.get(resident.get("resident_id"), [])
            profile = options[0] if len(options) == 1 else None
        if profile:
            _apply_room(resident, profile, resident=True)
    event_cameras = {record.get("event_id"): record.get("camera_id") for record in state.get("events", [])}

    def related_profile(record):
        camera_id = record.get("camera_id") or event_cameras.get(record.get("event_id"))
        if camera_id:
            return by_camera.get(camera_id)
        options = by_device.get(record.get("device_id"), [])
        return options[0] if len(options) == 1 else None

    for group in ("events", "alarms"):
        for record in state.get(group, []):
            profile = related_profile(record)
            if profile:
                _apply_room(record, profile)
    inbox = getattr(window, "notifications", None)
    if inbox is not None:
        for record in inbox.items.values():
            profile = related_profile(record)
            if profile:
                _apply_room(record, profile)
    saved_account = workspace.saved.get(ACCOUNT_PROFILE_KEY)
    if isinstance(saved_account, dict) and isinstance(saved_account.get("name"), str):
        user = state["user"]
        user["display_name"] = saved_account["name"]
        for record in state.get("users", []):
            if record.get("user_id") == user["user_id"]:
                record["display_name"] = saved_account["name"]


def _user_name(state, identifier):
    current = state.get("user") or {}
    if current.get("user_id") == identifier:
        record = current
    else:
        record = next((user for user in state.get("users", []) if user.get("user_id") == identifier), {})
    return record.get("display_name") or record.get("username") or identifier or ""


def _owner_name(state, record):
    identifier = record.get("handler_user_id")
    if identifier == (state.get("user") or {}).get("user_id"):
        return _user_name(state, identifier)
    if identifier and "handler_display_name" in record:
        return record["handler_display_name"] or "护理员姓名未填写"
    return _user_name(state, identifier) or "尚未分派"


def owner_name(window, record):
    return _owner_name(window.state, record)


def record_profile(window, record):
    """Apply the same display overlay to an authorized detail response."""
    result = deepcopy(record)
    if not _signed_in(window):
        return result
    camera_id = record.get("camera_id")
    if not camera_id and record.get("event_id"):
        event = next((entry for entry in window.state.get("events", [])
                      if entry.get("event_id") == record["event_id"]), {})
        camera_id = event.get("camera_id")
    choices = [
        (device, camera) for device, camera in _cameras(window.state)
        if camera["camera_id"] == camera_id
    ] if camera_id else [
        (device, camera) for device, camera in _cameras(window.state)
        if device.get("device_id") == record.get("device_id")
    ]
    if len(choices) == 1:
        device, camera = choices[0]
        profile = _profile_for(_room_profiles(_workspace(window)), device, camera)
        if profile:
            _apply_room(result, profile)
    return result


def _camera_reference(record, by_camera, by_device):
    identifier = record.get("camera_id")
    if identifier:
        return by_camera.get(identifier)
    options = by_device.get(record.get("device_id"), [])
    return options[0] if len(options) == 1 else None


def _status(risk_level):
    return RISK_STATUS.get(risk_level, ("unknown", "暂无风险数据"))


def _score(value):
    if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1:
        return None
    return round(value * 100)


def _timestamp(value):
    return value if type(value) is int and value >= 0 else None


def _is_today(record):
    value = parse_time(record.get("created_at"))
    return bool(value and value.date() == datetime.now().astimezone().date())


def _room(window, device, camera, state):
    status, label = _status(camera.get("risk_level"))
    device_status = device.get("device_status")
    online = device_status in {"ONLINE", "DEGRADED"}
    if getattr(window, "relay_mode", False):
        online = device_status != "OFFLINE" and camera.get("source_status") == "streaming"
    if not online:
        status, label = ("error", "设备故障") if device_status == "ERROR" else ("offline", "离线")
    score = _score(camera.get("risk")) if online else None
    if "caregiver" in camera:
        caregiver = camera["caregiver"]
    else:
        related = [
            alarm for alarm in state.get("alarms", [])
            if alarm.get("camera_id") == camera["camera_id"] and alarm.get("handler_user_id")
            and alarm.get("status") != "RESOLVED"
        ]
        latest = max(related, key=lambda alarm: alarm.get("updated_at") or alarm.get("created_at") or 0, default={})
        caregiver = _user_name(state, latest.get("handler_user_id")) if latest else ""
    return {
        "id": camera["camera_id"], "camera_id": camera["camera_id"],
        "device_id": device.get("device_id"), "resident_id": camera.get("resident_id"),
        "name": camera.get("room_name") or camera.get("name") or camera["camera_id"],
        "person": camera.get("resident_name") or "住户未填写",
        "caregiver": caregiver, "note": camera.get("note") or "",
        "status": status, "label": label, "score": score, "online": online,
        "inferred_at": _timestamp(camera.get("inferred_at")),
        "device_status": device_status, "source_status": camera.get("source_status"),
    }


def _event(record, by_camera, by_device):
    room = _camera_reference(record, by_camera, by_device)
    status, label = _status(record.get("risk_level"))
    created = _timestamp(record.get("created_at"))
    person = record.get("resident_name")
    if room and (not record.get("resident_id") or record.get("resident_id") == room.get("resident_id")):
        person = room["person"]
    return {
        "event_id": record.get("event_id"), "id": room["id"] if room else record.get("camera_id"),
        "camera_id": record.get("camera_id"), "device_id": record.get("device_id"),
        "resident_id": record.get("resident_id"),
        "name": (room or {}).get("name") or record.get("room_name") or record.get("camera_name") or "未知房间",
        "person": person or (room or {}).get("person") or "住户未填写",
        "time": local_time(created, "%H:%M:%S"), "created_at": created,
        "status": status, "label": label, "score": _score(record.get("risk")),
        "risk_level": record.get("risk_level"), "model_version": record.get("model_version"),
        "video_available": record.get("video_available"), "result": record.get("result"),
    }


def _alert(record, state, by_camera, by_device, events):
    event = events.get(record.get("event_id"), {})
    related = {**event, **record}
    projection = _event(related, by_camera, by_device)
    owner_id = record.get("handler_user_id")
    owner = _owner_name(state, record)
    return {
        **projection, "alarm_id": record.get("alarm_id"), "handler_user_id": owner_id,
        "owner": owner, "alarm_status": record.get("status"),
        "disposition": STATUS.get(record.get("status"), "状态未知"),
        "updated_at": _timestamp(record.get("updated_at")),
        "acknowledged_at": _timestamp(record.get("acknowledged_at")),
        "resolved_at": _timestamp(record.get("resolved_at")),
    }


def present(window):
    """Return JSON-safe, authorized display data for the embedded interface."""
    apply_profiles(window)
    state = window.state
    signed_in = _signed_in(window)
    if not signed_in:
        return {
            "signedIn": False, "profile": {"name": "", "can_operate": False, "can_edit_rooms": False},
            "rooms": [], "events": [], "alerts": [], "notifications": [],
            "devices": [], "models": [], "stats": {},
            "connection": {"mode": getattr(window, "mode_name", "")},
        }
    user = state.get("user") or {}
    can_operate = user.get("role") in OPERATORS
    rooms = [_room(window, device, camera, state) for device, camera in _cameras(state)]
    by_camera = {room["id"]: room for room in rooms}
    by_device = {}
    for room in rooms:
        by_device.setdefault(room["device_id"], []).append(room)
    records = sorted(state.get("events", []), key=lambda record: record.get("created_at") or 0, reverse=True)
    events = [_event(record, by_camera, by_device) for record in records]
    event_records = {record["event_id"]: record for record in records}
    active = [record for record in state.get("alarms", []) if record.get("status") != "RESOLVED"]
    active.sort(key=lambda record: (record.get("risk_level") != "CRITICAL", -(record.get("created_at") or 0)))
    alerts = [_alert(record, state, by_camera, by_device, event_records) for record in active]
    workspace = _workspace(window)
    inbox = getattr(window, "notifications", None)
    notifications = []
    if inbox is not None:
        allowed = {alarm["alarm_id"]: alarm for alarm in state.get("alarms", [])}
        for cached in inbox.recent():
            alarm = allowed.get(cached.get("alarm_id"))
            if alarm is None:
                continue
            if workspace.notification_allowed(alarm):
                notifications.append({
                    **_alert(alarm, state, by_camera, by_device, event_records),
                    "read": alarm["alarm_id"] in inbox.read,
                })
    devices = [
        {key: deepcopy(device[key]) for key in (
            "device_id", "name", "device_status", "model_version", "edge_version",
            "last_seen", "fps", "cpu", "gpu", "memory",
        ) if key in device}
        for device in state.get("devices", [])
    ]
    models = [
        {key: deepcopy(model[key]) for key in (
            "model_id", "name", "model_version", "stage", "dataset_version", "deployed_devices", "metrics",
        ) if key in model}
        for model in state.get("models", [])
    ]
    lead_times = [
        value for record in records if record.get("result") == "CONFIRMED_FALL"
        and _is_today(record) and type(value := record.get("lead_time_ms")) in (int, float)
        and isfinite(value) and value >= 0
    ]
    durations = [
        record["resolved_at"] - record["created_at"] for record in state.get("alarms", [])
        if record.get("status") == "RESOLVED" and _is_today(record)
        and _timestamp(record.get("resolved_at")) is not None
        and _timestamp(record.get("created_at")) is not None
        and record["resolved_at"] >= record["created_at"]
    ]
    diagnostics = state.get("diagnostics", {})
    return {
        "signedIn": True,
        "profile": {
            "name": user.get("display_name") or user.get("username") or "当前账号",
            "role": user.get("role"), "role_name": ROLE.get(user.get("role"), "角色未知"),
            "user_id": user.get("user_id"), "organization_id": user.get("organization_id"),
            "can_operate": can_operate, "can_edit_rooms": can_operate,
        },
        "rooms": rooms, "events": events, "alerts": alerts, "notifications": notifications,
        "devices": devices, "models": models,
        "stats": {
            "active": len(active), "pending": sum(record.get("status") == "NEW" for record in active),
            "assigned": sum(record.get("status") in {"ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"} for record in active),
            "online": sum(device.get("device_status") in {"ONLINE", "DEGRADED"} for device in devices),
            "total": len(devices), "residents": len(state.get("residents", [])),
            "warning": sum(_is_today(record) and record.get("risk_level") == "WARNING" for record in records),
            "critical": sum(_is_today(record) and record.get("risk_level") == "CRITICAL" for record in records),
            "lead_time_ms": sum(lead_times) / len(lead_times) if lead_times else None,
            "resolve_time_ms": sum(durations) / len(durations) if durations else None,
        },
        "connection": {
            "mode": getattr(window, "mode_name", ""),
            **{key: diagnostics.get(key) for key in (
                "api", "websocket", "auth", "api_error", "websocket_error", "auth_error",
                "last_sync_at", "last_message_at",
            )},
        },
    }


def _text(value, limit, required, field):
    if not isinstance(value, str):
        return None, f"请输入{field}"
    value = value.strip()
    if not value and required:
        return value, f"请输入{field}"
    try:
        length = len(value.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return value, f"{field}包含无效字符"
    return value, f"{field}不能超过 {limit} 个字" if length > limit else ""


def _normal_name(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).lower()


def save_room(window, identifier, fields):
    if not _signed_in(window) or (window.state.get("user") or {}).get("role") not in OPERATORS:
        return {"ok": False, "errors": {}, "message": "当前账号没有编辑监护资料的权限。"}
    if not isinstance(fields, dict):
        return {"ok": False, "errors": {}, "message": "提交的资料格式无效。"}
    if fields.keys() - ROOM_LIMITS.keys():
        return {"ok": False, "errors": {}, "message": "提交的资料包含不支持的字段。"}
    current = next(((device, camera) for device, camera in _cameras(window.state) if camera["camera_id"] == identifier), None)
    if current is None:
        return {"ok": False, "errors": {}, "message": "该通道已不在当前账号的可见范围内，请重新同步。"}
    labels = {"name": "房间名称", "person": "住户姓名", "caregiver": "护理员姓名", "note": "备注"}
    values, errors = {}, {}
    for field, limit in ROOM_LIMITS.items():
        values[field], error = _text(fields.get(field, ""), limit, field in {"name", "person"}, labels[field])
        if error:
            errors[field] = error
    if not errors.get("name"):
        for room in present(window)["rooms"]:
            if room["id"] != identifier and _normal_name(room["name"]) == _normal_name(values["name"]):
                errors["name"] = "该房间名称已被使用，请换一个名称"
                break
    if errors:
        return {"ok": False, "errors": errors, "message": "请检查资料后保存。"}
    workspace = _workspace(window)
    profiles = {**_room_profiles(workspace), identifier: {
        **values, "device_id": current[0].get("device_id"), "resident_id": current[1].get("resident_id"),
    }}
    if not workspace.save({ROOM_PROFILE_KEY: profiles}):
        return {"ok": False, "errors": {}, "message": "资料保存失败，请检查本机工作区是否可写。"}
    apply_profiles(window)
    return {"ok": True, "errors": {}, "message": "资料已保存，相关页面已同步更新。"}


def save_profile(window, name):
    if not _signed_in(window):
        return {"ok": False, "errors": {}, "message": "请先登录后编辑账户资料。"}
    value, error = _text(name, 16, True, "账户显示名称")
    if error:
        return {"ok": False, "errors": {"name": error}, "message": "请检查账户显示名称。"}
    workspace = _workspace(window)
    if not workspace.save({ACCOUNT_PROFILE_KEY: {"name": value}}):
        return {"ok": False, "errors": {}, "message": "账户名称保存失败，请检查本机工作区是否可写。"}
    apply_profiles(window)
    return {"ok": True, "errors": {}, "message": "账户名称已保存。"}
