"""实时视频会话签名与超时扫描。

与录像签名（app/storage.py）同构：Cloud 签发短期 HMAC token，Edge 校验后供流，
客户端直连 Edge。签名/过期错误沿用契约错误码 VIDEO_URL_INVALID / VIDEO_URL_EXPIRED。

token payload 含 session_id(sid)、device_id(did) 与过期时间(e)，Edge 必须校验
did 与请求参数一致，避免拿 A 设备的 token 看 B 设备画面。
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from urllib.parse import quote

from sqlalchemy.orm import Session

from . import models
from .config import settings
from .db import SessionLocal
from .errors import AppError

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("REQUESTED", "CONNECTING", "ACTIVE")

# 画质预设：控制台只能从这些组合中选择，服务端再校验一次，避免任意值打到 Edge
RESOLUTIONS = ((640, 360), (854, 480), (1280, 720))
FPS_PRESETS = (5, 8, 15)
QUALITY_PRESETS = (50, 70, 88)


def _sign(raw: bytes) -> str:
    return hmac.new(
        settings.live_secret.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()


def issue_token(session: models.LiveSession) -> tuple[str, int]:
    """签发预览 token，返回 (token, 过期时间 UTC 毫秒)。

    画质参数一并写入签名载荷，Edge 以 token 内数值为准出图，客户端无法自行改参数。
    """
    expires_at = int(time.time()) + settings.live_token_ttl_seconds
    payload = {
        "did": session.device_id,
        "cid": session.camera_id or "",
        "e": expires_at,
        "sid": session.session_id,
        "w": session.width,
        "h": session.height,
        "fps": session.fps,
        "q": session.quality,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") + "." + _sign(raw)
    return token, expires_at * 1000


def verify_token(token: str) -> dict:
    """校验签名与有效期，返回 payload（sid / did / e）。"""
    try:
        encoded, signature = token.split(".", 1)
        padded = encoded + "=" * (-len(encoded) % 4)
        raw = base64.urlsafe_b64decode(padded)
        payload = json.loads(raw)
    except Exception:
        raise AppError(403, "VIDEO_URL_INVALID", "预览地址无效")
    if not hmac.compare_digest(_sign(raw), signature):
        raise AppError(403, "VIDEO_URL_INVALID", "预览地址无效")
    if int(payload.get("e", 0)) < int(time.time()):
        raise AppError(410, "VIDEO_URL_EXPIRED", "预览地址已过期，请重新申请")
    return payload


def build_preview_url(device_id: str, token: str, edge_base_url: str | None = None, camera_id: str | None = None) -> str:
    base = (edge_base_url or settings.live_stream_base_url).rstrip("/")
    url = f"{base}/live.mjpg?device_id={quote(device_id)}&token={quote(token)}"
    if camera_id:
        url += f"&camera_id={quote(camera_id)}"
    return url


def build_recording_url(
    device_id: str, session_id: str, token: str, camera_id: str | None = None
) -> str:
    """Edge 本地录像的下载地址；token 与预览同源，短时有效。

    多摄像头设备的录像文件名带 `__{camera_id}` 后缀（与 Edge/模拟器落盘命名一致），
    同一设备不同通道因此各自对应独立录像文件。
    """
    base = settings.live_stream_base_url.rstrip("/")
    suffix = f"__{camera_id}" if camera_id else ""
    return (
        f"{base}/live-recordings/{quote(session_id)}{suffix}.mjpg"
        f"?device_id={quote(device_id)}&token={quote(token)}"
    )


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def is_expired(session: models.LiveSession, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return _as_utc(session.expires_at) < now


def sweep_expired(db: Session, now: datetime | None = None) -> int:
    """把超时未结束的会话置 TIMEOUT，返回本次变更条数。"""
    now = now or datetime.now(timezone.utc)
    rows = (
        db.query(models.LiveSession)
        .filter(models.LiveSession.status.in_(ACTIVE_STATUSES))
        .all()
    )
    changed = 0
    for session in rows:
        if is_expired(session, now):
            session.status = "TIMEOUT"
            session.ended_at = now
            session.end_reason = "EXPIRED"
            changed += 1
    if changed:
        db.commit()
    return changed


async def live_session_loop() -> None:
    """后台超时扫描。异常只记录，不终止循环，避免会话长期悬挂。"""
    interval = max(1, settings.live_session_sweep_seconds)
    while True:
        await asyncio.sleep(interval)
        try:
            with SessionLocal() as db:
                sweep_expired(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("实时视频会话超时扫描失败")
