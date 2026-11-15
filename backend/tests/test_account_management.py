"""账号管理：重置密码、撤销照护关系、跨组织迁移。"""
import uuid

from app import models
from app.config import settings
from app.security import hash_password
from tests.helpers import login


def _admin_headers(client):
    return {"Authorization": f"Bearer {login(client)}"}


def test_reset_password_invalidates_old_login_and_refresh(client, db):
    staff = db.query(models.User).filter(models.User.username == "staff").one()
    old_login = client.post(
        "/api/v1/auth/login",
        json={"username": "staff", "password": "Demo@12345"},
    )
    assert old_login.status_code == 200
    refresh_token = old_login.json()["data"]["refresh_token"]

    response = client.post(
        f"/api/v1/users/{staff.user_id}/reset-password",
        headers=_admin_headers(client),
        json={"new_password": "NewPass123"},
    )
    assert response.status_code == 200, response.text

    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "staff", "password": "Demo@12345"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "staff", "password": "NewPass123"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
        ).status_code
        == 401
    )


def _seed_family(db):
    org = settings.bootstrap_organization_id
    family = models.User(
        username=f"fam-{uuid.uuid4().hex[:8]}",
        password_hash=hash_password("Demo@12345"),
        display_name="家属",
        role="FAMILY",
        organization_id=org,
        is_active=True,
    )
    db.add(family)
    db.flush()
    relationship = models.CareRelationship(
        user_id=family.user_id,
        resident_id=f"resident-{uuid.uuid4().hex[:8]}",
        organization_id=org,
        relation="FAMILY",
        status="ACTIVE",
    )
    db.add(relationship)
    db.commit()
    return family, relationship


def test_revoke_care_relationship(client, db):
    _family, relationship = _seed_family(db)
    relationship_id = relationship.relationship_id

    response = client.post(
        f"/api/v1/family/relationships/{relationship_id}/revoke",
        headers=_admin_headers(client),
        json={"reason": "家属申请解除"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "REVOKED"

    db.rollback()
    assert db.get(models.CareRelationship, relationship_id).status == "REVOKED"

    again = client.post(
        f"/api/v1/family/relationships/{relationship_id}/revoke",
        headers=_admin_headers(client),
        json={},
    )
    assert again.status_code == 200


def test_transfer_user_organization(client, db):
    org2 = "22222222-2222-4222-8222-222222222222"
    db.add(models.Organization(organization_id=org2, code="ORG2", name="机构二"))
    db.commit()

    staff = db.query(models.User).filter(models.User.username == "staff").one()
    staff_refresh = client.post(
        "/api/v1/auth/login",
        json={"username": "staff", "password": "Demo@12345"},
    ).json()["data"]["refresh_token"]

    response = client.post(
        f"/api/v1/users/{staff.user_id}/transfer-organization",
        headers=_admin_headers(client),
        json={"organization_id": org2},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["organization_id"] == org2

    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": staff_refresh}
        ).status_code
        == 401
    )

    # 旧组织管理员不可见，且无迁移权限
    orgadmin_headers = {
        "Authorization": f"Bearer {login(client, 'orgadmin', 'Demo@12345')}"
    }
    listed = client.get(
        "/api/v1/users", headers=orgadmin_headers, params={"keyword": "staff"}
    )
    assert listed.json()["data"]["total"] == 0

    forbidden = client.post(
        f"/api/v1/users/{staff.user_id}/transfer-organization",
        headers=orgadmin_headers,
        json={"organization_id": settings.bootstrap_organization_id},
    )
    assert forbidden.status_code == 403