"""用 PC 客户端的真实代码连云端做联调验证（调试跳过自签证书校验）。

在项目根用 PC 的 venv 运行：
    set FALLJEPA_PC_INSECURE_TLS=1
    <venv>/Scripts/python.exe deploy/verify-pc-client.py
"""
import os
import sys

os.environ.setdefault("FALLJEPA_PC_INSECURE_TLS", "1")
sys.path.insert(0, os.getcwd())

from pc_manager.client import CloudClient, load_config  # noqa: E402


def count(value):
    if isinstance(value, dict):
        return len(value.get("items", value))
    if isinstance(value, list):
        return len(value)
    return value


cfg = load_config("pc_manager/connection.cloud.json")
if cfg is None:
    print("FAIL: 未加载到 connection.cloud.json")
    raise SystemExit(1)
print("base_url =", cfg.base_url, "| ws_url =", cfg.ws_url)

client = CloudClient(cfg)
login_result = client.login("orgadmin", "Demo@12345")
user = (login_result or {}).get("user") if isinstance(login_result, dict) else login_result
print("login OK, user =", user)

devices = client.devices()
alarms = client.alarms()
events = client.events()
enrollments = client.enrollments()
print("devices =", count(devices))
print("alarms  =", count(alarms))
print("events  =", count(events))
print("enrollments =", count(enrollments))
print("PC_CLIENT_OK")