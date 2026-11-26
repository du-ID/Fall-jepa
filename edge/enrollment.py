"""Redeem an Edge enrollment code with the Cloud that issued it."""

from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import requests


@dataclass(frozen=True)
class EdgeEnrollment:
    device_id: str
    organization_id: str
    enrollment_id: str
    name: str
    cloud_base_url: str


def redeem_enrollment(cloud_base_url: str, enrollment_code: str) -> EdgeEnrollment:
    endpoint = urlsplit(cloud_base_url.strip())
    if endpoint.scheme not in {"https", "http"} or not endpoint.hostname:
        raise ValueError("请输入完整的 Cloud HTTPS 地址")
    if endpoint.scheme == "http" and endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("远程 Cloud 接入需要 HTTPS")
    if endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment:
        raise ValueError("Cloud 地址只需填写服务器地址、端口和可选路径")
    if endpoint.port == 0:
        raise ValueError("Cloud 端口无效")
    path = endpoint.path.rstrip("/")
    if path.endswith("/api/v1"):
        path = path[:-len("/api/v1")]
    base = urlunsplit((endpoint.scheme, endpoint.netloc, path, "", ""))
    code = enrollment_code.strip()
    if not 1 <= len(code) <= 256:
        raise ValueError("请输入 PC 管理员生成的有效 Edge 接入码")
    try:
        response = requests.post(
            f"{base}/api/v1/enrollments/redeem", json={"target": "EDGE", "enrollment_code": code},
            headers={"Accept": "application/json"}, timeout=(5, 10), allow_redirects=False,
        )
    except requests.Timeout:
        raise RuntimeError("Cloud 接入请求超时，可先在 PC 接入记录中查看该接入码状态") from None
    except requests.RequestException:
        raise RuntimeError("无法连接 Cloud，请检查地址、网络和证书") from None
    if response.status_code == 404:
        raise ValueError("Edge 接入码无效、已使用或已过期")
    if response.status_code != 200:
        raise RuntimeError(f"Cloud 接入请求失败（HTTP {response.status_code}）")
    try:
        body = response.json()
        record = body["data"]
        if body["success"] is not True or record["target"] != "EDGE" or record["status"] != "REDEEMED":
            raise ValueError
        name = record["name"]
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError
        return EdgeEnrollment(
            device_id=str(UUID(record["device_id"])), organization_id=str(UUID(record["organization_id"])),
            enrollment_id=str(UUID(record["enrollment_id"])), name=name, cloud_base_url=base,
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        raise RuntimeError("Cloud 接入响应无效，请在 PC 接入记录中查看登记状态") from None
