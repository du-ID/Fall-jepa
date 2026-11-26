"""接入码（enrollments）：签发/列表/详情/撤销/兑换/过期/权限。"""
from app import models
from tests.helpers import auth, login


def _org(client):
    return auth(login(client, "orgadmin", "Demo@12345"))


def test_create_mobile_enrollment(client):
    r = client.post("/api/v1/enrollments", headers=_org(client),
                    json={"target": "MOBILE", "name": "家属A", "role": "FAMILY", "expires_in": 600})
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["target"] == "MOBILE" and data["status"] == "PENDING"
    assert data.get("enrollment_code")


def test_create_edge_enrollment_and_redeem_device(client):
    headers = _org(client)
    r = client.post("/api/v1/enrollments", headers=headers, json={"target": "EDGE", "name": "边缘节点1"})
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    code, eid = data["enrollment_code"], data["enrollment_id"]

    rr = client.post("/api/v1/enrollments/redeem", json={"target": "EDGE", "enrollment_code": code})
    assert rr.status_code == 200, rr.text
    device_id = rr.json()["data"]["device_id"]
    assert device_id

    devices = client.get("/api/v1/devices", headers=headers, params={"page_size": 100}).json()["data"]["items"]
    assert any(item["device_id"] == device_id for item in devices)

    detail = client.get(f"/api/v1/enrollments/{eid}", headers=headers).json()["data"]
    assert detail["status"] == "REDEEMED" and detail["device_id"] == device_id


def test_redeem_invalid_code(client):
    r = client.post("/api/v1/enrollments/redeem", json={"target": "EDGE", "enrollment_code": "x" * 32})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "ENROLLMENT_CODE_INVALID"


def test_revoke_pending(client):
    headers = _org(client)
    eid = client.post("/api/v1/enrollments", headers=headers,
                      json={"target": "EDGE", "name": "待撤销"}).json()["data"]["enrollment_id"]
    r = client.post(f"/api/v1/enrollments/{eid}/revoke", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "REVOKED"


def test_create_forbidden_for_staff(client):
    headers = auth(login(client, "staff", "Demo@12345"))
    r = client.post("/api/v1/enrollments", headers=headers, json={"target": "EDGE", "name": "x"})
    assert r.status_code == 403


def test_expired_enrollment(client, db):
    headers = _org(client)
    eid = client.post("/api/v1/enrollments", headers=headers,
                      json={"target": "EDGE", "name": "过期"}).json()["data"]["enrollment_id"]
    row = db.get(models.Enrollment, eid)
    row.expires_at = 1
    db.commit()
    detail = client.get(f"/api/v1/enrollments/{eid}", headers=headers).json()["data"]
    assert detail["status"] == "EXPIRED"