"""推送服务商适配层。

对外只暴露 send_push()：云端不关心是 Mock、华为 Push Kit 还是 FCM。
当前实现 mock（本地回环 HTTP 服务），接入真实服务商时在此新增分支即可，
上层 Outbox / 重试 / 回执逻辑无需改动。
"""
import httpx

from .config import settings


class PushTokenInvalid(Exception):
    """服务商判定 Token 失效（卸载、清数据、注销），需要标记 Token 并停止重试。"""


# 各服务商对失效 Token 的返回码约定不同，这里统一收敛
_INVALID_STATUS = {400, 404, 410}


def send_push(*, token: str, title: str, body: str, data: dict) -> str:
    """投递一条推送，返回服务商消息 ID；失败抛异常由上层重试。"""
    provider = settings.push_provider.lower()
    if provider != "mock":
        raise RuntimeError(f"未接入的推送服务商: {settings.push_provider}")

    url = f"{settings.push_mock_url.rstrip('/')}/send"
    resp = httpx.post(
        url,
        json={"token": token, "title": title, "body": body, "data": data},
        headers={"X-Push-Secret": settings.push_secret},
        timeout=5.0,
    )
    if resp.status_code in _INVALID_STATUS:
        raise PushTokenInvalid(resp.text[:200])
    resp.raise_for_status()
    payload = resp.json()
    message_id = payload.get("message_id") or (payload.get("data") or {}).get("message_id")
    if not message_id:
        raise RuntimeError("推送服务返回缺少 message_id")
    return str(message_id)
