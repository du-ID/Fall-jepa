"""多 Edge 上游路由验证脚本（方案 A）。

流程：给两台设备分别 PATCH edge_base_url(A/B)，各自创建 live-session，断言返回的
preview_url 指向对应上游地址；最后恢复设备 edge_base_url 为空，避免污染。

依赖环境变量（避免把地址写死进仓库）：
    FJ_BASE      云端地址，如 https://<server-host>:8443
    FJ_CA        自签证书路径（可选；不传则 verify=False）
    FJ_ADMIN_USER / FJ_ADMIN_PASS  管理员账号（需 SYSTEM_ADMIN 或 ORGANIZATION_ADMIN）

用法：
    FJ_BASE=https://<server-host>:8443 FJ_CA=/path/ca.crt \
    FJ_ADMIN_USER=admin FJ_ADMIN_PASS=*** \
    python deploy/verify-multi-edge.py \
        --device-a <deviceA> --edge-a http://127.0.0.1:9101 \
        --device-b <deviceB> --edge-b http://127.0.0.1:9102
"""
import argparse
import os
import sys
from urllib.parse import urlsplit

import requests

BASE = os.environ.get("FJ_BASE", "").rstrip("/")
CA = os.environ.get("FJ_CA") or ""
USER = os.environ.get("FJ_ADMIN_USER", "admin")
PASS = os.environ.get("FJ_ADMIN_PASS", "")


def session():
    s = requests.Session()
    if CA:
        s.verify = CA
    else:
        s.verify = False
        requests.packages.urllib3.disable_warnings()
    if not BASE or not PASS:
        print("缺少 FJ_BASE / FJ_ADMIN_PASS 环境变量")
        sys.exit(2)
    resp = s.post(f"{BASE}/api/v1/auth/login", json={"username": USER, "password": PASS}, timeout=20)
    resp.raise_for_status()
    token = resp.json()["data"]["access_token"]
    s.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return s


def set_edge(s, device_id, edge_base_url):
    r = s.patch(f"{BASE}/api/v1/devices/{device_id}", json={"edge_base_url": edge_base_url}, timeout=20)
    r.raise_for_status()
    return r.json()["data"].get("edge_base_url")


def preview_port(s, device_id):
    r = s.post(f"{BASE}/api/v1/devices/{device_id}/live-sessions", json={}, timeout=20)
    r.raise_for_status()
    url = r.json()["data"]["preview_url"]
    parts = urlsplit(url)
    return parts.netloc, url


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device-a", required=True)
    ap.add_argument("--edge-a", required=True)
    ap.add_argument("--device-b", required=True)
    ap.add_argument("--edge-b", required=True)
    args = ap.parse_args()

    s = session()
    ok = True
    try:
        set_edge(s, args.device_a, args.edge_a)
        set_edge(s, args.device_b, args.edge_b)
        netloc_a, url_a = preview_port(s, args.device_a)
        netloc_b, url_b = preview_port(s, args.device_b)
        print("A preview:", url_a)
        print("B preview:", url_b)
        exp_a = urlsplit(args.edge_a).netloc
        exp_b = urlsplit(args.edge_b).netloc
        if netloc_a != exp_a:
            print(f"FAIL: A 期望 {exp_a} 实际 {netloc_a}")
            ok = False
        if netloc_b != exp_b:
            print(f"FAIL: B 期望 {exp_b} 实际 {netloc_b}")
            ok = False
        if netloc_a == netloc_b:
            print("FAIL: A/B 路由到了同一上游")
            ok = False
    finally:
        # 恢复为空 → 回退全局上游，避免污染
        for dev in (args.device_a, args.device_b):
            try:
                set_edge(s, dev, None)
            except Exception:
                pass
    print("MULTI_EDGE_ROUTE_OK" if ok else "MULTI_EDGE_ROUTE_FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()