"""对象存储适配：本地目录（开发）与 S3 兼容（OBS / MinIO，生产）。

本地用「目录 + HMAC 短期签名 URL」复刻直传语义；S3 模式直接返回预签名 URL。
业务层只依赖 issue_upload_target / issue_playback_target / object_exists /
file_meta / remove_object，切换后端不改路由逻辑。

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


def backend() -> str:
    return (settings.storage_backend or "local").lower()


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


_s3_client = None


def _client():
    """惰性创建 S3 客户端；OBS 使用 S3 兼容 endpoint。"""
    global _s3_client
    if _s3_client is None:
        import boto3
        from botocore.config import Config

        if not settings.s3_bucket:
            raise RuntimeError("未配置 S3_BUCKET")
        _s3_client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            # 华为 OBS 要求 virtual-hosted 风格（bucket.endpoint），否则报 VirtualHostDomainRequired；
            # boto3 1.36+ 默认对上传做 CRC32/aws-chunked 校验，OBS 不兼容会报 XAmzContentSHA256Mismatch
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "virtual"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
    return _s3_client


def reset_s3_client() -> None:
    """清空客户端缓存，供测试与凭据轮换使用。"""
    global _s3_client
    _s3_client = None


def _expires_at(ttl_seconds: int) -> int:
    return (int(time.time()) + ttl_seconds) * 1000


def issue_upload_target(
    recording_id: str, object_key: str, content_type: str, ttl_seconds: int
) -> dict:
    """返回上传目标：S3 为预签名 PUT；本地为带 token 的本服务端点。"""
    if backend() == "s3":
        url = _client().generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.s3_bucket,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=ttl_seconds,
        )
        return {
            "kind": "s3",
            "url": url,
            "method": "PUT",
            "headers": {"Content-Type": content_type},
            "expires_at": _expires_at(ttl_seconds),
            "token": None,
        }

    token, expires_at = issue_token(recording_id, "upload", ttl_seconds)
    return {
        "kind": "local",
        "url": None,
        "method": "PUT",
        "headers": {"Content-Type": content_type},
        "expires_at": expires_at,
        "token": token,
    }


def issue_playback_target(
    recording_id: str, object_key: str, ttl_seconds: int
) -> dict:
    """返回播放目标：S3 为预签名 GET；本地为带 token 的本服务端点。"""
    if backend() == "s3":
        url = _client().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket, "Key": object_key},
            ExpiresIn=ttl_seconds,
        )
        return {
            "kind": "s3",
            "url": url,
            "expires_at": _expires_at(ttl_seconds),
            "token": None,
        }

    token, expires_at = issue_token(recording_id, "playback", ttl_seconds)
    return {"kind": "local", "url": None, "expires_at": expires_at, "token": token}


def object_exists(object_key: str) -> bool:
    if backend() == "s3":
        try:
            _client().head_object(Bucket=settings.s3_bucket, Key=object_key)
            return True
        except Exception:
            return False
    return object_path(object_key).is_file()


def file_meta(object_key: str) -> tuple[int, str]:
    """返回 (对象大小, sha256)。S3 对象没有现成摘要，流式下载计算。"""
    if backend() == "s3":
        client = _client()
        try:
            head = client.head_object(Bucket=settings.s3_bucket, Key=object_key)
        except Exception:
            raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")

        size = int(head.get("ContentLength") or 0)
        digest = hashlib.sha256()
        body = client.get_object(Bucket=settings.s3_bucket, Key=object_key)["Body"]
        if hasattr(body, "iter_chunks"):
            for chunk in body.iter_chunks(chunk_size=1024 * 1024):
                digest.update(chunk)
        else:  # pragma: no cover - 兼容简化客户端
            digest.update(body.read())
        return size, digest.hexdigest()

    path = object_path(object_key)
    if not path.is_file():
        raise AppError(404, "RECORDING_NOT_FOUND", "录像不存在")
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return path.stat().st_size, digest.hexdigest()


def remove_object(object_key: str) -> None:
    if backend() == "s3":
        _client().delete_object(Bucket=settings.s3_bucket, Key=object_key)
        return

    path = object_path(object_key)
    path.unlink(missing_ok=True)
    # 目录已空则顺手删除，避免删除录像后留下空目录
    try:
        path.parent.rmdir()
    except OSError:
        pass