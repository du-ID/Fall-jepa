"""PC Manager / Mobile App 模拟客户端 + 权限验证（本地联调用，无真实前端）。

  python mock_clients.py --mode pc        # 模拟 PC：登录 -> 设备 -> 事件 -> 告警处置 -> 下发命令
  python mock_clients.py --mode mobile    # 模拟 Mobile：订阅 WebSocket 实时接收告警
  python mock_clients.py --mode rbac      # 按 permission_model.md 验证越权用例

依赖：httpx、websockets。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

import httpx
import websockets

DEFAULT_ADMIN = ("orgadmin", "Demo@12345")
DEMO_ORG = "11111111-1111-1111-1111-111111111111"


def api(
    base: str,
    method: str,
    path: str,
    payload: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(timeout=10.0) as client:
        resp = client.request(method, f"{base}/api/v1{path}", json=payload, headers=headers)
        try:
            body = resp.json()
        except ValueError:
            body = {}
        return resp.status_code, body


def data_of(base: str, method: str, path: str, payload: dict | None = None, token: str | None = None) -> dict:
    status, body = api(base, method, path, payload, token)
    if not body.get("success"):
        raise RuntimeError(f"{method} {path} -> {status} {body}")
    return body["data"]


def login(base: str, username: str, password: str) -> dict:
    return data_of(base, "POST", "/auth/login", {"username": username, "password": password})


def print_section(title: str) -> None:
    print(f"\n--- {title} ---")


def run_pc(base: str, username: str, password: str) -> int:
    session = login(base, username, password)
    token = session["access_token"]
    print(f"登录成功：{session['user']['display_name']}({session['user']['role']})")

    print_section("设备列表")
    devices = data_of(base, "GET", "/devices", token=token)["items"]
    for device in devices:
        print(
            f"  {device['name'][:8]}… status={device['device_status']:<8} "
            f"risk={device['risk']} level={device['risk_level']}"
        )

    print_section("事件列表")
    events = data_of(base, "GET", "/events?page_size=5", token=token)
    print(f"  total={events['total']}")
    for event in events["items"]:
        print(f"  {event['event_id'][:8]}… {event['risk_level']} risk={event['risk']}")

    print_section("待处置告警")
    alarms = data_of(base, "GET", "/alarms?alarm_status=NEW&page_size=5", token=token)["items"]
    print(f"  待处理 {len(alarms)} 条")

    if alarms:
        alarm_id = alarms[0]["alarm_id"]
        print(f"  抢单 {alarm_id[:8]}…")
        data_of(base, "POST", f"/alarms/{alarm_id}/assign", {}, token=token)
        data_of(base, "POST", f"/alarms/{alarm_id}/acknowledge", None, token=token)
        data_of(base, "POST", f"/alarms/{alarm_id}/in_progress", None, token=token)
        resolved = data_of(
            base,
            "POST",
            f"/alarms/{alarm_id}/resolve",
            {"result": "CONFIRMED_FALL", "notes": "PC 模拟客户端完成处置"},
            token=token,
        )
        print(f"  最终状态={resolved['alarm_status']} result={resolved['result']}")

    online = [d for d in devices if d["device_status"] != "OFFLINE"]
    if not online:
        print("\n没有在线设备，跳过命令下发")
        return 0

    print_section("下发命令")
    device_id = online[0]["device_id"]
    status, body = api(
        base, "POST", f"/devices/{device_id}/commands", {"command_type": "PING"}, token=token
    )
    if status == 403:
        print(f"  当前角色无命令下发权限：{body['error']['code']}")
        return 0
    if not body.get("success"):
        raise RuntimeError(f"命令下发失败：{status} {body}")

    task = body["data"]
    print(f"  command_id={task['command_id'][:8]}… 初始状态={task['status']}")
    print("  等待 Edge 回执…")
    for _ in range(15):
        time.sleep(1)
        current = data_of(base, "GET", f"/commands/{task['command_id']}", token=token)
        if current["status"] in {"SUCCESS", "FAILED", "TIMEOUT"}:
            print(f"  最终状态={current['status']} result={current['result']}")
            break
    else:
        print("  超时未收到回执（Edge Simulator 是否在运行？）")
    return 0


async def run_mobile(base: str, username: str, password: str, seconds: float) -> int:
    session = login(base, username, password)
    token = session["access_token"]
    ws_url = base.replace("http", "ws", 1) + f"/api/v1/ws/stream?token={token}"
    print_section("订阅实时推送")
    print(f"  {base.replace('http', 'ws', 1)}/api/v1/ws/stream?token=<access_token>")
    deadline = time.monotonic() + seconds
    async with websockets.connect(ws_url) as websocket:
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(
                    websocket.recv(), timeout=max(0.1, deadline - time.monotonic())
                )
            except asyncio.TimeoutError:
                break
            message = json.loads(raw)
            data = message.get("data", {})
            print(
                f"  [{message['type']}] {message.get('action', ''):<12} "
                f"{str(data.get('alarm_id') or data.get('command_id') or '')[:8]}…"
            )
    print("  订阅结束")
    return 0


def run_rbac(base: str) -> int:
    """按 common/contracts/docs/permission_model.md 的越权用例做快速验证。"""
    results: list[tuple[str, bool, str]] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        results.append((name, passed, detail))
        print(f"  {'PASS' if passed else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")

    print_section("认证")
    status, body = api(base, "GET", "/devices")
    check("P-01 未携带令牌访问设备列表", status == 401 and body["error"]["code"] == "AUTH_UNAUTHORIZED", f"{status}")

    status, body = api(base, "POST", "/auth/login", {"username": "admin", "password": "wrong"})
    check("错误密码被拒", status == 401 and body["error"]["code"] == "AUTH_UNAUTHORIZED", f"{status}")

    admin = login(base, "admin", "Admin@12345")
    admin_token = admin["access_token"]

    print_section("角色边界")
    staff = login(base, "staff", "Demo@12345")
    devices = data_of(base, "GET", "/devices", token=staff["access_token"])["items"]
    online = [d for d in devices if d["device_status"] != "OFFLINE"]
    if online:
        status, body = api(
            base,
            "POST",
            f"/devices/{online[0]['device_id']}/commands",
            {"command_type": "PING"},
            token=staff["access_token"],
        )
        check("P-07 CARE_STAFF 下发设备命令被拒", status == 403 and body["error"]["code"] == "AUTH_FORBIDDEN", f"{status}")

    family = login(base, "family", "Demo@12345")
    status, body = api(base, "GET", "/events", token=family["access_token"])
    check("P-05 FAMILY 未建照护关系读取事件被拒", status == 403 and body["error"]["code"] == "AUTH_FORBIDDEN", f"{status}")

    alarms = data_of(base, "GET", "/alarms?page_size=1", token=admin_token)["items"]
    if alarms:
        viewer = login(base, "viewer", "Demo@12345")
        status, body = api(
            base, "POST", f"/alarms/{alarms[0]['alarm_id']}/assign", {}, token=viewer["access_token"]
        )
        check("VIEWER 处置告警被拒", status == 403 and body["error"]["code"] == "AUTH_FORBIDDEN", f"{status}")

    print_section("令牌生命周期")
    pair = login(base, "orgadmin", "Demo@12345")
    status, body = api(base, "POST", "/auth/refresh", {"refresh_token": pair["refresh_token"]})
    check("Refresh 轮换成功", status == 200 and body.get("success"), f"{status}")

    status, body = api(base, "POST", "/auth/refresh", {"refresh_token": pair["refresh_token"]})
    check("P-09 旧 Refresh 复用被识别", status == 401 and body["error"]["code"] == "AUTH_REFRESH_REUSED", f"{status}")

    victim = login(base, "viewer", "Demo@12345")
    status, _ = api(base, "POST", "/auth/logout", token=victim["access_token"])
    status_after, body_after = api(base, "GET", "/devices", token=victim["access_token"])
    check("登出后 Access Token 立即失效", status_after == 401 and body_after["error"]["code"] == "AUTH_TOKEN_INVALID", f"{status_after}")

    print_section("审计日志")
    denied = data_of(base, "GET", "/audit-logs?result=DENIED&page_size=100", token=admin_token)
    denied_actions = {item["action"] for item in denied["items"]}
    check(
        "P-16 拒绝事件已留痕",
        "GET /api/v1/events" in denied_actions,
        f"denied_total={denied['total']}",
    )
    check(
        "审计记录带 trace_id",
        all(item.get("trace_id") for item in denied["items"]),
        f"items={len(denied['items'])}",
    )

    status, body = api(base, "GET", "/audit-logs", token=staff["access_token"])
    check("CARE_STAFF 读取审计日志被拒", status == 403 and body["error"]["code"] == "AUTH_FORBIDDEN", f"{status}")

    org_audit = data_of(base, "GET", "/audit-logs?page_size=100", token=pair["access_token"])
    org_ids = {item["organization_id"] for item in org_audit["items"]}
    check("ORGANIZATION_ADMIN 审计仅限本组织", org_ids <= {DEMO_ORG}, str(org_ids))

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n结果：{passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Fall-JEPA PC / Mobile 模拟客户端与权限验证")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--mode", choices=["pc", "mobile", "rbac"], default="pc")
    parser.add_argument("--username", default=DEFAULT_ADMIN[0])
    parser.add_argument("--password", default=DEFAULT_ADMIN[1])
    parser.add_argument("--seconds", type=float, default=15.0, help="Mobile 订阅时长")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    if args.mode == "pc":
        return run_pc(base, args.username, args.password)
    if args.mode == "rbac":
        return run_rbac(base)
    return asyncio.run(run_mobile(base, args.username, args.password, args.seconds))


if __name__ == "__main__":
    sys.exit(main())
