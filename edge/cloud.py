"""MQTT device transport and the optional OBS signed-upload adapter."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from queue import Empty, SimpleQueue
import ssl
from threading import Event, Thread
from time import time_ns
from typing import Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
import paho.mqtt.client as mqtt
from referencing import Registry, Resource


LOG = logging.getLogger(__name__)
TOPICS = {
    "HEARTBEAT": "heartbeat",
    "DEVICE_STATUS": "status",
    "TELEMETRY": "telemetry",
    "RISK_UPDATE": "risk",
    "EVENT_CREATED": "event",
    "COMMAND": "command",
    "COMMAND_RESULT": "command/result",
    "MODEL_UPDATE": "ota",
    "UPDATE_RESULT": "ota/result",
}
INBOUND = {"COMMAND", "MODEL_UPDATE"}
DURABLE = {"EVENT_CREATED", "COMMAND_RESULT", "UPDATE_RESULT"}
CONTRACTS = Path(__file__).resolve().parent.parent / "common" / "contracts"
SCHEMA_ORIGIN = "https://falljepa.local/contracts/"


# 各 message_type 允许的 payload 字段，必须与 common/sdk/python/falljepa_contracts/models.py 对齐
# （后端 pydantic 使用 extra="forbid"；字段名/集合不一致会被丢弃或 422）。
ALLOWED_PAYLOAD = {
    "HEARTBEAT": {"agent_version", "model_version", "uptime_s", "device_type", "platform"},
    "DEVICE_STATUS": {"device_status", "reason", "error_code", "reported_at"},
    "TELEMETRY": {"fps", "cpu_percent", "gpu_percent", "memory_percent", "disk_free_mb", "queue_depth", "agent_version", "model_version", "inferred_at"},
    "RISK_UPDATE": {"resident_id", "camera_id", "room_id", "risk", "risk_level", "model_version", "inferred_at"},
    "EVENT_CREATED": {"event_id", "resident_id", "camera_id", "room_id", "risk", "risk_level", "model_version", "created_at", "video_expected"},
    "COMMAND": {"command_id", "command_type", "parameters", "issued_at", "expires_at"},
    "MODEL_UPDATE": {"deployment_id", "model_id", "model_version", "artifact_url", "sha256", "size_bytes", "min_edge_version", "issued_at", "expires_at"},
    "COMMAND_RESULT": {"command_id", "result", "error_code", "message", "finished_at"},
    "UPDATE_RESULT": {"deployment_id", "model_version", "from_version", "result", "error_code", "message", "rolled_back", "finished_at"},
}
_ENVELOPE_KEYS = ("protocol_version", "message_id", "message_type", "device_id", "trace_id", "published_at", "payload")


def topic_for(message_type: str, device_id: str) -> str:
    return f"falljepa/v1/device/{device_id}/{TOPICS[message_type]}"


def validate_message(message: dict, topic: str | None = None) -> None:
    missing = [key for key in _ENVELOPE_KEYS if key not in message]
    if missing:
        raise ValidationError(f"envelope missing fields: {missing}")
    message_type = message["message_type"]
    allowed = ALLOWED_PAYLOAD.get(message_type)
    if allowed is None:
        raise ValidationError(f"unsupported message_type: {message_type}")
    extra = set(message["payload"]) - allowed
    if extra:
        raise ValidationError(f"payload for {message_type} has unexpected fields: {sorted(extra)}")
    if topic is not None and topic != topic_for(message_type, message["device_id"]):
        raise ValidationError("Message type or device does not match its MQTT topic")


def envelope(message_type: str, device_id: str, payload: dict, trace_id: str | None = None) -> dict:
    message = {
        "protocol_version": "1.0",
        "message_id": str(uuid4()),
        "message_type": message_type,
        "device_id": device_id,
        "trace_id": trace_id or str(uuid4()),
        "published_at": time_ns() // 1_000_000,
        "payload": dict(payload),
    }
    validate_message(message)
    return message


def _encode(message: dict) -> bytes:
    return json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def decode_message(data: bytes, topic: str) -> dict:
    def reject_constant(constant: str) -> None:
        raise ValueError(f"Invalid JSON constant {constant}")

    message = json.loads(data, parse_constant=reject_constant)
    validate_message(message, topic)
    return message


class Outbox(Protocol):
    def pending_messages(self, limit: int = 20) -> list[dict]: ...

    def acknowledge_message(self, message_id: str) -> None: ...


@dataclass(frozen=True)
class MqttConfig:
    device_id: str
    host: str = ""
    port: int = 8883
    tls: bool = True
    username: str = ""
    password: str = field(default="", repr=False)
    client_id: str = ""
    ca_file: str | None = None
    cert_file: str | None = None
    key_file: str | None = None


class CloudBridge:
    """Owns the MQTT connection and drains the durable outbox after broker PUBACK."""

    def __init__(
        self, config: MqttConfig, store: Outbox, on_command: Callable[[dict], None],
        on_status: Callable[[str], None],
    ) -> None:
        self.config = config
        self.store = store
        self.on_command = on_command
        self.on_status = on_status
        self._stop = Event()
        self._wake = Event()
        self._online = Event()
        self._acknowledgements: SimpleQueue[int] = SimpleQueue()
        self._client: mqtt.Client | None = None
        self._worker: Thread | None = None

    @property
    def connected(self) -> bool:
        return self._online.is_set()

    def start(self) -> None:
        if not self.config.host:
            self.on_status("disabled")
            return
        if self._client is not None:
            return
        settings = self.config
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=settings.client_id or settings.device_id,
            protocol=mqtt.MQTTv311,
        )
        if settings.username:
            client.username_pw_set(settings.username, settings.password)
        if settings.tls:
            context = ssl.create_default_context(cafile=settings.ca_file or None)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            if settings.cert_file:
                context.load_cert_chain(settings.cert_file, settings.key_file or None)
            client.tls_set_context(context)
        client.on_connect = self._on_connect
        client.on_connect_fail = self._on_connect_fail
        client.on_subscribe = self._on_subscribe
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_publish = self._on_publish
        client.max_queued_messages_set(1)
        client.reconnect_delay_set(min_delay=1, max_delay=15)
        self._stop.clear()
        self._acknowledgements = SimpleQueue()
        self._client = client
        self.on_status("connecting")
        client.connect_async(settings.host, settings.port, keepalive=20)
        client.loop_start()
        self._worker = Thread(target=self._drain, name="edge-mqtt-outbox", daemon=True)
        self._worker.start()

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            self.on_status("disconnected")
            LOG.warning("MQTT connection rejected: %s", reason_code)
            return
        topics = [(topic_for(kind, self.config.device_id), 1) for kind in sorted(INBOUND)]
        result, _ = client.subscribe(topics)
        if result != mqtt.MQTT_ERR_SUCCESS:
            self.on_status("disconnected")
            LOG.warning("MQTT subscribe could not start: %s", result)

    def _on_connect_fail(self, client, userdata) -> None:
        self.on_status("disconnected")

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties) -> None:
        if any(code.is_failure for code in reason_codes):
            self.on_status("disconnected")
            LOG.warning("MQTT broker rejected the device command or OTA subscription")
            return
        self._online.set()
        self._wake.set()
        self.on_status("connected")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        self._online.clear()
        self._wake.set()
        self.on_status("disconnected")

    def _on_publish(self, client, userdata, mid, reason_code, properties) -> None:
        if not reason_code.is_failure:
            self._acknowledgements.put(mid)
            self._wake.set()

    def _on_message(self, client, userdata, packet) -> None:
        if packet.retain or len(packet.payload) > 256 * 1024:
            return
        try:
            message = decode_message(packet.payload, packet.topic)
            if message["message_type"] in INBOUND and message["device_id"] == self.config.device_id:
                self.on_command(message)
        except (UnicodeError, ValueError, ValidationError) as error:
            LOG.warning("MQTT message rejected on %s (%s)", packet.topic, type(error).__name__)
        except Exception:
            LOG.exception("Device command callback failed")

    def send(self, message_type: str, payload: dict, trace_id: str | None = None) -> dict:
        if message_type in DURABLE or message_type in INBOUND:
            raise ValueError("This message type must use the durable outbox or the Cloud command path")
        message = envelope(message_type, self.config.device_id, payload, trace_id)
        client = self._client
        if client is not None and self.connected:
            client.publish(topic_for(message_type, self.config.device_id), _encode(message), qos=0)
        return message

    def wake(self) -> None:
        self._wake.set()

    def _drain(self) -> None:
        flight: tuple[str, int] | None = None
        acknowledged = False
        while not self._stop.is_set():
            self._wake.wait(1.0)
            self._wake.clear()
            if self._stop.is_set():
                break
            client = self._client
            try:
                while True:
                    try:
                        mid = self._acknowledgements.get_nowait()
                    except Empty:
                        break
                    if flight is not None and mid == flight[1]:
                        acknowledged = True
                if flight is not None:
                    if not acknowledged:
                        continue
                    self.store.acknowledge_message(flight[0])
                    flight = None
                    acknowledged = False
                    self._wake.set()
                if not self.connected or client is None:
                    continue
                batch = self.store.pending_messages(1)
                if batch:
                    message = batch[0]
                    validate_message(message)
                    if message["device_id"] != self.config.device_id or message["message_type"] not in DURABLE:
                        raise ValueError("Outbox entry has a different device or is not durable")
                    topic = topic_for(message["message_type"], self.config.device_id)
                    info = client.publish(topic, _encode(message), qos=1)
                    # Paho keeps QoS 1 in its own reconnect queue even if the socket just closed.
                    if info.rc in {mqtt.MQTT_ERR_SUCCESS, mqtt.MQTT_ERR_NO_CONN}:
                        flight = message["message_id"], info.mid
            except Exception as error:
                LOG.error("MQTT outbox retry pending (%s)", type(error).__name__)
                self._stop.wait(2)

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        client = self._client
        if client is not None:
            client.disconnect()
            client.loop_stop()
        if self._worker is not None:
            self._worker.join(timeout=3)
        self._client = None
        self._worker = None
        self._online.clear()


def _https_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password or parts.fragment:
        raise ValueError("A valid URL without embedded credentials is required")
    if parts.scheme == "https":
        return url
    # 本地/同机存储联调允许回环地址使用 http；其余必须 https
    if parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}:
        return url
    raise ValueError("A valid HTTPS URL (or loopback http) is required")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _trusted_context():
    ca_file = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE") or ""
    if not ca_file:
        return None
    context = ssl.create_default_context()
    try:
        context.load_verify_locations(cafile=ca_file)
    except (OSError, ssl.SSLError):
        LOG.warning("CA bundle %s is unusable", ca_file)
        return None
    return context


def _open_https(request: Request, timeout: int):
    context = _trusted_context()
    handlers = [_NoRedirect]
    if context is not None:
        handlers.append(HTTPSHandler(context=context))
    try:
        return build_opener(*handlers).open(request, timeout=timeout)
    except HTTPError as error:
        error.close()
        raise RuntimeError(f"{request.method} failed with HTTP {error.code}") from None
    except (URLError, OSError):
        raise RuntimeError(f"{request.method} connection failed") from None


def _post_json(endpoint: str, token: str, payload: dict, timeout: int, *, device_token: bool = False) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["X-Device-Token" if device_token else "Authorization"] = token if device_token else f"Bearer {token}"
    request = Request(_https_url(endpoint), _encode(payload), headers, method="POST")
    with _open_https(request, timeout) as response:
        data = json.loads(response.read(128 * 1024))
    if not isinstance(data, dict) or data.get("success") is not True:
        raise RuntimeError("Cloud rejected the media request")
    return data


@dataclass(frozen=True)
class UploadTarget:
    url: str = field(repr=False)
    recording_id: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class HttpsUploadTargetProvider:
    """向云端申请录像上传授权：device 令牌，返回预签名 URL 与 recording_id。"""

    base_url: str
    device_id: str
    token: str = field(default="", repr=False)
    timeout: int = 15

    def __call__(self, event_id: str, path: Path) -> UploadTarget:
        endpoint = self.base_url.rstrip("/") + f"/api/v1/events/{event_id}/recordings/upload-url"
        response = _post_json(endpoint, self.token, {
            "device_id": self.device_id, "content_type": "video/mp4", "size_bytes": path.stat().st_size,
        }, self.timeout, device_token=True)
        data = response.get("data")
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("upload_url"), str)
            or not data.get("recording_id")
        ):
            raise RuntimeError("Cloud did not return a signed upload target")
        return UploadTarget(_https_url(data["upload_url"]), str(data["recording_id"]), data.get("headers", {}))


@dataclass(frozen=True)
class HttpsUploadFinalizer:
    """对象上传完成后向云端 complete 回调（device 令牌）。"""

    base_url: str
    device_id: str
    token: str = field(default="", repr=False)
    timeout: int = 15

    def __call__(self, recording_id: str, size_bytes: int | None) -> None:
        endpoint = self.base_url.rstrip("/") + f"/api/v1/recordings/{recording_id}/complete"
        payload = {"device_id": self.device_id}
        if size_bytes is not None:
            payload["size_bytes"] = size_bytes
        _post_json(endpoint, self.token, payload, self.timeout, device_token=True)


@dataclass(frozen=True)
class ObsUploader:
    request_target: Callable[[str, Path], UploadTarget]
    timeout: int = 30

    def upload(self, event_id: str, path: Path) -> str:
        path = Path(path)
        target = self.request_target(event_id, path)
        if not isinstance(target.recording_id, str) or not target.recording_id.strip():
            raise ValueError("Signed upload response did not supply a recording id")
        if not isinstance(target.headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in target.headers.items()
        ):
            raise ValueError("Signed upload response has invalid HTTP headers")
        headers = {key.lower(): value for key, value in target.headers.items()}
        headers.setdefault("content-type", "video/mp4")
        with path.open("rb") as video:
            headers["content-length"] = str(path.stat().st_size)
            request = Request(_https_url(target.url), video, headers, method="PUT")
            with _open_https(request, self.timeout):
                return target.recording_id
