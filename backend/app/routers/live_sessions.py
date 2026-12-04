"""实时视频预览会话。

链路：控制台申请会话 -> Cloud 签发短期 HMAC token -> Edge 轮询待接入会话并 ack
-> 客户端凭 token 直连 Edge 的 MJPEG 流。Cloud 不转发视频，只做鉴权与状态机。

权限对齐契约 `video.live`：SYSTEM_ADMIN 全局、ORGANIZATION_ADMIN / CARE_STAFF 本组织、
FAMILY 仅照护对象（设备房间需关联其绑定住户）、VIEWER 无授权模型直接拒绝。
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from .. import live_session, models
from ..audit import record
from ..config import settings
from ..db import get_db
from ..deps import (
    CARE_STAFF,
    FAMILY,
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    bound_resident_ids,
    require_roles,
    visible_organization,
)
from ..device_auth import ensure_device_token
from ..errors import AppError
from ..models import User
from ..response import ok
from ..serializers import live_session_dict

router = APIRouter(tags=["videos"])

LIVE_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN, CARE_STAFF, FAMILY)
SESSION_ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)


class AckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str


class CreateLiveSessionRequest(BaseModel):
    """画质预设；同一设备共享会话，参数以首个申请者为准。"""

    model_config = ConfigDict(extra="forbid")
    width: int | None = None
    height: int | None = None
    fps: int | None = None
    quality: int | None = None
    # 多摄像头设备的通道选择；单摄像头/未指定时忽略
    camera_id: str | None = None


class RecordingReport(BaseModel):
    """Edge 录制完成后的回传，走设备令牌通道。"""

    model_config = ConfigDict(extra="forbid")
    device_id: str
    status: str
    size_bytes: int | None = None
    duration_ms: int | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _family_rooms(db: Session, user: User, organization_id: str | None) -> set[str]:
    resident_ids = bound_resident_ids(db, user)
    if not resident_ids:
        return set()
    query = db.query(models.Resident.room_id).filter(
        models.Resident.resident_id.in_(resident_ids),
        models.Resident.status == "ACTIVE",
    )
    if organization_id:
        query = query.filter(models.Resident.organization_id == organization_id)
    return {row[0] for row in query.all() if row[0]}


def _load_visible_device(db: Session, user: User, device_id: str) -> models.Device:
    device = db.get(models.Device, device_id)
    scope = visible_organization(user)
    # 跨组织按 404 返回，避免通过状态码差异探测资源存在性；已逻辑删除的设备同样视为不存在
    if (
        device is None
        or not device.is_active
        or (scope is not None and device.organization_id != scope)
    ):
        raise AppError(404, "DEVICE_NOT_FOUND", "设备不存在")
    if user.role == FAMILY:
        # 家属只允许查看已绑定住户所在房间的设备
        if not device.room_id or device.room_id not in _family_rooms(
            db, user, device.organization_id
        ):
            raise AppError(404, "DEVICE_NOT_FOUND", "设备不存在")
    return device


def _viewer_row(db: Session, session_id: str, user_id: str) -> models.LiveSessionViewer | None:
    return (
        db.query(models.LiveSessionViewer)
        .filter(
            models.LiveSessionViewer.session_id == session_id,
            models.LiveSessionViewer.user_id == user_id,
        )
        .first()
    )


def _active_viewer_count(db: Session, session_id: str) -> int:
    return (
        db.query(models.LiveSessionViewer)
        .filter(
            models.LiveSessionViewer.session_id == session_id,
            models.LiveSessionViewer.left_at.is_(None),
        )
        .count()
    )


def _join_viewer(db: Session, session: models.LiveSession, user_id: str) -> bool:
    """加入观看；返回是否为新增/重新加入的观看者。"""
    row = _viewer_row(db, session.session_id, user_id)
    if row is None:
        db.add(
            models.LiveSessionViewer(session_id=session.session_id, user_id=user_id)
        )
        return True
    if row.left_at is not None:
        row.left_at = None
        row.joined_at = _now()
        return True
    return False


def _resolve_quality(body: CreateLiveSessionRequest | None) -> dict:
    """校验画质预设，返回会话级参数；不允许任意分辨率/帧率/质量打到 Edge。"""
    params = {"width": 640, "height": 360, "fps": 8, "quality": 70}
    if body is None:
        return params
    if body.width is not None or body.height is not None:
        if (body.width, body.height) not in live_session.RESOLUTIONS:
            raise AppError(
                422,
                "COMMON_VALIDATION_FAILED",
                "分辨率不合法，可选值：640x360 / 854x480 / 1280x720",
            )
        params["width"], params["height"] = body.width, body.height
    if body.fps is not None:
        if body.fps not in live_session.FPS_PRESETS:
            raise AppError(422, "COMMON_VALIDATION_FAILED", "帧率不合法，可选值：5 / 8 / 15")
        params["fps"] = body.fps
    if body.quality is not None:
        if body.quality not in live_session.QUALITY_PRESETS:
            raise AppError(422, "COMMON_VALIDATION_FAILED", "画质不合法，可选值：50 / 70 / 88")
        params["quality"] = body.quality
    return params


def _load_session(db: Session, session_id: str, user: User) -> models.LiveSession:
    session = db.get(models.LiveSession, session_id)
    if session is None:
        raise AppError(404, "VIDEO_SESSION_NOT_FOUND", "视频会话不存在")
    scope = visible_organization(user)
    if scope is not None and session.organization_id != scope:
        raise AppError(404, "VIDEO_SESSION_NOT_FOUND", "视频会话不存在")
    # 会话由同一设备的所有观看者共享：申请者、管理员、任一观看者均可查询
    if (
        session.requester_user_id != user.user_id
        and user.role not in SESSION_ADMIN_ROLES
        and _viewer_row(db, session_id, user.user_id) is None
    ):
        raise AppError(404, "VIDEO_SESSION_NOT_FOUND", "视频会话不存在")
    return session


def _expire_if_needed(db: Session, session: models.LiveSession) -> None:
    """读取时懒超时：避免后台扫描间隔内仍显示可用。"""
    if session.status in live_session.ACTIVE_STATUSES and live_session.is_expired(session):
        session.status = "TIMEOUT"
        session.ended_at = _now()
        session.end_reason = "EXPIRED"
        db.commit()


@router.post("/devices/{device_id}/live-sessions")
def create_live_session(
    device_id: str,
    request: Request,
    body: CreateLiveSessionRequest | None = None,
    user: User = Depends(require_roles(*LIVE_ROLES)),
    db: Session = Depends(get_db),
):
    device = _load_visible_device(db, user, device_id)
    if device.device_status == "OFFLINE":
        raise AppError(409, "DEVICE_OFFLINE", "设备离线，无法预览实时画面")

    # 多摄像头通道：空串归一化为 None（单通道/未指定设备）；会话按 (设备, 通道) 隔离
    camera_id = (body.camera_id or None) if body else None

    # 同一设备同一通道共享一个会话：多人同时观看时复用同一路流，参数以首个申请者为准
    session = (
        db.query(models.LiveSession)
        .filter(
            models.LiveSession.device_id == device_id,
            models.LiveSession.camera_id == camera_id,
            models.LiveSession.status.in_(live_session.ACTIVE_STATUSES),
        )
        .order_by(models.LiveSession.created_at.desc())
        .first()
    )
    if session is not None and live_session.is_expired(session):
        session.status = "TIMEOUT"
        session.ended_at = _now()
        session.end_reason = "EXPIRED"
        session = None

    joined = False
    if session is None:
        quality = _resolve_quality(body)
        session = models.LiveSession(
            device_id=device_id,
            camera_id=camera_id,
            organization_id=device.organization_id,
            requester_user_id=user.user_id,
            status="REQUESTED",
            expires_at=_now() + timedelta(seconds=settings.live_session_ttl_seconds),
            **quality,
        )
        db.add(session)
        db.flush()
        _join_viewer(db, session, user.user_id)
        db.commit()
        db.refresh(session)
        record(
            action="video.live",
            actor_user_id=user.user_id,
            actor_role=user.role,
            organization_id=device.organization_id,
            resource_type="live_session",
            resource_id=session.session_id,
            detail={
                "device_id": device_id,
                "width": session.width,
                "height": session.height,
                "fps": session.fps,
                "jpeg_quality": session.quality,
            },
            request=request,
        )
        joined = True
    else:
        joined = _join_viewer(db, session, user.user_id)
        db.commit()
        db.refresh(session)

    viewers = _active_viewer_count(db, session.session_id)
    if joined:
        record(
            action="video.live.join",
            actor_user_id=user.user_id,
            actor_role=user.role,
            organization_id=device.organization_id,
            resource_type="live_session",
            resource_id=session.session_id,
            detail={"device_id": device_id, "viewers": viewers},
            request=request,
        )

    token, expires_at = live_session.issue_token(session)
    data = live_session_dict(session, viewers)
    data["token"] = token
    data["preview_url"] = live_session.build_preview_url(
        device_id, token, device.edge_base_url, session.camera_id
    )
    data["token_expires_at"] = expires_at
    return ok(data)


@router.get("/live-sessions/{session_id}")
def get_live_session(
    session_id: str,
    user: User = Depends(require_roles(*LIVE_ROLES)),
    db: Session = Depends(get_db),
):
    session = _load_session(db, session_id, user)
    _expire_if_needed(db, session)
    viewers = _active_viewer_count(db, session.session_id)
    recording_url = None
    if session.recording_status == "READY":
        token, _ = live_session.issue_token(session)
        recording_url = live_session.build_recording_url(
            session.device_id, session.session_id, token, session.camera_id
        )
    return ok(live_session_dict(session, viewers, recording_url))


@router.post("/live-sessions/{session_id}/leave")
def leave_live_session(
    session_id: str,
    request: Request,
    user: User = Depends(require_roles(*LIVE_ROLES)),
    db: Session = Depends(get_db),
):
    """观看者离开；最后一人离开时结束会话，其余观看者不受影响。"""
    session = _load_session(db, session_id, user)
    row = _viewer_row(db, session.session_id, user.user_id)
    if row is not None and row.left_at is None:
        row.left_at = _now()
        db.flush()
        record(
            action="video.live.leave",
            actor_user_id=user.user_id,
            actor_role=user.role,
            organization_id=session.organization_id,
            resource_type="live_session",
            resource_id=session.session_id,
            detail={"device_id": session.device_id},
            request=request,
        )

    viewers = _active_viewer_count(db, session.session_id)
    if viewers == 0 and session.status in live_session.ACTIVE_STATUSES:
        session.status = "ENDED"
        session.ended_at = _now()
        session.end_reason = "ALL_VIEWERS_LEFT"
        db.commit()
        record(
            action="video.live.end",
            actor_user_id=user.user_id,
            actor_role=user.role,
            organization_id=session.organization_id,
            resource_type="live_session",
            resource_id=session.session_id,
            detail={"device_id": session.device_id, "reason": "ALL_VIEWERS_LEFT"},
            request=request,
        )
    else:
        db.commit()

    recording_url = None
    if session.recording_status == "READY":
        token, _ = live_session.issue_token(session)
        recording_url = live_session.build_recording_url(
            session.device_id, session.session_id, token, session.camera_id
        )
    return ok(live_session_dict(session, viewers, recording_url))


@router.get("/devices/{device_id}/live-sessions")
def list_device_live_sessions(
    device_id: str,
    limit: int = Query(10, ge=1, le=50),
    user: User = Depends(require_roles(*LIVE_ROLES)),
    db: Session = Depends(get_db),
):
    """设备最近的实时预览记录，用于查看留存的录像。"""
    _load_visible_device(db, user, device_id)
    rows = (
        db.query(models.LiveSession)
        .filter(models.LiveSession.device_id == device_id)
        .order_by(models.LiveSession.created_at.desc())
        .limit(limit)
        .all()
    )
    items = []
    for row in rows:
        recording_url = None
        if row.recording_status == "READY":
            token, _ = live_session.issue_token(row)
            recording_url = live_session.build_recording_url(
                row.device_id, row.session_id, token, row.camera_id
            )
        items.append(
            live_session_dict(row, _active_viewer_count(db, row.session_id), recording_url)
        )
    return ok({"items": items, "total": len(items)})


@router.post("/live-sessions/{session_id}/recording")
def report_live_recording(
    session_id: str,
    body: RecordingReport,
    request: Request,
    db: Session = Depends(get_db),
):
    """设备侧通道：Edge 录制完成后回传状态、大小与时长。"""
    ensure_device_token(request)
    session = db.get(models.LiveSession, session_id)
    if session is None or session.device_id != body.device_id:
        raise AppError(404, "VIDEO_SESSION_NOT_FOUND", "视频会话不存在")
    if body.status not in {"READY", "FAILED"}:
        raise AppError(422, "COMMON_VALIDATION_FAILED", "录像状态取值不合法")
    session.recording_status = body.status
    session.recording_size_bytes = body.size_bytes
    session.recording_duration_ms = body.duration_ms
    db.commit()
    return ok(live_session_dict(session, _active_viewer_count(db, session_id)))


@router.post("/live-sessions/{session_id}/end")
def end_live_session(
    session_id: str,
    request: Request,
    user: User = Depends(require_roles(*LIVE_ROLES)),
    db: Session = Depends(get_db),
):
    session = _load_session(db, session_id, user)
    if session.status in {"ENDED", "TIMEOUT", "FAILED"}:
        return ok(live_session_dict(session, _active_viewer_count(db, session.session_id)))

    session.status = "ENDED"
    session.ended_at = _now()
    session.end_reason = "USER_ENDED"
    # 强制结束：所有观看者一并退出
    db.query(models.LiveSessionViewer).filter(
        models.LiveSessionViewer.session_id == session.session_id,
        models.LiveSessionViewer.left_at.is_(None),
    ).update({"left_at": _now()}, synchronize_session=False)
    db.commit()
    record(
        action="video.live.end",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=session.organization_id,
        resource_type="live_session",
        resource_id=session.session_id,
        detail={"device_id": session.device_id},
        request=request,
    )
    return ok(live_session_dict(session))


@router.get("/devices/{device_id}/live-sessions/pending")
def pending_live_sessions(device_id: str, request: Request, db: Session = Depends(get_db)):
    """设备侧通道：取出待接入的预览会话。走设备令牌，不使用用户 JWT。"""
    ensure_device_token(request)
    rows = (
        db.query(models.LiveSession)
        .filter(
            models.LiveSession.device_id == device_id,
            models.LiveSession.status == "REQUESTED",
        )
        .order_by(models.LiveSession.created_at.asc())
        .all()
    )
    now = _now()
    items = []
    changed = False
    for session in rows:
        if live_session.is_expired(session, now):
            session.status = "TIMEOUT"
            session.ended_at = now
            session.end_reason = "EXPIRED"
            changed = True
            continue
        items.append(live_session_dict(session))
    if changed:
        db.commit()
    return ok({"items": items, "total": len(items)})


@router.post("/live-sessions/{session_id}/ack")
def ack_live_session(
    session_id: str,
    body: AckRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """设备侧确认：置 ACTIVE，客户端随后可直连 Edge 拉流。"""
    ensure_device_token(request)
    session = db.get(models.LiveSession, session_id)
    if session is None:
        raise AppError(404, "VIDEO_SESSION_NOT_FOUND", "视频会话不存在")
    if session.device_id != body.device_id:
        raise AppError(403, "DEVICE_IDENTITY_MISMATCH", "消息来源与设备身份不匹配")
    if session.status == "ACTIVE":
        return ok(live_session_dict(session))
    if session.status in {"ENDED", "TIMEOUT", "FAILED"}:
        raise AppError(409, "VIDEO_UNAVAILABLE", "视频会话已结束或超时")
    if live_session.is_expired(session):
        session.status = "TIMEOUT"
        session.ended_at = _now()
        session.end_reason = "EXPIRED"
        db.commit()
        raise AppError(409, "VIDEO_UNAVAILABLE", "视频会话已结束或超时")

    session.status = "ACTIVE"
    session.activated_at = _now()
    db.commit()
    return ok(live_session_dict(session))
