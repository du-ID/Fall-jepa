"""事件录像：本地模拟 OBS 的最小闭环。

链路：Edge 申请上传授权 -> 凭短期签名 URL 直传 -> 完成回调 -> 用户申请播放地址。

与真实 OBS 的差异只在存储实现（本地目录），签名 URL、权限校验与状态流转
保持一致：录像是事件的下挂资源，可见范围继承事件的组织与照护关系约束。
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import models, storage
from ..audit import record
from ..config import settings
from ..db import get_db
from ..deps import (
    DATA_READ_ROLES,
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
from ..serializers import recording_dict

router = APIRouter(tags=["videos"])

RECORDING_ADMIN_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)


class UploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str
    content_type: str = "video/mp4"
    size_bytes: int | None = Field(None, ge=1)
    duration_ms: int | None = Field(None, ge=0)


class CompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str
    size_bytes: int | None = Field(None, ge=1)
    sha256: str | None = Field(None, min_length=64, max_length=64)
    duration_ms: int | None = Field(None, ge=0)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_event_for_user(db: Session, event_id: str, user: User) -> models.Event:
    """事件可见性：组织范围 + 家属照护关系，跨范围一律 404。"""
    scope = visible_organization(user)
    event = db.query(models.Event).filter(models.Event.event_id == event_id).first()
    if event is None or (scope is not None and event.organization_id != scope):
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    if user.role == FAMILY and event.resident_id not in bound_resident_ids(db, user):
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    return event


def _load_event_for_device(db: Session, event_id: str, device_id: str) -> models.Event:
    """设备侧：事件必须存在且属于上报设备，防止设备替他人申请上传授权。"""
    event = db.query(models.Event).filter(models.Event.event_id == event_id).first()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "事件不存在")
    if event.device_id != device_id:
        raise AppError(403, "DEVICE_IDENTITY_MISMATCH", "消息来源与设备身份不匹配")
    return event


def _recording_of(db: Session, event_id: str) -> models.Recording | None:
    return db.query(models.Recording).filter(models.Recording.event_id == event_id).first()


@router.post("/events/{event_id}/recordings/upload-url")
def create_upload_url(
    event_id: str,
    body: UploadUrlRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """设备侧：为事件申请录像上传授权，返回短期可用的直传地址。"""
    ensure_device_token(request)
    event = _load_event_for_device(db, event_id, body.device_id)

    if body.content_type not in storage.SUPPORTED_CONTENT_TYPES:
        raise AppError(
            422,
            "COMMON_VALIDATION_FAILED",
            "「内容类型」取值不合法，可选值：video/mp4, video/quicktime, video/webm",
        )
    if body.size_bytes is not None and body.size_bytes > settings.recording_max_bytes:
        raise AppError(413, "RECORDING_TOO_LARGE", "录像文件超过大小上限")

    recording = _recording_of(db, event_id)
    if recording is not None:
        if recording.status == "UPLOADED":
            raise AppError(409, "RECORDING_ALREADY_UPLOADED", "录像已上传完成，如需重新上传请先删除")
        if recording.status == "DELETED":
            raise AppError(409, "RECORDING_DELETED", "录像已删除，不能重新上传")
    else:
        recording = models.Recording(
            event_id=event_id,
            device_id=event.device_id,
            organization_id=event.organization_id,
            object_key="",
            content_type=body.content_type,
        )
        db.add(recording)
        # 需要 recording_id 拼对象 key，default 在 flush 时才生成
        db.flush()

    recording.object_key = storage.build_object_key(
        recording.recording_id, event_id, body.content_type
    )
    recording.content_type = body.content_type
    recording.size_bytes = body.size_bytes
    recording.duration_ms = body.duration_ms
    recording.status = "PENDING_UPLOAD"
    recording.sha256 = None
    recording.uploaded_at = None
    db.commit()

    target = storage.issue_upload_target(
        recording.recording_id,
        recording.object_key,
        body.content_type,
        settings.upload_url_ttl_seconds,
    )
    base = str(request.base_url).rstrip("/")
    upload_url = target["url"] or (
        f"{base}/api/v1/storage/recordings/{recording.recording_id}?token={target['token']}"
    )
    return ok(
        {
            "recording_id": recording.recording_id,
            "event_id": event_id,
            "object_key": recording.object_key,
            "method": target["method"],
            "upload_url": upload_url,
            "headers": target["headers"],
            "expires_at": target["expires_at"],
        }
    )


@router.put("/storage/recordings/{recording_id}")
async def upload_recording(
    recording_id: str,
    request: Request,
    token: str = Query(...),
    db: Session = Depends(get_db),
):
    """对象存储直传端点：只校验签名 URL 与状态，不改变业务状态。"""
    if storage.verify_token(token, "upload") != recording_id:
        raise AppError(403, "VIDEO_URL_INVALID", "播放或上传地址无效")
    if storage.backend() == "s3":
        # S3 模式由预签名 URL 直传对象存储，不经过本服务
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")

    recording = db.get(models.Recording, recording_id)
    if recording is None:
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    if recording.status not in {"PENDING_UPLOAD", "FAILED"}:
        raise AppError(409, "RECORDING_ALREADY_UPLOADED", "录像已上传完成，如需重新上传请先删除")

    path = storage.object_path(recording.object_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    too_large = False
    with path.open("wb") as fp:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.recording_max_bytes:
                too_large = True
                break
            fp.write(chunk)
    if too_large:
        path.unlink(missing_ok=True)
        raise AppError(413, "RECORDING_TOO_LARGE", "录像文件超过大小上限")
    if size == 0:
        path.unlink(missing_ok=True)
        raise AppError(422, "COMMON_VALIDATION_FAILED", "录像文件不能为空")

    # 完成回调时再统一计算摘要与落库，直传端点保持「对象存储」语义
    return ok({"recording_id": recording_id, "size_bytes": size})


@router.post("/recordings/{recording_id}/complete")
def complete_recording(
    recording_id: str,
    body: CompleteRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """设备侧：上传完成后回调，校验文件已落盘并推进为 UPLOADED。"""
    ensure_device_token(request)
    recording = db.get(models.Recording, recording_id)
    if recording is None:
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    if recording.device_id != body.device_id:
        raise AppError(403, "DEVICE_IDENTITY_MISMATCH", "消息来源与设备身份不匹配")
    if recording.status == "UPLOADED":
        return ok(recording_dict(recording))
    if recording.status == "DELETED":
        raise AppError(409, "RECORDING_DELETED", "录像已删除，不能重新上传")

    if not storage.object_exists(recording.object_key):
        raise AppError(409, "RECORDING_UPLOAD_MISSING", "录像文件尚未上传")
    size, digest = storage.file_meta(recording.object_key)
    if size == 0:
        raise AppError(409, "RECORDING_UPLOAD_MISSING", "录像文件尚未上传")
    if size > settings.recording_max_bytes:
        raise AppError(413, "RECORDING_TOO_LARGE", "录像文件超过大小上限")
    if body.size_bytes is not None and body.size_bytes != size:
        raise AppError(422, "RECORDING_SIZE_MISMATCH", "录像文件大小与登记不一致")
    if body.sha256 and body.sha256.lower() != digest:
        raise AppError(422, "RECORDING_HASH_MISMATCH", "录像文件摘要校验失败")

    recording.size_bytes = size
    recording.sha256 = digest
    if body.duration_ms is not None:
        recording.duration_ms = body.duration_ms
    recording.status = "UPLOADED"
    recording.uploaded_at = _now()
    db.commit()

    record(
        action="recording.complete",
        organization_id=recording.organization_id,
        resource_type="recording",
        resource_id=recording.recording_id,
        detail={"event_id": recording.event_id, "size_bytes": size},
        request=request,
    )
    return ok(recording_dict(recording))


@router.get("/events/{event_id}/video")
def get_event_video(
    event_id: str,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    _load_event_for_user(db, event_id, user)
    recording = _recording_of(db, event_id)
    if recording is None:
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    return ok(recording_dict(recording))


@router.post("/events/{event_id}/playback-url")
def create_playback_url(
    event_id: str,
    request: Request,
    user: User = Depends(require_roles(*DATA_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """申请短期播放地址。签发前完成组织与照护范围校验，并写审计。"""
    event = _load_event_for_user(db, event_id, user)
    recording = _recording_of(db, event_id)
    if recording is None:
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    if recording.status == "DELETED":
        raise AppError(409, "RECORDING_DELETED", "录像已删除")
    if recording.status != "UPLOADED":
        raise AppError(409, "VIDEO_NOT_READY", "录像尚未上传完成")

    target = storage.issue_playback_target(
        recording.recording_id,
        recording.object_key,
        settings.playback_url_ttl_seconds,
    )
    base = str(request.base_url).rstrip("/")
    record(
        action="video.playback",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=event.organization_id,
        resource_type="recording",
        resource_id=recording.recording_id,
        detail={"event_id": event_id},
        request=request,
    )
    url = target["url"] or (
        f"{base}/api/v1/storage/recordings/{recording.recording_id}?token={target['token']}"
    )
    return ok({"url": url, "expires_at": target["expires_at"]})


@router.get("/storage/recordings/{recording_id}")
def download_recording(
    recording_id: str,
    token: str = Query(...),
    db: Session = Depends(get_db),
):
    """播放端点：只认短期签名 URL（与真实 OBS 预签名地址一致），不再要求 JWT。"""
    if storage.verify_token(token, "playback") != recording_id:
        raise AppError(403, "VIDEO_URL_INVALID", "播放或上传地址无效")
    if storage.backend() == "s3":
        # S3 模式播放走预签名 GET，不经过本服务
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")

    recording = db.get(models.Recording, recording_id)
    if recording is None:
        raise AppError(409, "VIDEO_NOT_READY", "录像尚未上传完成")
    if recording.status == "DELETED":
        raise AppError(409, "RECORDING_DELETED", "录像已删除")
    if recording.status != "UPLOADED":
        raise AppError(409, "VIDEO_NOT_READY", "录像尚未上传完成")
    path = storage.object_path(recording.object_key)
    if not path.is_file():
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    # 不带 filename，避免浏览器按附件下载；播放器可直接内联播放
    return FileResponse(path, media_type=recording.content_type)


@router.delete("/recordings/{recording_id}")
def delete_recording(
    recording_id: str,
    request: Request,
    user: User = Depends(require_roles(*RECORDING_ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    """软删除：保留元数据用于追溯，同时删除对象文件。"""
    recording = db.get(models.Recording, recording_id)
    scope = visible_organization(user)
    if recording is None or (scope is not None and recording.organization_id != scope):
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    if recording.status == "DELETED":
        return ok({"recording_id": recording_id, "status": "DELETED"})

    storage.remove_object(recording.object_key)
    recording.status = "DELETED"
    db.commit()
    record(
        action="recording.delete",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=recording.organization_id,
        resource_type="recording",
        resource_id=recording.recording_id,
        detail={"event_id": recording.event_id},
        request=request,
    )
    return ok({"recording_id": recording_id, "status": "DELETED"})
