"""App 版本组织定向、定时扩量与版本对比。"""
import time

from app import models
from app.routers.app_releases import _effective_rollout_percent
from tests.helpers import login

SHA256 = "c" * 64


def _register(client, headers, version, build=1):
    response = client.post(
        "/api/v1/app-releases",
        headers=headers,
        json={
            "platform": "ANDROID",
            "channel": "STABLE",
            "version": version,
            "build_number": build,
            "artifact_url": "https://example.com/app.apk",
            "sha256": SHA256,
            "size_bytes": 1024,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["app_release_id"]


def test_organization_targeting(client):
    headers = {"Authorization": f"Bearer {login(client)}"}
    release_id = _register(client, headers, "3.0.0")
    published = client.post(
        f"/api/v1/app-releases/{release_id}/publish",
        headers=headers,
        json={"rollout_percent": 100, "target_organization_ids": ["org-1"]},
    )
    assert published.status_code == 200

    allowed = client.get(
        "/api/v1/app-updates/check",
        params={
            "platform": "ANDROID",
            "version": "1.0.0",
            "organization_id": "org-1",
        },
    ).json()["data"]
    assert allowed["update_available"] is True
    assert allowed["reason"] == "NEW_VERSION"

    excluded = client.get(
        "/api/v1/app-updates/check",
        params={
            "platform": "ANDROID",
            "version": "1.0.0",
            "organization_id": "org-2",
        },
    ).json()["data"]
    assert excluded["update_available"] is False
    assert excluded["reason"] == "ORGANIZATION_EXCLUDED"

    missing_org = client.get(
        "/api/v1/app-updates/check",
        params={"platform": "ANDROID", "version": "1.0.0"},
    ).json()["data"]
    assert missing_org["reason"] == "ORGANIZATION_EXCLUDED"


def test_effective_rollout_plan():
    now_ms = int(time.time() * 1000)
    release = models.AppRelease(
        platform="ANDROID",
        channel="STABLE",
        version="4.0.0",
        build_number=1,
        artifact_url="https://example.com/app.apk",
        sha256=SHA256,
        size_bytes=1024,
        rollout_percent=10,
        rollout_plan={
            "start_at": now_ms - 2 * 86_400_000,
            "increment_per_day": 10,
            "max_percent": 50,
        },
    )
    assert _effective_rollout_percent(release, now_ms=now_ms) == 30


def test_rollout_plan_api_returns_effective_percent(client):
    headers = {"Authorization": f"Bearer {login(client)}"}
    release_id = _register(client, headers, "5.0.0")
    start_at = int(time.time() * 1000) - 2 * 86_400_000
    published = client.post(
        f"/api/v1/app-releases/{release_id}/publish",
        headers=headers,
        json={
            "rollout_percent": 10,
            "rollout_plan": {
                "start_at": start_at,
                "increment_per_day": 10,
                "max_percent": 50,
            },
        },
    )
    assert published.status_code == 200

    checked = client.get(
        "/api/v1/app-updates/check",
        params={"platform": "ANDROID", "version": "1.0.0"},
    ).json()["data"]
    assert checked["rollout_percent"] == 30


def test_release_compare(client):
    headers = {"Authorization": f"Bearer {login(client)}"}
    first = _register(client, headers, "6.0.0", build=1)
    second = _register(client, headers, "6.1.0", build=2)

    response = client.get(
        f"/api/v1/app-releases/{first}/compare",
        headers=headers,
        params={"with_id": second},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["left"]["version"] == "6.0.0"
    assert data["right"]["version"] == "6.1.0"
    assert data["differences"]["version"] == {"from": "6.0.0", "to": "6.1.0"}
    assert data["differences"]["build_number"] == {"from": 1, "to": 2}