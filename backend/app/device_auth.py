"""设备侧身份校验（与用户侧 JWT 完全分离）。

本地未接 IoTDA 时，摄入端点与命令轮询端点用共享设备令牌做最低限度保护；
未配置 `INGEST_AUTH_TOKEN` 时不校验，仅用于开发环境。
"""
from fastapi import Request

from .config import settings
from .errors import AppError

DEVICE_TOKEN_HEADER = "X-Device-Token"


def ensure_device_token(request: Request) -> None:
    if not settings.ingest_auth_token:
        return
    if request.headers.get(DEVICE_TOKEN_HEADER) != settings.ingest_auth_token:
        raise AppError(401, "AUTH_UNAUTHORIZED", "设备凭证无效")
