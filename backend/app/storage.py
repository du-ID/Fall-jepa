"""本地对象存储适配器（模拟 OBS）。

真实部署时由 OBS/S3 提供对象存储与预签名 URL；本地没有云凭据，
用「本地目录 + HMAC 短期签名 URL」复刻同一套语义：
申请上传授权 -> 凭签名 URL 直传 -> 完成回调 -> 签发短期播放地址。

签名 token 为 base64url(payload).hex_hmac，payload 含 recording_id、
用途（upload / playback）与过期时间；签名或用途不匹配按 VIDEO_URL_INVALID、
过期按 VIDEO_URL_EXPIRED 返回，与契约错误码一致。
"""
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

from .config import settings
from .errors import AppError

STORAGE_ROOT = Path(settings.storage_dir).resolve()

# 允许上传的录像类型 -> 对象文件后缀
SUPPORTED_CONTENT_TYPES = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}


def storage_root() -> Path:
    STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    return STORAGE_ROOT


def build_object_key(recording_id: str, event_id: str, content_type: str) -> str:
    extension = SUPPORTED_CONTENT_TYPES.get(content_type, ".bin")
    return f"recordings/{event_id}/{recording_id}{extension}"


def object_path(object_key: str) -> Path:
    """把对象 key 解析为绝对路径，并确保不会逃逸出存储根目录。"""
    root = storage_root()
    path = (root / object_key).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise AppError(400, "COMMON_VALIDATION_FAILED", "对象路径不合法")
    return path


def _sign(raw: bytes) -> str:
    return hmac.new(
        settings.storage_secret.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()


def issue_token(recording_id: str, purpose: str, ttl_seconds: int) -> tuple[str, int]:
    """签发短期 token，返回 (token, 过期时间 UTC 毫秒)。"""
    expires_at = int(time.time()) + ttl_seconds
    payload = {"e": expires_at, "p": purpose, "r": recording_id}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") + "." + _sign(raw)
    return token, expires_at * 1000


def verify_token(token: str, purpose: str) -> str:
    """校验签名、用途与有效期，返回 recording_id。"""
    try:
        encoded, signature = token.split(".", 1)
        padded = encoded + "=" * (-len(encoded) % 4)
        raw = base64.urlsafe_b64decode(padded)
        payload = json.loads(raw)
    except Exception:
        raise AppError(403, "VIDEO_URL_INVALID", "播放或上传地址无效")

    if not hmac.compare_digest(_sign(raw), signature):
        raise AppError(403, "VIDEO_URL_INVALID", "播放或上传地址无效")
    if payload.get("p") != purpose:
        raise AppError(403, "VIDEO_URL_INVALID", "播放或上传地址无效")
    if int(payload.get("e", 0)) < int(time.time()):
        raise AppError(410, "VIDEO_URL_EXPIRED", "播放地址已过期，请重新申请")
    return str(payload.get("r"))


def object_exists(object_key: str) -> bool:
    return object_path(object_key).is_file()


def file_meta(object_key: str) -> tuple[int, str]:
    """返回 (文件大小, sha256)。文件不存在按 RECORDING_NOT_FOUND 处理。"""
    path = object_path(object_key)
    if not path.is_file():
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return path.stat().st_size, digest.hexdigest()


def remove_object(object_key: str) -> None:
    path = object_path(object_key)
    path.unlink(missing_ok=True)
    # 目录已空则顺手删除，避免删除录像后留下空目录
    try:
        path.parent.rmdir()
    except OSError:
        pass
