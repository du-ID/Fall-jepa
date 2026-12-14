from __future__ import annotations

import json
import math
import os
import re
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit
from uuid import UUID, uuid4


@dataclass(frozen=True)
class SourceConfig:
    type: str
    value: str


@dataclass(frozen=True)
class RelayConfig:
    url: str
    token: str = field(repr=False)

    @classmethod
    def read(cls, values):
        url = values.get("url", "")
        token = values.get("token", "")
        if not isinstance(url, str) or not isinstance(token, str):
            raise ValueError("中继地址和接入密钥须为文本")
        url, token = url.strip().rstrip("/"), token.strip()
        if url:
            try:
                parts = urlsplit(url)
                valid = (parts.scheme in {"http", "https"} and parts.hostname
                         and parts.username is None and parts.password is None
                         and parts.port != 0 and not parts.path and not parts.query and not parts.fragment
                         and not any(char.isspace() or ord(char) < 33 or char in "\\?#" for char in url))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("请输入中继根地址，例如 http://127.0.0.1:8766")
            if not token or not all(33 <= ord(char) <= 126 for char in token):
                raise ValueError("请输入中继提供的接入密钥")
        return cls(url, token if url else "")


@dataclass(frozen=True)
class RiskConfig:
    warning: float
    critical: float
    smoothing: float
    hold_seconds: float
    recovery_seconds: float

    @classmethod
    def read(cls, values):
        result = cls(**values)
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in vars(result).values()):
            raise ValueError("风险参数须为有限数值")
        if not (0 < result.warning < result.critical <= 1 and 0 < result.smoothing <= 1):
            raise ValueError("阈值须满足 0 < 警戒 < 严重 ≤ 1，平滑系数须在 (0, 1] 内")
        if not (0 <= result.hold_seconds <= 60 and 0 <= result.recovery_seconds <= 60):
            raise ValueError("风险确认和恢复时长须在 0–60 秒内")
        return result


_IDENTITY_FIELDS = ("device_id", "camera_id", "resident_id")


def data_root():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FallJEPA" / "Edge"


def instance_root(base: Path, name: str | None) -> Path:
    if name is None:
        return base.resolve()
    if not re.fullmatch(r"[\w-]{1,40}", name) or re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]", name, re.IGNORECASE):
        raise ValueError("实例名称须为 1–40 个字母、数字、汉字、连字符或下划线，且须可作为目录名")
    return (base / "instances" / name).resolve()


@contextmanager
def exclusive_profile(lock_path: Path):
    # The OS releases the byte lock when the instance exits, even after a crash.
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("这个 Edge 实例或配置已在使用，请选择其他实例名称") from None
        yield


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(payload, output, indent=2, ensure_ascii=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class Settings:
    def __init__(self, root: Path, path: Path | None = None, *, load=True, instance_name=None):
        self.root = root.resolve()
        self.path = (path or self.root / "config.json").resolve()
        self.instance_name = instance_name
        self._lock = RLock()
        with Path(__file__).with_name("config.example.json").open(encoding="utf-8") as template:
            self.values = json.load(template)
        existing = load and self.path.is_file()
        if path is not None and not existing and load:
            raise FileNotFoundError(self.path)
        if existing:
            supplied = json.loads(self.path.read_text(encoding="utf-8-sig"))
            for key, value in supplied.items():
                if isinstance(self.values.get(key), dict):
                    self.values[key].update(value)
                else:
                    self.values[key] = value
        elif load:
            for key in _IDENTITY_FIELDS:
                self.values[key] = str(uuid4())
        for key in _IDENTITY_FIELDS:
            self.values[key] = str(UUID(self.values[key]))
        self.source
        self.risk
        self.relay
        self._validate_mqtt(self.values["mqtt"])
        for key in ("sound_alert", "vision_enabled"):
            if type(self.values[key]) is not bool:
                raise ValueError(f"{key} 须为布尔值")
        if load and not existing:
            self.save()

    @property
    def source(self):
        spec = SourceConfig(**self.values["source"])
        if spec.type not in {"file", "rtsp", "webcam"} or not isinstance(spec.value, str):
            raise ValueError("不支持的视频源配置")
        return spec

    @property
    def risk(self):
        return RiskConfig.read(self.values["risk"])

    @property
    def relay(self):
        return RelayConfig.read(self.values["relay"])

    @property
    def model_dir(self):
        return self.resolve(self.values["model_dir"])

    @property
    def identity(self):
        snapshot = self.values
        return {"instance_name": self.instance_name, **{key: snapshot[key] for key in _IDENTITY_FIELDS}}

    @property
    def enrollment(self):
        return self.values.get("enrollment")

    def resolve(self, value):
        return (self.path.parent / value).resolve() if value else None

    def set_risk(self, changes):
        with self._lock:
            risk = RiskConfig.read({**vars(self.risk), **changes})
            self._replace(risk=vars(risk))
            return risk

    def set_preferences(self, risk: dict, sound_alert: bool):
        if type(sound_alert) is not bool:
            raise ValueError("本地提示音须为布尔值")
        with self._lock:
            result = RiskConfig.read({**vars(self.risk), **risk})
            self._replace(risk=vars(result), sound_alert=sound_alert)

    def set_appearance(self, *, dark=None, expanded=None):
        with self._lock:
            appearance = dict(self.values.get("appearance", {}))
            if dark is not None:
                appearance["dark"] = dark
            if expanded is not None:
                appearance["expanded"] = expanded
            self._replace(appearance=appearance)

    def display_name(self, operator):
        return self.values.get("display_names", {}).get(operator, operator)

    def rename_operator(self, operator, name):
        name = name.strip()
        if not name or len(name.encode("utf-16-le")) > 32:
            raise ValueError("显示名称必填，最多 16 个 UTF-16 字符单位。")
        with self._lock:
            names = {**self.values.get("display_names", {}), operator: name}
            self._replace(display_names=names)

    @property
    def room(self):
        record = self.values.get("room", {})
        if (record.get("camera_id"), record.get("resident_id")) != (
                self.values["camera_id"], self.values["resident_id"]):
            return {}
        return record.copy()

    def save_room(self, fields):
        record = {}
        for key, title, limit in (("name", "房间名称", 24), ("person", "住户姓名", 16),
                                  ("caregiver", "责任护理员", 16), ("note", "备注", 80)):
            value = fields.get(key, "").strip()
            if not value and key in {"name", "person"}:
                raise ValueError(f"请填写{title}。")
            if len(value.encode("utf-16-le")) > limit * 2:
                raise ValueError(f"{title}最多 {limit} 个 UTF-16 字符单位。")
            record[key] = value
        with self._lock:
            record.update(camera_id=self.values["camera_id"], resident_id=self.values["resident_id"])
            self._replace(room=record)

    @staticmethod
    def _validate_mqtt(values: dict):
        host = values["host"]
        if not isinstance(host, str) or any(char.isspace() for char in host) or any(char in host for char in "/\\@?#[]"):
            raise ValueError("Broker 主机请填写域名或 IP，端口单独填写")
        if ":" in host:
            from ipaddress import IPv6Address

            try:
                IPv6Address(host)
            except ValueError:
                raise ValueError("Broker 主机请填写域名或 IP，端口单独填写") from None
        if type(values["port"]) is not int or not 1 <= values["port"] <= 65535:
            raise ValueError("MQTT 端口须在 1–65535 范围内")
        if type(values["tls"]) is not bool:
            raise ValueError("MQTT TLS 开关须为布尔值")

    def set_mqtt(self, changes: dict):
        with self._lock:
            if set(changes) - self.values["mqtt"].keys():
                raise ValueError("存在未知的 MQTT 设置")
            mqtt = {**self.values["mqtt"], **changes}
            self._validate_mqtt(mqtt)
            self._replace(mqtt=mqtt)

    def set_relay(self, url, token):
        with self._lock:
            relay = RelayConfig.read({"url": url, "token": token})
            self._replace(relay=vars(relay))
            return relay

    def bind_enrollment(self, enrollment):
        with self._lock:
            if self.enrollment:
                raise ValueError("这个实例已登记，请打开新的 Edge 实例")
            self._replace(device_id=enrollment.device_id, enrollment={
                "enrollment_id": enrollment.enrollment_id,
                "organization_id": enrollment.organization_id,
                "name": enrollment.name,
                "cloud_base_url": enrollment.cloud_base_url,
            })

    def create_instance(self, root: Path) -> None:
        target = root / "config.json"
        with exclusive_profile(root / ".edge.lock"):
            if target.is_file():
                return
            with self._lock:
                values = deepcopy(self.values)
            values.update({key: str(uuid4()) for key in _IDENTITY_FIELDS})
            values.pop("enrollment", None)
            values.pop("display_names", None)
            values.pop("room", None)
            values["source"] = {"type": "file", "value": ""}
            values["mqtt"]["client_id"] = ""
            for key in ("ca_file", "cert_file", "key_file"):
                if values["mqtt"][key]:
                    values["mqtt"][key] = str(self.resolve(values["mqtt"][key]))
            if values["model_dir"]:
                values["model_dir"] = str(self.resolve(values["model_dir"]))
            write_json(target, values)

    def set_source(self, source):
        with self._lock:
            self._replace(source=vars(source))

    def _replace(self, **changes):
        updated = {**self.values, **changes}
        write_json(self.path, updated)
        self.values = updated

    def save(self):
        write_json(self.path, self.values)
