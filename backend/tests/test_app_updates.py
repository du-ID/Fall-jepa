"""移动端 App 更新判定：灰度分桶、强制更新、最低版本与降级。"""
from app import models
from app.routers.app_releases import _evaluate_update, _rollout_bucket
from tests.helpers import login

SHA256 = "a" * 64


def _release(**overrides):
    values = {
        "platform": "ANDROID",
        "channel": "STABLE",
        "version": "2.0.0",
        "build_number": 1,
        "artifact_url": "https://example.com/app.apk",
        "sha256": SHA256,
        "size_bytes": 1024,
        "force_update": False,
        "min_supported_version": None,
        "status": "PUBLISHED",
        "rollout_percent": 100,
    }
    values.update(overrides)
    return models.AppRelease(**values)


def test_rollout_bucket_is_stable():
    first = _rollout_bucket("ANDROID", "STABLE", "verify-install-key")
    second = _rollout_bucket("ANDROID", "STABLE", "verify-install-key")
    assert first == second
    assert 0 <= first < 100


def test_new_version_and_up_to_date():
    release = _release()
    assert _evaluate_update(release, "ANDROID", "STABLE", "1.0.0", 1, None) == {
        "update_available": True,
        "force": False,
        "reason": "NEW_VERSION",
    }
    assert (
        _evaluate_update(release, "ANDROID", "STABLE", "2.0.0", 1, None)["reason"]
        == "UP_TO_DATE"
    )


def test_force_update_wins_over_rollout():
    release = _release(force_update=True, rollout_percent=0)
    verdict = _evaluate_update(release, "ANDROID", "STABLE", "1.0.0", 1, "any-key")
    assert verdict == {
        "update_available": True,
        "force": True,
        "reason": "FORCE_UPDATE",
    }


def test_below_min_supported_is_forced():
    release = _release(min_supported_version="1.5.0", rollout_percent=0)
    verdict = _evaluate_update(release, "ANDROID", "STABLE", "1.0.0", 1, "any-key")
    assert verdict == {
        "update_available": True,
        "force": True,
        "reason": "BELOW_MIN_SUPPORTED",
    }


def test_rollout_hold_for_unlucky_bucket():
    release = _release(rollout_percent=10)
    install_key = None
    for index in range(200):
        candidate = f"verify-key-{index}"
        if _rollout_bucket("ANDROID", "STABLE", candidate) >= 10:
            install_key = candidate
            break
    assert install_key is not None

    verdict = _evaluate_update(release, "ANDROID", "STABLE", "1.0.0", 1, install_key)
    assert verdict == {
        "update_available": False,
        "force": False,
        "reason": "ROLLOUT_HOLD",
    }


def test_forced_downgrade_for_rollback():
    release = _release(version="1.0.0", force_update=True)
    verdict = _evaluate_update(release, "ANDROID", "STABLE", "2.0.0", 1, None)
    assert verdict == {
        "update_available": True,
        "force": True,
        "reason": "FORCED_DOWNGRADE",
    }


def test_app_update_api_flow(client):
    headers = {"Authorization": f"Bearer {login(client)}"}

    no_release = client.get(
        "/api/v1/app-updates/check", params={"platform": "ANDROID", "version": "1.0.0"}
    )
    assert no_release.json()["data"]["reason"] == "NO_RELEASE"

    registered = client.post(
        "/api/v1/app-releases",
        headers=headers,
        json={
            "platform": "ANDROID",
            "channel": "STABLE",
            "version": "2.0.0",
            "build_number": 1,
            "artifact_url": "https://example.com/app.apk",
            "sha256": SHA256,
            "size_bytes": 1024,
        },
    )
    assert registered.status_code == 201
    release_id = registered.json()["data"]["app_release_id"]

    published = client.post(
        f"/api/v1/app-releases/{release_id}/publish",
        headers=headers,
        json={"rollout_percent": 100},
    )
    assert published.status_code == 200

    checked = client.get(
        "/api/v1/app-updates/check",
        params={"platform": "ANDROID", "version": "1.0.0", "build_number": 1},
    )
    data = checked.json()["data"]
    assert data["update_available"] is True
    assert data["reason"] == "NEW_VERSION"
    assert data["latest"]["version"] == "2.0.0"