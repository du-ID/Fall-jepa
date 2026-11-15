"""Mock 推送服务：本地回环模拟「推送服务商」，零外部依赖。

云端 Outbox 把通知 POST 到 /api/v1/mock-push/send，本服务：
1. 返回 message_id 表示服务商已接受（对应 ACCEPTED）；
2. 延迟若干秒回调云端 /api/v1/push/receipts 上报 DELIVERED，用来说明「接受 ≠ 送达」；
3. 点击（CLICKED）由用户操作触发，不在此模拟。

真实接入时把 push_provider 换成华为 Push Kit / FCM 适配层，本模块不再参与。
"""
import asyncio
import uuid
from collections import deque

import httpx
from fastapi import APIRouter, BackgroundTasks, Header
from pydantic import BaseModel, ConfigDict

from ..config import settings
from ..errors import AppError

router = APIRouter(tags=["mock-push"], prefix="/mock-push")

# 最近收到的推送，供本地排查用（仅内存，不落库）
_MESSAGES: deque[dict] = deque(maxlen=50)


class MockSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str
    title: str
    body: str = ""
    data: dict | None = None


def _cloud_base() -> str:
    return settings.push_mock_url.rsplit("/api/v1/", 1)[0].rstrip("/")


async def _deliver_later(message_id: str) -> None:
    """模拟设备送达：延迟后回调云端回执接口。"""
    await asyncio.sleep(max(0, settings.push_mock_delivery_delay_seconds))
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{_cloud_base()}/api/v1/push/receipts",
                json={"provider_message_id": message_id, "status": "DELIVERED"},
                headers={"X-Push-Secret": settings.push_secret},
            )
    except Exception:  # 回调失败不影响 Mock 服务本身，云端会保留 ACCEPTED 状态
        pass


@router.post("/send")
async def send(
    payload: MockSendRequest,
    background: BackgroundTasks,
    x_push_secret: str | None = Header(default=None, alias="X-Push-Secret"),
):
    if x_push_secret != settings.push_secret:
        raise AppError(403, "PUSH_SECRET_INVALID", "推送服务密钥不匹配")

    message_id = f"mock-{uuid.uuid4().hex[:16]}"
    _MESSAGES.appendleft(
        {
            "message_id": message_id,
            "token": payload.token[:6] + "****" + payload.token[-4:] if len(payload.token) > 10 else "****",
            "title": payload.title,
            "body": payload.body,
            "data": payload.data or {},
        }
    )
    background.add_task(_deliver_later, message_id)
    return {"message_id": message_id, "accepted": True}


@router.get("/messages")
def messages(x_push_secret: str | None = Header(default=None, alias="X-Push-Secret")):
    if x_push_secret != settings.push_secret:
        raise AppError(403, "PUSH_SECRET_INVALID", "推送服务密钥不匹配")
    return {"items": list(_MESSAGES)[:20], "total": len(_MESSAGES)}
