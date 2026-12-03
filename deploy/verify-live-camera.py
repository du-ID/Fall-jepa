"""多摄像头 camera_id 透传验证脚本。

流程：登录后对同一设备分别以不同 camera_id（以及不带 camera_id）创建 live-session，
断言返回的 preview_url 查询参数中 camera_id 与请求一致、不带时缺省；最后结束会话清理。

依赖环境变量（避免把地址/口令写死进仓库）：
    FJ_BASE      云端地址，如 https://<server-host>:8443
    FJ_CA        自签证书路径（可选；不传则 verify=False）
    FJ_ADMIN_USER / FJ_ADMIN_PASS  管理员账号（需 SYSTEM_ADMIN 或 ORGANIZATION_ADMIN）

用法：
    FJ_BASE=https://<server-host>:8443 FJ_CA=/path/ca.crt \
    FJ_ADMIN_USER=admin FJ_ADMIN_PASS=*** \
    python deploy/verify-live-camera.py --device <device-id> --camera cam-a --camera-b cam-b

不传 --device 时自动选择一台 ONLINE 设备（需先有 Edge 供流使设备在线）。
"""
import argparse
import os
import sys
from urllib.parse import parse_qs, urlsplit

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


def first_online_device(s):
    r = s.get(
        f"{BASE}/api/v1/devices",
        params={"device_status": "ONLINE", "page_size": 1},
        timeout=20,
    )
    r.raise_for_status()
    items = r.json()["data"].get("items") or []
    return items[0]["device_id"] if items else None


def create_session(s, device_id, camera_id):
    body = {"camera_id": camera_id} if camera_id is not None else {}
    r = s.post(f"{BASE}/api/v1/devices/{device_id}/live-sessions", json=body, timeout=20)
    r.raise_for_status()
    return r.json()["data"]


def query_camera(preview_url):
    q = parse_qs(urlsplit(preview_url).query)
    return (q.get("camera_id") or [None])[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default=None, help="目标设备 ID；省略则自动选一台 ONLINE 设备")
    ap.add_argument("--camera", default="cam-a")
    ap.add_argument("--camera-b", default="cam-b")
    args = ap.parse_args()

    s = session()
    device = args.device
    if not device:
        device = first_online_device(s)
        if not device:
            print("未找到 ONLINE 设备，无法验证（请先启动 Edge 使设备在线，或用 --device 指定）")
            sys.exit(2)
        print("自动选择 ONLINE 设备:", device)

    ok = True
    session_ids = set()
    try:
        d1 = create_session(s, device, args.camera)
        d2 = create_session(s, device, args.camera_b)
        d0 = create_session(s, device, None)
        for d in (d1, d2, d0):
            sid = d.get("session_id")
            if sid:
                session_ids.add(sid)

        url1, url2, url0 = d1["preview_url"], d2["preview_url"], d0["preview_url"]
        print("cam-a preview:", url1)
        print("cam-b preview:", url2)
        print("default preview:", url0)

        if query_camera(url1) != args.camera:
            print(f"FAIL: 期望 camera_id={args.camera} 实际 {query_camera(url1)}")
            ok = False
        if query_camera(url2) != args.camera_b:
            print(f"FAIL: 期望 camera_id={args.camera_b} 实际 {query_camera(url2)}")
            ok = False
        if query_camera(url0) is not None:
            print(f"FAIL: 未指定 camera_id 时 preview_url 不应包含 camera_id，实际 {query_camera(url0)}")
            ok = False
        if query_camera(url1) == query_camera(url2):
            print("FAIL: 不同 camera_id 未体现差异")
            ok = False
    finally:
        for sid in session_ids:
            try:
                s.post(f"{BASE}/api/v1/live-sessions/{sid}/end", timeout=20)
            except Exception:
                pass
    print("LIVE_CAMERA_OK" if ok else "LIVE_CAMERA_FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()