"""认证、角色与归属三层权限的最小回归。"""
from app import models
from tests.helpers import login


def test_login_success(client):
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "Admin@12345"}
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["access_token"]
    assert data["user"]["role"] == "SYSTEM_ADMIN"


def test_login_wrong_password(client):
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_UNAUTHORIZED"


def test_missing_token_is_unauthorized(client):
    response = client.get("/api/v1/devices")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_UNAUTHORIZED"


def test_viewer_cannot_issue_command(client):
    token = login(client, "viewer", "Demo@12345")
    response = client.post(
        "/api/v1/devices/00000000-0000-4000-8000-000000000001/commands",
        headers={"Authorization": f"Bearer {token}"},
        json={"command_type": "PING"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_FORBIDDEN"


def test_cross_organization_resource_is_404(client, db):
    db.add(
        models.Device(
            id="00000000-0000-4000-8000-0000000000ff",
            name="other-org-device",
            organization_id="99999999-9999-4999-8999-999999999999",
        )
    )
    db.commit()

    token = login(client, "orgadmin", "Demo@12345")
    response = client.get(
        "/api/v1/devices/00000000-0000-4000-8000-0000000000ff",
        headers={"Authorization": f"Bearer {token}"},
    )
    # 越权统一 404，避免用状态码探测资源存在性
    assert response.status_code == 404