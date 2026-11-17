"""机构管理员代开户：创建家属账号、绑定住户、列表查询。"""
import uuid

from app import models
from app.config import settings
from tests.helpers import auth, login


def _admin(client):
    # 家属开户只允许机构管理员，使用 seed 预置的 orgadmin
    return auth(login(client, "orgadmin", "Demo@12345"))


def _system_admin(client):
    return auth(login(client))


def _resident(db, name="测试住户"):
    resident = models.Resident(
        organization_id=settings.bootstrap_organization_id,
        name=name,
        status="ACTIVE",
    )
    db.add(resident)
    db.commit()
    return resident


def _create(client, resident, username, password="Family123"):
    return client.post(
        "/api/v1/family/accounts",
        headers=_admin(client),
        json={
            "resident_id": resident.resident_id,
            "username": username,
            "password": password,
            "display_name": "张女士",
        },
    )


def test_create_family_account_binds_resident(client, db):
    resident = _resident(db)
    username = f"fam-{uuid.uuid4().hex[:8]}"

    response = _create(client, resident, username)
    assert response.status_code == 201, response.text

    data = response.json()["data"]
    assert data["user"]["username"] == username
    assert data["user"]["role"] == "FAMILY"
    assert data["binding"]["resident_id"] == resident.resident_id
    assert data["binding"]["resident_name"] == "测试住户"

    user = db.query(models.User).filter(models.User.username == username).one()
    relationship = (
        db.query(models.CareRelationship)
        .filter(models.CareRelationship.user_id == user.user_id)
        .one()
    )
    assert relationship.status == "ACTIVE"
    assert relationship.organization_id == resident.organization_id
    assert relationship.granted_by is not None


def test_new_family_account_can_login(client, db):
    resident = _resident(db)
    username = f"fam-{uuid.uuid4().hex[:8]}"
    assert _create(client, resident, username).status_code == 201

    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": "Family123"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["user"]["role"] == "FAMILY"


def test_create_family_account_unknown_resident(client):
    response = client.post(
        "/api/v1/family/accounts",
        headers=_admin(client),
        json={
            "resident_id": str(uuid.uuid4()),
            "username": f"fam-{uuid.uuid4().hex[:8]}",
            "password": "Family123",
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESIDENT_NOT_FOUND"


def test_create_family_account_inactive_resident(client, db):
    resident = models.Resident(
        organization_id=settings.bootstrap_organization_id,
        name="停用住户",
        status="INACTIVE",
    )
    db.add(resident)
    db.commit()

    response = _create(client, resident, f"fam-{uuid.uuid4().hex[:8]}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESIDENT_NOT_FOUND"


def test_create_family_account_duplicate_username(client, db):
    resident = _resident(db)
    response = _create(client, resident, "staff")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AUTH_USERNAME_TAKEN"


def test_create_family_account_weak_password(client, db):
    resident = _resident(db)
    response = _create(client, resident, f"fam-{uuid.uuid4().hex[:8]}", password="short")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "AUTH_WEAK_PASSWORD"


def test_create_family_account_forbidden_for_staff(client, db):
    resident = _resident(db)
    response = client.post(
        "/api/v1/family/accounts",
        headers=auth(login(client, "staff", "Demo@12345")),
        json={
            "resident_id": resident.resident_id,
            "username": f"fam-{uuid.uuid4().hex[:8]}",
            "password": "Family123",
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_FORBIDDEN"


def test_create_family_account_forbidden_for_system_admin(client, db):
    resident = _resident(db)
    response = client.post(
        "/api/v1/family/accounts",
        headers=_system_admin(client),
        json={
            "resident_id": resident.resident_id,
            "username": f"fam-{uuid.uuid4().hex[:8]}",
            "password": "Family123",
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_FORBIDDEN"


def test_list_family_accounts_returns_bindings(client, db):
    resident = _resident(db, name="301 房住户")
    username = f"fam-{uuid.uuid4().hex[:8]}"
    assert _create(client, resident, username).status_code == 201

    response = client.get(
        f"/api/v1/family/accounts?keyword={username}", headers=_admin(client)
    )
    assert response.status_code == 200, response.text

    data = response.json()["data"]
    assert data["total"] == 1
    item = data["items"][0]
    assert item["username"] == username
    assert item["bindings"][0]["resident_name"] == "301 房住户"
    assert item["bindings"][0]["status"] == "ACTIVE"


def test_list_family_accounts_forbidden_for_staff(client):
    response = client.get(
        "/api/v1/family/accounts", headers=auth(login(client, "staff", "Demo@12345"))
    )
    assert response.status_code == 403