"""华为 Push Kit 适配层：OAuth token 缓存、消息体与失效码映射。"""
import json

import httpx
import pytest

from app import push_provider
from app.config import settings


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None, response=self)


@pytest.fixture(autouse=True)
def huawei_settings(monkeypatch):
    monkeypatch.setattr(settings, "push_provider", "huawei")
    monkeypatch.setattr(settings, "huawei_push_app_id", "app-123")
    monkeypatch.setattr(settings, "huawei_push_app_secret", "secret-123")
    monkeypatch.setattr(
        settings, "huawei_push_auth_url", "https://auth.example/token"
    )
    monkeypatch.setattr(settings, "huawei_push_api_base", "https://push.example")
    monkeypatch.setattr(
        settings, "huawei_push_invalid_codes", "80300001,80300007,80300008"
    )
    push_provider.reset_huawei_token_cache()
    yield
    push_provider.reset_huawei_token_cache()


def test_send_success_and_token_cache(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if url == "https://auth.example/token":
            return FakeResponse(payload={"access_token": "at-1", "expires_in": 3600})
        return FakeResponse(payload={"code": "80000000", "requestId": "req-1"})

    monkeypatch.setattr(push_provider.httpx, "post", fake_post)

    first = push_provider.send_push(
        token="device-token", title="告警", body="房间 301 跌倒", data={"alarm_id": "a1"}
    )
    second = push_provider.send_push(
        token="device-token", title="告警", body="房间 301 跌倒", data={"alarm_id": "a2"}
    )

    assert first == "req-1"
    assert second == "req-1"
    # OAuth token 只取一次，第二次命中缓存
    assert sum(1 for url, _ in calls if url == "https://auth.example/token") == 1

    send_call = [call for call in calls if "messages:send" in call[0]][0]
    _, kwargs = send_call
    assert kwargs["headers"]["Authorization"] == "Bearer at-1"
    message = kwargs["json"]["message"]
    assert message["token"] == ["device-token"]
    assert message["notification"] == {"title": "告警", "body": "房间 301 跌倒"}
    assert json.loads(message["data"]) == {"alarm_id": "a1"}


def test_invalid_token_code_raises(monkeypatch):
    def fake_post(url, **kwargs):
        if url == "https://auth.example/token":
            return FakeResponse(payload={"access_token": "at-1", "expires_in": 3600})
        return FakeResponse(payload={"code": "80300007", "msg": "token invalid"})

    monkeypatch.setattr(push_provider.httpx, "post", fake_post)

    with pytest.raises(push_provider.PushTokenInvalid):
        push_provider.send_push(token="bad", title="t", body="b", data={})


def test_missing_credentials_raises():
    settings.huawei_push_app_id = None
    try:
        with pytest.raises(RuntimeError):
            push_provider.send_push(token="t", title="t", body="b", data={})
    finally:
        settings.huawei_push_app_id = "app-123"


def test_unexpected_code_raises(monkeypatch):
    def fake_post(url, **kwargs):
        if url == "https://auth.example/token":
            return FakeResponse(payload={"access_token": "at-1", "expires_in": 3600})
        return FakeResponse(payload={"code": "80100003", "msg": "bad request"})

    monkeypatch.setattr(push_provider.httpx, "post", fake_post)

    with pytest.raises(RuntimeError):
        push_provider.send_push(token="t", title="t", body="b", data={})