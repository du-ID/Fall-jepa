"""推送服务商适配层。

对外只暴露 send_push()：云端不关心是 Mock、华为 Push Kit 还是 FCM。
当前支持 mock（本地回环）与 huawei（Push Kit HTTP API）；
接入其他服务商时在此新增分支即可，上层 Outbox / 重试 / 回执逻辑无需改动。
"""
import json
import time

import httpx

from .config import settings


class PushTokenInvalid(Exception):
    """服务商判定 Token 失效（卸载、清数据、注销），需要标记 Token 并停止重试。"""


# 各服务商对失效 Token 的返回码约定不同，这里统一收敛
_INVALID_STATUS = {400, 404, 410}
_HUAWEI_SUCCESS = "80000000"
_HUAWEI_DEFAULT_INVALID = {"80300001", "80300007", "80300008"}

# 华为 OAuth token 带过期时间，缓存后避免每条推送都换一次 token
_huawei_token_cache: dict[str, object] = {"value": None, "expires_at": 0.0}


def reset_huawei_token_cache() -> None:
    """清空 OAuth token 缓存，供测试与故障恢复使用。"""
    _huawei_token_cache["value"] = None
    _huawei_token_cache["expires_at"] = 0.0


def send_push(*, token: str, title: str, body: str, data: dict) -> str:
    """投递一条推送，返回服务商消息 ID；失败抛异常由上层重试。"""
    provider = settings.push_provider.lower()
    if provider == "mock":
        return _send_mock(token=token, title=title, body=body, data=data)
    if provider == "huawei":
        return _send_huawei(token=token, title=title, body=body, data=data)
    raise RuntimeError(f"未接入的推送服务商: {settings.push_provider}")


def _send_mock(*, token: str, title: str, body: str, data: dict) -> str:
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


def _huawei_access_token() -> str:
    """client_credentials 换 OAuth token；凭据错误属于配置问题，不标记设备 Token。"""
    now = time.time()
    cached = _huawei_token_cache.get("value")
    expires_at = float(_huawei_token_cache.get("expires_at") or 0)
    if cached and expires_at > now + 30:
        return str(cached)

    app_id = settings.huawei_push_app_id
    app_secret = settings.huawei_push_app_secret
    if not app_id or not app_secret:
        raise RuntimeError("未配置 HUAWEI_PUSH_APP_ID / HUAWEI_PUSH_APP_SECRET")

    response = httpx.post(
        settings.huawei_push_auth_url,
        data={
            "grant_type": "client_credentials",
            "client_id": app_id,
            "client_secret": app_secret,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=settings.huawei_push_timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError("华为 Push 未返回 access_token")

    expires_in = int(payload.get("expires_in") or 3600)
    _huawei_token_cache["value"] = access_token
    _huawei_token_cache["expires_at"] = now + max(60, expires_in)
    return str(access_token)


def _huawei_invalid_codes() -> set[str]:
    raw = settings.huawei_push_invalid_codes or ""
    codes = {code.strip() for code in raw.split(",") if code.strip()}
    return codes or _HUAWEI_DEFAULT_INVALID


def _send_huawei(*, token: str, title: str, body: str, data: dict) -> str:
    access_token = _huawei_access_token()
    message = {
        "message": {
            "token": [token],
            "notification": {"title": title, "body": body},
            "data": json.dumps(data, ensure_ascii=False),
        }
    }
    response = httpx.post(
        f"{settings.huawei_push_api_base.rstrip('/')}/v1/{settings.huawei_push_app_id}/messages:send",
        json=message,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=settings.huawei_push_timeout_seconds,
    )
    if response.status_code in _INVALID_STATUS:
        raise PushTokenInvalid(response.text[:200])
    response.raise_for_status()

    payload = response.json()
    code = str(payload.get("code") or "")
    if code in _huawei_invalid_codes():
        raise PushTokenInvalid(f"{code} {payload.get('msg') or ''}".strip())
    if code != _HUAWEI_SUCCESS:
        raise RuntimeError(
            f"华为 Push 返回错误: {code} {payload.get('msg') or ''}".strip()
        )

    request_id = payload.get("requestId") or payload.get("msgid")
    if not request_id:
        raise RuntimeError("华为 Push 返回缺少 requestId")
    return str(request_id)