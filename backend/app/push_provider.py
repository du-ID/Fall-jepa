"""推送服务商适配层。

对外只暴露 send_push()：云端不关心是 Mock、华为 Push Kit、FCM 还是 APNs。
各服务商差异封装在内部；上层 Outbox / 重试 / 回执逻辑无需改动。
"""
import json
import time
import uuid

import httpx
import jwt

from .config import settings


class PushTokenInvalid(Exception):
    """服务商判定 Token 失效（卸载、清数据、注销），需要标记 Token 并停止重试。"""


# 各服务商对失效 Token 的返回码约定不同，这里统一收敛
_INVALID_STATUS = {400, 404, 410}
_HUAWEI_SUCCESS = "80000000"
_HUAWEI_DEFAULT_INVALID = {"80300001", "80300007", "80300008"}

# 华为 OAuth token 带过期时间，缓存后避免每条推送都换一次 token
_huawei_token_cache: dict[str, object] = {"value": None, "expires_at": 0.0}
# FCM / APNs 的凭证同理：有效期 1 小时，提前刷新
_fcm_token_cache: dict[str, object] = {"value": None, "expires_at": 0.0}
_apns_token_cache: dict[str, object] = {"value": None, "expires_at": 0.0}


def reset_huawei_token_cache() -> None:
    _huawei_token_cache["value"] = None
    _huawei_token_cache["expires_at"] = 0.0


def reset_fcm_token_cache() -> None:
    _fcm_token_cache["value"] = None
    _fcm_token_cache["expires_at"] = 0.0


def reset_apns_token_cache() -> None:
    _apns_token_cache["value"] = None
    _apns_token_cache["expires_at"] = 0.0


def send_push(*, token: str, title: str, body: str, data: dict) -> str:
    """投递一条推送，返回服务商消息 ID；失败抛异常由上层重试。"""
    provider = settings.push_provider.lower()
    if provider == "mock":
        return _send_mock(token=token, title=title, body=body, data=data)
    if provider == "huawei":
        return _send_huawei(token=token, title=title, body=body, data=data)
    if provider == "fcm":
        return _send_fcm(token=token, title=title, body=body, data=data)
    if provider == "apns":
        return _send_apns(token=token, title=title, body=body, data=data)
    raise RuntimeError(f"未接入的推送服务商: {settings.push_provider}")


def _pem(value: str) -> str:
    """环境变量里的 PEM 常用 \\n 表示换行，加载前还原。"""
    return value.replace("\\n", "\n").strip()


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


def _fcm_access_token() -> str:
    """用服务账号私钥签 RS256 JWT，换 Google OAuth access_token。"""
    now = time.time()
    cached = _fcm_token_cache.get("value")
    expires_at = float(_fcm_token_cache.get("expires_at") or 0)
    if cached and expires_at > now + 60:
        return str(cached)

    project_id = settings.fcm_project_id
    client_email = settings.fcm_client_email
    private_key = settings.fcm_private_key
    if not project_id or not client_email or not private_key:
        raise RuntimeError(
            "未配置 FCM_PROJECT_ID / FCM_CLIENT_EMAIL / FCM_PRIVATE_KEY"
        )

    assertion = jwt.encode(
        {
            "iss": client_email,
            "scope": "https://www.googleapis.com/auth/firebase.messaging",
            "aud": settings.fcm_auth_url,
            "iat": int(now),
            "exp": int(now) + 3600,
        },
        _pem(private_key),
        algorithm="RS256",
    )
    response = httpx.post(
        settings.fcm_auth_url,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        },
        timeout=settings.fcm_timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError("FCM 未返回 access_token")

    expires_in = int(payload.get("expires_in") or 3600)
    _fcm_token_cache["value"] = access_token
    _fcm_token_cache["expires_at"] = now + max(60, expires_in)
    return str(access_token)


def _send_fcm(*, token: str, title: str, body: str, data: dict) -> str:
    access_token = _fcm_access_token()
    message = {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body},
            # FCM data 只接受字符串值
            "data": {key: str(value) for key, value in data.items()},
        }
    }
    response = httpx.post(
        f"{settings.fcm_api_base.rstrip('/')}/v1/projects/{settings.fcm_project_id}/messages:send",
        json=message,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=settings.fcm_timeout_seconds,
    )
    if response.status_code == 404:
        raise PushTokenInvalid(response.text[:200])
    if response.status_code == 400 and (
        "UNREGISTERED" in response.text or "INVALID_ARGUMENT" in response.text
    ):
        raise PushTokenInvalid(response.text[:200])
    response.raise_for_status()

    name = response.json().get("name")
    if not name:
        raise RuntimeError("FCM 返回缺少 message name")
    return str(name)


def _apns_provider_token() -> str:
    """APNs provider token：ES256，有效期最长 1 小时，缓存 50 分钟。"""
    now = time.time()
    cached = _apns_token_cache.get("value")
    expires_at = float(_apns_token_cache.get("expires_at") or 0)
    if cached and expires_at > now:
        return str(cached)

    team_id = settings.apns_team_id
    key_id = settings.apns_key_id
    private_key = settings.apns_private_key
    if not team_id or not key_id or not private_key:
        raise RuntimeError("未配置 APNS_TEAM_ID / APNS_KEY_ID / APNS_PRIVATE_KEY")

    token = jwt.encode(
        {"iss": team_id, "iat": int(now)},
        _pem(private_key),
        algorithm="ES256",
        headers={"kid": key_id},
    )
    _apns_token_cache["value"] = token
    _apns_token_cache["expires_at"] = now + 50 * 60
    return token


def _apns_post(url: str, payload: dict, headers: dict, timeout: float):
    """独立封装便于测试替换；APNs 必须走 HTTP/2。"""
    with httpx.Client(http2=True, timeout=timeout) as client:
        return client.post(url, json=payload, headers=headers)


def _send_apns(*, token: str, title: str, body: str, data: dict) -> str:
    provider_token = _apns_provider_token()
    topic = settings.apns_topic
    if not topic:
        raise RuntimeError("未配置 APNS_TOPIC")

    payload = {
        "aps": {"alert": {"title": title, "body": body}},
        "data": data,
    }
    response = _apns_post(
        f"{settings.apns_base_url.rstrip('/')}/3/device/{token}",
        payload,
        {
            "authorization": f"bearer {provider_token}",
            "apns-topic": topic,
            "apns-push-type": "alert",
        },
        settings.apns_timeout_seconds,
    )
    if response.status_code in (400, 410):
        raise PushTokenInvalid(response.text[:200])
    response.raise_for_status()

    message_id = response.headers.get("apns-id") or response.headers.get("x-apns-id")
    return str(message_id or uuid.uuid4())