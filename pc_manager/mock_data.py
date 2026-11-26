"""Deterministic room identifiers and synthetic data for the PC demo."""

from time import time
from uuid import NAMESPACE_URL, uuid5


def now_ms():
    return int(time() * 1000)


def mock_id(label):
    return str(uuid5(NAMESPACE_URL, f"fall-jepa/mock/{label}"))


TEMPORARY_USERNAME = "test1"
TEMPORARY_PASSWORD = "123456"
DEMO_PASSWORD = "demo123"
DEMO_ORGANIZATION_ID = mock_id("organization:demo")
SECOND_ORGANIZATION_ID = mock_id("organization:other")

ROLES = {
    TEMPORARY_USERNAME: ("ORGANIZATION_ADMIN", "机构管理员（临时）"),
    "admin": ("SYSTEM_ADMIN", "演示管理员"),
    "orgadmin": ("ORGANIZATION_ADMIN", "机构管理员"),
    "caregiver": ("CARE_STAFF", "值班护理员"),
    "family": ("FAMILY", "演示家属"),
    "viewer": ("VIEWER", "只读观察员"),
}
USERS = {
    username: {
        "user_id": mock_id(f"user:{username}"),
        "display_name": display_name,
        "role": role,
        "username": username,
    }
    for username, (role, display_name) in ROLES.items()
}
MODEL_VERSION = "1.3.0"
ROOMS = {
    101: ("顾阿姨", "ONLINE", "SAFE", 0.17),
    102: ("周奶奶", "ONLINE", "WARNING", 0.65),
    103: ("陈爷爷", "ONLINE", "CRITICAL", 0.93),
    104: ("李奶奶", "OFFLINE", None, None),
}


def build_devices():
    stamp = now_ms()
    devices, residents = {}, {}
    for number, (resident_name, status, risk_level, risk) in ROOMS.items():
        room_name = f"Room{number}"
        device_id, camera_id, resident_id = (
            mock_id(f"{entity}:{number}") for entity in ("device", "camera", "resident")
        )
        camera = {
            "camera_id": camera_id,
            "name": f"CAM-{number}",
            "room_name": room_name,
            "resident_id": resident_id,
            "resident_name": resident_name,
        }
        device = {
            "device_id": device_id,
            "name": f"Edge-{number}",
            "device_status": status,
            "model_version": MODEL_VERSION,
            "edge_version": "0.4.2",
            "last_seen": stamp if status == "ONLINE" else stamp - 360_000,
            "cameras": [camera],
        }
        if risk_level is not None:
            camera.update(risk=risk, risk_level=risk_level, inferred_at=stamp)
            device.update(fps=15.0, cpu=0.24, gpu=0.48, memory=0.39)
        devices[device_id] = device
        residents[resident_id] = {
            "resident_id": resident_id,
            "name": resident_name,
            "room_name": room_name,
            "device_id": device_id,
            "camera_id": camera_id,
        }
    return devices, residents


def build_event(device, created_at, *, event_id, risk=None, risk_level=None, video=True):
    camera = device["cameras"][0]
    risk = camera["risk"] if risk is None else risk
    return {
        "event_id": event_id,
        "device_id": device["device_id"],
        "camera_id": camera["camera_id"],
        "camera_name": camera["name"],
        "room_name": camera["room_name"],
        "resident_id": camera["resident_id"],
        "resident_name": camera["resident_name"],
        "risk": risk,
        "risk_level": risk_level or camera["risk_level"],
        "model_version": device["model_version"],
        "video_available": video,
        "created_at": created_at,
        "risk_curve": [
            {"inferred_at": created_at + (index - 8) * 250, "risk": round(risk * value, 2)}
            for index, value in enumerate((.22, .26, .23, .31, .47, .6, .73, .92, 1.0))
        ],
    }


def build_models():
    return {
        mock_id(f"model:{version}"): {
            "model_id": mock_id(f"model:{version}"),
            "name": "Fall-JEPA",
            "model_version": version,
            "stage": stage,
            "dataset_version": "demo-1.0",
            "deployed_devices": count,
        }
        for version, stage, count in (
            (MODEL_VERSION, "PRODUCTION", 4),
            ("1.4.0", "CANDIDATE", 0),
            ("1.2.0", "ARCHIVED", 0),
        )
    }
