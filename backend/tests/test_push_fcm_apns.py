"""FCM v1 / APNs 适配：JWT 签名、请求体、失效码与凭证缓存。"""
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app import push_provider
from app.config import settings


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _private_pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture()
def fcm(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(settings, "push_provider", "fcm")
    monkeypatch.setattr(settings, "fcm_project_id", "proj-1")
    monkeypatch.setattr(settings, "fcm_client_email", "svc@example.com")
    monkeypatch.setattr(settings, "fcm_private_key", _private_pem(key))
    monkeypatch.setattr(settings, "fcm_auth_url", "https://auth.example/token")
    monkeypatch.setattr(settings, "fcm_api_base", "https://fcm.example")
    push_provider.reset_fcm_token_cache()
    yield key
    push_provider.reset_fcm_token_cache()


@pytest.fixture()
def apns(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(settings, "push_provider", "apns")
    monkeypatch.setattr(settings, "apns_team_id", "TEAM123")
    monkeypatch.setattr(settings, "apns_key_id", "KEY123")
    monkeypatch.setattr(settings, "apns_private_key", _private_pem(key))
    monkeypatch.setattr(settings, "apns_topic", "com.example.app")
    monkeypatch.setattr(settings, "apns_base_url", "https://apns.example")
    push_provider.reset_apns_token_cache()
    yield key
    push_provider.reset_apns_token_cache()


def test_fcm_send_uses_signed_jwt_and_caches_token(fcm, monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if url == "https://auth.example/token":
            return FakeResponse(payload={"access_token": "fcm-at", "expires_in": 3600})
        return FakeResponse(payload={"name": "projects/proj-1/messages/1"})

    monkeypatch.setattr(push_provider.httpx, "post", fake_post)

    first = push_provider.send_push(
        token="dev-1", title="告警", body="跌倒", data={"notification_id": "n1"}
    )
    second = push_provider.send_push(
        token="dev-1", title="告警", body="跌倒", data={"notification_id": "n2"}
    )

    assert first == "projects/proj-1/messages/1"
    assert second == first
    # OAuth token 只换一次
    assert sum(1 for url, _ in calls if url == "https://auth.example/token") == 1

    auth_kwargs = [kwargs for url, kwargs in calls if url == "https://auth.example/token"][0]
    assertion = auth_kwargs["data"]["assertion"]
    decoded = jwt.decode(
        assertion,
        fcm.public_key(),
        algorithms=["RS256"],
        audience="https://auth.example/token",
    )
    assert decoded["iss"] == "svc@example.com"
    assert decoded["scope"].endswith("firebase.messaging")

    send_body = [
        kwargs for url, kwargs in calls if "messages:send" in url
    ][0]["json"]["message"]
    assert send_body["token"] == "dev-1"
    assert send_body["notification"]["title"] == "告警"
    assert send_body["data"] == {"notification_id": "n1"}


def test_fcm_unregistered_marks_token_invalid(fcm, monkeypatch):
    def fake_post(url, **kwargs):
        if url == "https://auth.example/token":
            return FakeResponse(payload={"access_token": "fcm-at", "expires_in": 3600})
        return FakeResponse(status_code=404, text="UNREGISTERED")

    monkeypatch.setattr(push_provider.httpx, "post", fake_post)

    with pytest.raises(push_provider.PushTokenInvalid):
        push_provider.send_push(token="bad", title="t", body="b", data={})


def test_fcm_missing_credentials_raises(monkeypatch):
    monkeypatch.setattr(settings, "push_provider", "fcm")
    monkeypatch.setattr(settings, "fcm_project_id", None)
    monkeypatch.setattr(settings, "fcm_client_email", None)
    monkeypatch.setattr(settings, "fcm_private_key", None)
    push_provider.reset_fcm_token_cache()

    with pytest.raises(RuntimeError):
        push_provider.send_push(token="t", title="t", body="b", data={})


def test_apns_send_builds_es256_token(apns, monkeypatch):
    calls = []

    def fake_post(url, payload, headers, timeout):
        calls.append((url, payload, headers))
        return FakeResponse(headers={"apns-id": "apns-1"})

    monkeypatch.setattr(push_provider, "_apns_post", fake_post)

    result = push_provider.send_push(
        token="dev-2", title="告警", body="跌倒", data={"notification_id": "n2"}
    )
    assert result == "apns-1"

    url, payload, headers = calls[0]
    assert url == "https://apns.example/3/device/dev-2"
    assert headers["apns-topic"] == "com.example.app"
    assert headers["apns-push-type"] == "alert"

    provider_token = headers["authorization"].split()[1]
    assert jwt.get_unverified_header(provider_token)["kid"] == "KEY123"
    decoded = jwt.decode(
        provider_token, apns.public_key(), algorithms=["ES256"]
    )
    assert decoded["iss"] == "TEAM123"

    assert payload["aps"]["alert"]["title"] == "告警"
    assert payload["data"] == {"notification_id": "n2"}


def test_apns_unregistered_marks_token_invalid(apns, monkeypatch):
    monkeypatch.setattr(
        push_provider,
        "_apns_post",
        lambda *args, **kwargs: FakeResponse(status_code=410, text="Unregistered"),
    )

    with pytest.raises(push_provider.PushTokenInvalid):
        push_provider.send_push(token="bad", title="t", body="b", data={})