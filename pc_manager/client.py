"""Fall-JEPA PC Manager transport and session state.

The wire contract lives in common/contracts. The desktop views work with
its JSON records and keep the service's identifiers and UTC milliseconds.
"""

from __future__ import annotations

import json
import math
import os
import socket
import ssl
import threading
import time
from collections import OrderedDict, deque
from contextlib import suppress
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import websocket


API_PREFIX = "/api/v1"
WS_PATH = f"{API_PREFIX}/ws"
CLOUD_WS_PATH = f"{WS_PATH}/stream"
PROTOCOL_VERSION = "1.0"
CONNECT_TIMEOUT = 8.0
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_RESOURCE_IDS = {
    "devices": "device_id",
    "events": "event_id",
    "alarms": "alarm_id",
    "models": "model_id",
    "residents": "resident_id",
    "users": "user_id",
    "commands": "command_id",
    "deployments": "deployment_id",
    "alarm_rules": "rule_id",
}
_SNAPSHOT_RESOURCES = ("devices", "events", "alarms", "models", "residents", "users", "alarm_rules")
_OPTIONAL_RESOURCES = {"models", "residents", "users", "alarm_rules"}


def _endpoint(url, secure_scheme, local_scheme):
    parts = urlsplit(url.strip())
    if parts.scheme not in (secure_scheme, local_scheme) or not parts.hostname:
        raise ValueError(f"请输入完整的 {secure_scheme.upper()} 地址")
    if parts.scheme == local_scheme and parts.hostname not in _LOOPBACK:
        raise ValueError(f"远程连接须使用 {secure_scheme.upper()}")
    if parts.username is not None or parts.password is not None or parts.fragment:
        raise ValueError("连接地址中只能填写服务地址、端口和路径")
    # Reading the port also rejects malformed or out-of-range port values.
    _ = parts.port
    return parts


@dataclass(frozen=True)
class ConnectionConfig:
    base_url: str
    ws_url: str = ""
    timeout: float = CONNECT_TIMEOUT

    def __post_init__(self):
        if not isinstance(self.base_url, str) or not isinstance(self.ws_url, str):
            raise ValueError("连接地址必须为文本")
        base = _endpoint(self.base_url, "https", "http")
        if base.query:
            raise ValueError("REST 服务地址不能包含查询参数")
        if isinstance(self.timeout, bool) or not isinstance(self.timeout, (int, float)):
            raise ValueError("请求超时必须为秒数")
        if not math.isfinite(self.timeout) or not 0 < self.timeout <= 120:
            raise ValueError("请求超时必须在 0–120 秒范围内")
        base_path = base.path.rstrip("/")
        if base_path.endswith(API_PREFIX):
            base_path = base_path[:-len(API_PREFIX)]
        ws_scheme = "wss" if base.scheme == "https" else "ws"
        ws_path = WS_PATH if base.hostname in _LOOPBACK else CLOUD_WS_PATH
        ws_url = self.ws_url.strip() or urlunsplit(
            (ws_scheme, base.netloc, base_path + ws_path, "", "")
        )
        ws = _endpoint(ws_url, "wss", "ws")
        if base.scheme == "https" and ws.scheme != "wss":
            raise ValueError("HTTPS 云端须配合 WSS 实时连接")
        if ws.path.rstrip("/").endswith(CLOUD_WS_PATH):
            default_port = 443 if base.scheme == "https" else 80
            ws_origin = ("https" if ws.scheme == "wss" else "http", ws.hostname, ws.port or default_port)
            if ws_origin != (base.scheme, base.hostname, base.port or default_port):
                raise ValueError("云端告警 WebSocket 必须与 REST 同源")
            if "token" in dict(parse_qsl(ws.query, keep_blank_values=True)):
                raise ValueError("WebSocket 地址不能包含登录令牌")
        object.__setattr__(self, "base_url", urlunsplit((base.scheme, base.netloc, base_path, "", "")))
        object.__setattr__(self, "ws_url", ws.geturl())

    @property
    def cloud_stream(self):
        return urlsplit(self.ws_url).path.rstrip("/").endswith(CLOUD_WS_PATH)


def config_path() -> Path:
    root = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return root / "Fall-JEPA" / "PC Manager" / "connection.json"


def load_config(path: Path | str | None = None) -> ConnectionConfig | None:
    path = Path(path) if path is not None else config_path()
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream)
        return ConnectionConfig(**data)
    except FileNotFoundError:
        return None
    except (TypeError, ValueError) as exc:
        raise ValueError(f"连接配置无效（{path}）") from exc


def save_config(config: ConnectionConfig, path: Path | str | None = None):
    path = Path(path) if path is not None else config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(asdict(config), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class ApiError(RuntimeError):
    def __init__(self, status: int | None, code: str, message: str, trace_id: str = ""):
        self.status = status
        self.code = code
        self.message = message
        self.trace_id = trace_id
        detail = f"{message}（{status} · {code}）" if status else f"{message}（{code}）"
        if trace_id:
            detail += f"  Trace ID {trace_id}"
        super().__init__(detail)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _error(status, body, fallback):
    data = body if isinstance(body, dict) else {}
    trace_id = data.get("trace_id", "")
    nested = data.get("error")
    if isinstance(nested, dict):
        data = nested
    return ApiError(
        status,
        str(data.get("code") or f"HTTP_{status}"),
        str(data.get("message") or fallback),
        str(data.get("trace_id") or trace_id),
    )


class CloudClient:
    """Thread-safe auth and REST transport. Credentials are kept in memory."""

    def __init__(self, config: ConnectionConfig):
        self.config = config
        self._state_lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._session = 0
        self._access_token = ""
        self._refresh_token = ""
        self._expires_at = 0.0
        self._user = {}
        # 调试：设 FALLJEPA_PC_INSECURE_TLS=1 可跳过自签证书校验（仅联调用，勿用于发布）
        if os.getenv("FALLJEPA_PC_INSECURE_TLS") == "1":
            self._tls = ssl._create_unverified_context()
        else:
            self._tls = ssl.create_default_context()
        self._opener = build_opener(_NoRedirect, HTTPSHandler(context=self._tls))

    @property
    def user(self):
        with self._state_lock:
            return dict(self._user)

    def login(self, username: str, password: str) -> dict:
        if not username.strip() or not password:
            raise ApiError(None, "CREDENTIALS_REQUIRED", "请输入用户名和密码")
        with self._state_lock:
            self.logout()
            session = self._session
        data = self._request_json(
            "POST", f"{API_PREFIX}/auth/login", {"username": username.strip(), "password": password}
        )
        self._set_session(session, data)
        return self.user

    def logout(self):
        with self._state_lock:
            self._session += 1
            self._access_token = ""
            self._refresh_token = ""
            self._expires_at = 0.0
            self._user.clear()

    def revoke_session(self):
        if not self.config.cloud_stream or not self.user:
            return
        self._auth()
        with self._refresh_lock:
            with self._state_lock:
                token = self._access_token
                self.logout()
            if token:
                self._request_json("POST", f"{API_PREFIX}/auth/logout", token=token)

    def _set_session(self, session, data):
        access_token = data.get("access_token")
        refresh_token = data.get("refresh_token")
        expires_in = data.get("expires_in")
        user = data.get("user")
        if (
            not isinstance(access_token, str) or not access_token
            or not isinstance(refresh_token, str) or not refresh_token
            or type(expires_in) is not int or expires_in < 1
            or not isinstance(user, dict) or not user.get("user_id") or not user.get("role")
        ):
            raise ApiError(None, "INVALID_RESPONSE", "云端认证响应不符合接口契约")
        with self._state_lock:
            self._check_session(session)
            self._access_token = access_token
            self._refresh_token = refresh_token
            self._expires_at = time.monotonic() + expires_in
            self._user = dict(user)

    def _check_session(self, session):
        if session != self._session:
            raise ApiError(401, "SESSION_CHANGED", "登录会话已更换")

    def _refresh_access(self, session, previous_token, *, force=False):
        with self._refresh_lock:
            with self._state_lock:
                self._check_session(session)
                if self._access_token != previous_token:
                    if self._access_token:
                        return self._access_token
                    raise ApiError(401, "LOGIN_REQUIRED", "请登录后继续")
                if not force and time.monotonic() < self._expires_at:
                    return self._access_token
                refresh_token = self._refresh_token
            try:
                data = self._request_json(
                    "POST", f"{API_PREFIX}/auth/refresh", {"refresh_token": refresh_token}
                )
                self._set_session(session, data)
            except ApiError as exc:
                if exc.status in (401, 403):
                    with self._state_lock:
                        if session == self._session:
                            self.logout()
                raise
            with self._state_lock:
                self._check_session(session)
                return self._access_token

    def _auth(self):
        with self._state_lock:
            session = self._session
            token = self._access_token
            expires_at = self._expires_at
        if not token:
            raise ApiError(401, "LOGIN_REQUIRED", "请登录后继续")
        margin = 60 if self.config.cloud_stream else 0
        if time.monotonic() >= expires_at - margin:
            token = self._refresh_access(session, token, force=bool(margin))
        return session, token

    def _request_json(self, method, path, body=None, *, token=""):
        headers = {"Accept": "application/json", "X-Client-Type": "console-pc"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        encoded = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            try:
                encoded = json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
            except (ValueError, TypeError) as exc:
                raise ApiError(None, "INVALID_REQUEST", "提交的数据无法编码为 JSON") from exc
        request = Request(self.config.base_url + path, data=encoded, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=self.config.timeout) as response:
                status = response.status
                body_bytes = response.read()
        except HTTPError as exc:
            try:
                body_bytes = exc.read()
                error_body = json.loads(body_bytes)
            except (ValueError, OSError):
                error_body = None
            finally:
                exc.close()
            if isinstance(error_body, dict) and not error_body.get("trace_id"):
                error_body["trace_id"] = exc.headers.get("X-Trace-Id", "")
            raise _error(exc.code, error_body, str(exc.reason)) from exc
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise ApiError(None, "TIMEOUT", "云端请求超时") from exc
            if isinstance(exc.reason, ssl.SSLError):
                raise ApiError(None, "TLS_ERROR", "云端 TLS 验证失败") from exc
            raise ApiError(None, "CLOUD_UNREACHABLE", "无法连接云端服务") from exc
        except TimeoutError as exc:
            raise ApiError(None, "TIMEOUT", "云端请求超时") from exc
        except (OSError, HTTPException) as exc:
            raise ApiError(None, "CLOUD_UNREACHABLE", "云端连接已断开") from exc
        if status == 204:
            return {}
        try:
            data = json.loads(body_bytes)
        except ValueError as exc:
            raise ApiError(status, "INVALID_RESPONSE", "云端响应不是有效的 JSON") from exc
        if path == "/health" and isinstance(data, dict) and data.get("status"):
            return data
        if not isinstance(data, dict) or data.get("success") is not True or not isinstance(data.get("data"), dict):
            raise _error(status, data, "云端响应不符合接口契约")
        return data["data"]

    def _request(self, method, path, body=None):
        session, token = self._auth()
        try:
            result = self._request_json(method, API_PREFIX + path, body, token=token)
        except ApiError as exc:
            if exc.status != 401 or (self.config.cloud_stream and exc.code != "AUTH_TOKEN_EXPIRED"):
                raise
            # The 401 response means the protected operation was not authorized.
            # A timeout or a server error never triggers a retry of a write.
            token = self._refresh_access(session, token, force=True)
            try:
                result = self._request_json(method, API_PREFIX + path, body, token=token)
            except ApiError as retry_error:
                if retry_error.status == 401:
                    with self._state_lock:
                        if session == self._session:
                            self.logout()
                raise
        with self._state_lock:
            self._check_session(session)
        return result

    def _list(self, resource, id_field=None):
        page_size = 100
        page = 1
        records = {}
        id_field = id_field or _RESOURCE_IDS[resource]
        while True:
            query = urlencode({"page": page, "page_size": page_size})
            data = self._request("GET", f"/{resource.replace('_', '-')}?{query}")
            items = data.get("items")
            total = data.get("total")
            reported_page = data.get("page")
            reported_size = data.get("page_size")
            if (
                not isinstance(items, list) or type(total) is not int or total < 0
                or type(reported_page) is not int or reported_page != page
                or type(reported_size) is not int or not 1 <= reported_size <= 100
            ):
                raise ApiError(None, "INVALID_RESPONSE", "云端分页响应不符合接口契约")
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get(id_field), str) or not item[id_field]:
                    raise ApiError(None, "INVALID_RESPONSE", f"云端记录缺少 {id_field}")
                records[item[id_field]] = self._normalize(resource, item)
            if not items or page * reported_size >= total:
                return list(records.values())
            page_size, page = reported_size, page + 1

    @staticmethod
    def _entity_path(resource, identifier):
        return f"/{resource}/{quote(identifier, safe='')}"

    def _normalize(self, resource, record):
        if not self.config.cloud_stream:
            return record
        record = dict(record)
        if resource == "devices":
            stamp = record.get("last_seen_at")
            if isinstance(stamp, str):
                try:
                    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    if parsed.tzinfo is not None:
                        record["last_seen"] = int(parsed.timestamp() * 1000)
                except (ValueError, OverflowError, OSError):
                    pass
            if record.get("device_type") == "EDGE" and not record.get("cameras"):
                record["cameras"] = [{
                    "camera_id": record["device_id"],
                    "name": record.get("name"),
                    "room_name": record.get("room_name"),
                    "risk": record.get("risk"),
                    "risk_level": record.get("risk_level"),
                }]
        elif resource == "alarms":
            if "alarm_status" in record:
                record["status"] = record["alarm_status"]
            if "assignee_user_id" in record:
                record["handler_user_id"] = record["assignee_user_id"]
            if isinstance(record.get("actions"), list) and "timeline" not in record:
                record["timeline"] = record["actions"]
            if "updated_at" not in record:
                timestamps = [record.get(field) for field in ("created_at", "acknowledged_at",
                              "resolved_at", "escalated_at")]
                timestamps = [value for value in timestamps if type(value) is int]
                if timestamps:
                    record["updated_at"] = max(timestamps)
        elif resource == "events":
            if "video" in record:
                record["video_available"] = isinstance(record["video"], dict)
            if isinstance(record.get("risk_curve"), list):
                record["risk_curve"] = [
                    {**point, "inferred_at": point.get("at")} for point in record["risk_curve"]
                ]
        if isinstance(record.get("timeline"), list):
            record["timeline"] = [
                {**step, "created_at": step.get("occurred_at", step.get("created_at")),
                 "handler_user_id": step.get("actor_user_id", step.get("handler_user_id")),
                 "status": step.get("status") or step.get("action")}
                for step in record["timeline"]
            ]
        return record

    def devices(self):
        return self._list("devices")

    def device(self, device_id):
        return self._normalize("devices", self._request("GET", self._entity_path("devices", device_id)))

    def events(self):
        return self._list("events")

    def device_events(self, device_id, limit=10):
        """某设备最近事件（GET /events?device_id，双击可回放事件录像）。"""
        query = urlencode({"device_id": device_id, "page": 1, "page_size": int(limit)})
        data = self._request("GET", f"/events?{query}")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ApiError(None, "INVALID_RESPONSE", "云端事件响应不符合接口契约")
        return [self._normalize("events", item) for item in items if isinstance(item, dict)]

    def event(self, event_id):
        return self._normalize("events", self._request("GET", self._entity_path("events", event_id)))

    def alarms(self):
        return self._list("alarms")

    def alarm(self, alarm_id):
        return self._normalize("alarms", self._request("GET", self._entity_path("alarms", alarm_id)))

    def alarm_action(self, alarm_id, operation, **fields):
        if self.config.cloud_stream:
            if operation == "on_my_way":
                operation = "in_progress"
            if operation == "assign":
                assignee = fields.get("handler_user_id")
                fields = {"assignee_user_id": assignee} if assignee else {}
            elif operation == "defer":
                body = {"reason": fields.get("reason", "")}
                if fields.get("deferred_until") is not None:
                    body["deferred_until"] = fields["deferred_until"]
                fields = body
            elif operation not in ("acknowledge", "in_progress", "resolve", "resume"):
                raise ValueError("未知的告警操作")
            body = fields if operation in ("assign", "resolve", "defer") else None
            data = self._request("POST", f"{self._entity_path('alarms', alarm_id)}/{operation}", body)
            if not data.get("alarm_id"):
                return self.alarm(alarm_id)
            return self._normalize("alarms", data)
        if operation not in ("assign", "acknowledge", "resolve"):
            raise ValueError("未知的告警操作")
        return self._request("POST", f"{self._entity_path('alarms', alarm_id)}/{operation}", fields)

    def feedback(self, event_id, result, notes=""):
        return self._request(
            "POST", self._entity_path("events", event_id) + "/feedback",
            {"result": result, "notes": notes},
        )

    def device_command(self, device_id, command_type, parameters=None):
        return self._request(
            "POST", self._entity_path("devices", device_id) + "/commands",
            {"command_type": command_type, "parameters": parameters or {}},
        )

    def models(self):
        return self._list("models")

    def model_action(self, model_id, operation, device_ids=None):
        if operation not in ("deploy", "rollback"):
            raise ValueError("未知的模型操作")
        if not device_ids:
            raise ValueError("请选择至少一台设备")
        return self._request(
            "POST", f"{self._entity_path('models', model_id)}/{operation}",
            {"device_ids": list(dict.fromkeys(device_ids))},
        )

    def users(self):
        return self._list("users")

    def residents(self):
        return self._list("residents")

    def family_accounts(self, *, keyword=None, page=1, page_size=50):
        query = {"page": page, "page_size": page_size}
        if keyword:
            query["keyword"] = keyword
        return self._request("GET", f"/family/accounts?{urlencode(query)}")

    def create_family_account(self, payload):
        return self._request("POST", "/family/accounts", payload)

    def revoke_relationship(self, relationship_id, reason="管理端解绑"):
        return self._request(
            "POST", f"/family/relationships/{relationship_id}/revoke", {"reason": reason}
        )

    def device_risk_history(self, device_id, *, minutes=60, bucket_seconds=60):
        query = urlencode({"minutes": minutes, "bucket_seconds": bucket_seconds})
        return self._request("GET", f"/devices/{device_id}/risk-history?{query}")

    def device_status_history(self, device_id, *, minutes=60, bucket_seconds=60):
        query = urlencode({"minutes": minutes, "bucket_seconds": bucket_seconds})
        return self._request("GET", f"/devices/{device_id}/status-history?{query}")

    def create_device_command(self, device_id, command_type, parameters=None):
        body = {"command_type": command_type}
        if parameters:
            body["parameters"] = parameters
        return self._request("POST", f"/devices/{device_id}/commands", body)

    def device_commands(self, device_id, *, limit=20):
        return self._request("GET", f"/devices/{device_id}/commands?{urlencode({'limit': limit})}")

    def alarm_rules(self):
        return self._list("alarm_rules")

    def create_alarm_rule(self, payload):
        return self._normalize("alarm_rules", self._request("POST", "/alarm-rules", payload))

    def update_alarm_rule(self, rule_id, payload):
        return self._normalize(
            "alarm_rules",
            self._request("PATCH", self._entity_path("alarm-rules", rule_id), payload),
        )

    def audit_logs(self, *, result=None, page=1, page_size=100):
        query = {"page": page, "page_size": page_size}
        if result:
            query["result"] = result
        return self._request("GET", f"/audit-logs?{urlencode(query)}")

    def push_stats(self):
        return self._request("GET", "/push/stats")

    def get_notification_preferences(self):
        return self._request("GET", "/notification-preferences")

    def update_notification_preferences(self, payload):
        return self._request("PUT", "/notification-preferences", payload)

    def app_install_stats(self):
        return self._request("GET", "/app-installs/stats")

    def app_install_trend(self, *, days=7, platform=None):
        query = {"days": days}
        if platform:
            query["platform"] = platform
        return self._request("GET", f"/app-installs/trend?{urlencode(query)}")

    def app_releases(self, *, page=1, page_size=100):
        query = urlencode({"page": page, "page_size": page_size})
        return self._request("GET", f"/app-releases?{query}")

    def register_app_release(self, payload):
        return self._request("POST", "/app-releases", payload)

    def publish_app_release(self, release_id, payload):
        path = self._entity_path("app-releases", release_id) + "/publish"
        return self._request("POST", path, payload)

    def withdraw_app_release(self, release_id):
        path = self._entity_path("app-releases", release_id) + "/withdraw"
        return self._request("POST", path, {})

    def remind_app_release(self, release_id):
        path = self._entity_path("app-releases", release_id) + "/remind"
        return self._request("POST", path, {})

    @staticmethod
    def _check_enrollment_metadata(data):
        required_text = ("enrollment_id", "organization_id", "name")
        required_time = ("created_at", "expires_at")
        fields = {
            *required_text, *required_time, "target", "status", "role",
            "redeemed_at", "revoked_at", "device_id", "user_id",
        }
        if (
            not all(isinstance(data.get(key), str) and data[key] for key in required_text)
            or not all(type(data.get(key)) is int and data[key] >= 0 for key in required_time)
            or data.get("target") not in {"MOBILE", "EDGE"}
            or data.get("status") not in {"PENDING", "REDEEMED", "REVOKED", "EXPIRED"}
            or data.keys() - fields
        ):
            raise ApiError(None, "INVALID_RESPONSE", "云端接入记录不符合接口契约")
        return data

    def enrollments(self):
        return [self._check_enrollment_metadata(item) for item in self._list("enrollments", "enrollment_id")]

    def enrollment(self, enrollment_id):
        response = self._request("GET", self._entity_path("enrollments", enrollment_id))
        return self._check_enrollment_metadata(response)

    def create_enrollment(self, target, name, expires_in, role=None):
        request = {"target": target, "name": name, "expires_in": expires_in}
        if role is not None:
            request["role"] = role
        response = self._request("POST", "/enrollments", request)
        code = response.get("enrollment_code")
        metadata = {key: value for key, value in response.items() if key != "enrollment_code"}
        self._check_enrollment_metadata(metadata)
        if not isinstance(code, str) or not code:
            raise ApiError(None, "INVALID_RESPONSE", "云端未返回本次接入码，请刷新接入记录")
        return response

    def revoke_enrollment(self, enrollment_id):
        response = self._request("POST", self._entity_path("enrollments", enrollment_id) + "/revoke", {})
        return self._check_enrollment_metadata(response)

    def event_video(self, event_id):
        path = self._entity_path("events", event_id)
        if self.config.cloud_stream:
            data = self._request("POST", path + "/playback-url")
        else:
            data = self._request("GET", path + "/playback")
        try:
            if self.config.cloud_stream and isinstance(data.get("url"), str) and data["url"]:
                data = {**data, "url": urljoin(self.config.base_url + "/", data["url"])}
            parts = _endpoint(data.get("url", ""), "https", "http")
            cloud_host = urlsplit(self.config.base_url).hostname
            if parts.scheme == "http" and cloud_host not in _LOOPBACK:
                raise ValueError("远程事件视频须使用 HTTPS")
        except (ValueError, AttributeError) as exc:
            raise ApiError(None, "INVALID_PLAYBACK_URL", "云端返回的事件视频地址无效") from exc
        return data

    def live_session(self, device_id, camera_id, *, canceled=None):
        if self.config.cloud_stream:
            return self._mjpeg_session(device_id, camera_id, canceled)
        data = self._request("POST", "/live/sessions", {"device_id": device_id, "camera_id": camera_id})
        try:
            base = urlsplit(self.config.base_url)
            if data.get("stream_type") == "jpeg_snapshot":
                stream = _endpoint(data.get("stream_url", ""), "https", "http")
                base_port = base.port or (443 if base.scheme == "https" else 80)
                stream_port = stream.port or (443 if stream.scheme == "https" else 80)
                if (stream.scheme, stream.hostname, stream_port) != (base.scheme, base.hostname, base_port):
                    raise ValueError("Edge 视频地址必须来自当前连接的服务")
            elif data.get("stream_url"):
                stream = _endpoint(data["stream_url"], "https", "http")
                if stream.hostname not in _LOOPBACK or base.hostname not in _LOOPBACK:
                    raise ValueError("演示视频仅使用本地 Mock Cloud")
            else:
                signaling_url = data.get("signaling_url", "")
                if urlsplit(signaling_url).scheme in ("ws", "wss"):
                    signaling = _endpoint(signaling_url, "wss", "ws")
                else:
                    signaling = _endpoint(signaling_url, "https", "http")
                if not data.get("access_token") or (
                    base.hostname not in _LOOPBACK and signaling.scheme in ("http", "ws")
                ):
                    raise ValueError("实时视频信令配置无效")
        except (ValueError, AttributeError) as exc:
            raise ApiError(None, "INVALID_LIVE_SESSION", "云端返回的实时视频会话无效") from exc
        return data

    def _mjpeg_session(self, device_id, camera_id, canceled):
        body = {"camera_id": camera_id} if camera_id else {}
        ticket = self._request("POST", self._entity_path("devices", device_id) + "/live-sessions", body)
        session_id = ticket.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise ApiError(None, "INVALID_LIVE_SESSION", "云端未返回视频会话 ID")
        usable = False
        try:
            preview = ticket.get("preview_url")
            if not isinstance(preview, str) or not preview:
                raise ApiError(None, "INVALID_LIVE_SESSION", "云端未返回预览地址")
            url = urljoin(self.config.base_url + "/", preview)
            base = urlsplit(self.config.base_url)
            try:
                stream = _endpoint(url, "https", "http")
                default_port = 443 if base.scheme == "https" else 80
                if (stream.scheme, stream.hostname, stream.port or default_port) != (
                    base.scheme, base.hostname, base.port or default_port
                ):
                    raise ValueError("preview origin")
            except ValueError as exc:
                raise ApiError(None, "INVALID_LIVE_SESSION", "云端预览地址与当前服务不同源") from exc
            deadline = time.monotonic() + 20
            status = ticket
            while not (canceled and canceled.is_set()):
                stage = status.get("session_status") or status.get("status")
                if stage == "ACTIVE":
                    usable = True
                    return {**ticket, "stream_type": "mjpeg", "stream_url": url}
                if stage in {"FAILED", "ERROR", "ENDED", "EXPIRED", "CLOSED", "CANCELED", "CANCELLED"}:
                    raise ApiError(409, "VIDEO_SESSION_INACTIVE", f"实时会话已结束（{stage}）")
                if time.monotonic() >= deadline:
                    raise ApiError(None, "VIDEO_SESSION_TIMEOUT", "等待 Edge 视频会话就绪超时")
                if canceled:
                    if canceled.wait(1):
                        break
                else:
                    time.sleep(1)
                status = self._request("GET", self._entity_path("live-sessions", session_id))
            return {}
        finally:
            if not usable:
                with suppress(ApiError):
                    self.leave_live_session(session_id)

    def leave_live_session(self, session_id):
        return self._request("POST", self._entity_path("live-sessions", session_id) + "/leave", {})

    def device_live_sessions(self, device_id, limit=10):
        """设备近期预览会话（含按通道的录像地址）。"""
        return self._request(
            "GET", self._entity_path("devices", device_id) + f"/live-sessions?limit={int(limit)}"
        )

    def health(self):
        return self._request_json("GET", "/health")

    def ready(self):
        return self._request_json("GET", "/ready")

    def _connect_websocket(self):
        session, token = self._auth()
        for attempt in range(2):
            try:
                connection = websocket.create_connection(
                    self._websocket_url(token),
                    timeout=self.config.timeout,
                    header={} if self.config.cloud_stream else {"Authorization": f"Bearer {token}"},
                    sslopt={"context": self._tls},
                    redirect_limit=0,
                    suppress_origin=True,
                )
            except websocket.WebSocketBadStatusException as exc:
                if exc.status_code == 401 and not attempt:
                    token = self._refresh_access(session, token, force=True)
                    continue
                try:
                    body = json.loads(exc.resp_body or "")
                except (ValueError, TypeError):
                    body = None
                if exc.status_code == 401:
                    with self._state_lock:
                        if session == self._session:
                            self.logout()
                raise _error(exc.status_code, body, "实时连接鉴权或握手失败") from exc
            with self._state_lock:
                if session != self._session:
                    connection.shutdown()
                    self._check_session(session)
            return connection

    def _websocket_url(self, token):
        if not self.config.cloud_stream:
            return self.config.ws_url
        parts = urlsplit(self.config.ws_url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query.setdefault("types", "ALARM_CREATED,ALARM_UPDATED,ALARM_ESCALATED,COMMAND_CREATED,COMMAND_UPDATED,DEPLOYMENT_UPDATED")
        query["token"] = token
        return parts._replace(query=urlencode(query)).geturl()


def _milliseconds():
    return time.time_ns() // 1_000_000


def _new_diagnostics():
    return {
        "api": "IDLE",
        "websocket": "IDLE",
        "auth": "IDLE",
        "api_error": "",
        "websocket_error": "",
        "auth_error": "",
        "last_sync_at": None,
        "last_message_at": None,
        "protocol_version": PROTOCOL_VERSION,
        "limited_endpoints": {},
    }


class PcController:
    """REST snapshot and realtime state for a single signed-in desktop session."""

    def __init__(self, cloud: CloudClient, on_change=None):
        self.cloud = cloud
        self.on_change = on_change or (lambda: None)
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._generation = 0
        self._stop = None
        self._connection = None
        self._data = {resource: {} for resource in _RESOURCE_IDS}
        self._camera_risks = {}
        self._camera_history = {}
        self._sequence = 0
        self._model_catalog_sequence = 0
        self._revisions = {resource: {} for resource in _RESOURCE_IDS}
        self._message_ids = OrderedDict()
        self._diagnostics = _new_diagnostics()

    def _update_diagnostics(self, generation, *, stop=None, **fields):
        with self._lock:
            if generation != self._generation or (stop is not None and stop is not self._stop):
                return
            self._diagnostics.update(fields)
        self.on_change()

    def snapshot(self):
        with self._lock:
            data = {kind: list(records.values()) for kind, records in self._data.items()}
            data = deepcopy(data)
            histories = {key: deepcopy(list(items)) for key, items in self._camera_history.items()}
            latest = deepcopy(self._camera_risks)
            diagnostics = deepcopy(self._diagnostics)
            user = self.cloud.user
        risks = {}
        risk_history = {}
        camera_labels = {}
        for device in data["devices"]:
            for camera in device.get("cameras", []):
                camera_id = camera["camera_id"]
                camera_labels[camera_id] = {
                    "camera_name": camera.get("name"),
                    "room_name": camera.get("room_name"),
                    "resident_name": camera.get("resident_name"),
                }
                risk = latest.get(camera_id)
                if risk is None:
                    continue
                camera.update({field: risk[field] for field in ("risk", "risk_level", "inferred_at")})
                device_id = device["device_id"]
                if device_id not in risks or risk["inferred_at"] >= risks[device_id]["inferred_at"]:
                    risks[device_id] = risk
                    risk_history[device_id] = histories[camera_id]
        for entry in data["events"] + data["alarms"]:
            for key, value in camera_labels.get(entry.get("camera_id"), {}).items():
                if value:
                    entry.setdefault(key, value)
        return {
            **data, "risks": risks, "risk_history": risk_history,
            "camera_risks": latest, "camera_risk_history": histories,
            "diagnostics": diagnostics, "user": user,
        }

    def login(self, username, password):
        self.logout()
        with self._lock:
            generation = self._generation
        self._update_diagnostics(generation, api="CONNECTING", auth="CONNECTING")
        try:
            user = self.cloud.login(username, password)
        except ApiError as exc:
            self._api_failed(generation, exc)
            raise
        self._update_diagnostics(generation, api="ONLINE", auth="ONLINE")
        return user

    def logout(self):
        self.stop_live()
        with self._lock:
            self._generation += 1
            self.cloud.logout()
            for records in self._data.values():
                records.clear()
            for revisions in self._revisions.values():
                revisions.clear()
            self._camera_risks.clear()
            self._camera_history.clear()
            self._message_ids.clear()
            self._model_catalog_sequence = 0
            self._diagnostics = _new_diagnostics()
        self.on_change()

    def _api_failed(self, generation, error, *, stop=None):
        if error.status == 401:
            self._update_diagnostics(
                generation, stop=stop, api="ONLINE", auth="UNAUTHORIZED", auth_error=str(error), api_error="",
            )
        elif error.status == 503 or error.code in ("CLOUD_UNREACHABLE", "TIMEOUT", "TLS_ERROR"):
            self._update_diagnostics(
                generation, stop=stop, api="OFFLINE", api_error=str(error),
                auth="ONLINE" if self.cloud.user else "ERROR",
            )
        else:
            self._update_diagnostics(
                generation, stop=stop, api="ERROR", api_error=str(error),
                auth="ONLINE" if self.cloud.user else "ERROR",
            )

    def refresh(self):
        """Fetch current authorized lists without dropping newer realtime mutations."""
        with self._lock:
            generation = self._generation
        with self._refresh_lock:
            with self._lock:
                if self._generation != generation:
                    return
                sequence = self._sequence
            limited = {}
            try:
                for resource in _SNAPSHOT_RESOURCES:
                    try:
                        items = getattr(self.cloud, resource)()
                    except ApiError as exc:
                        if resource not in _OPTIONAL_RESOURCES or exc.status not in (403, 404):
                            raise
                        items = []
                        limited[resource] = str(exc)
                    self._reconcile(generation, sequence, resource, items)
            except ApiError as exc:
                self._api_failed(generation, exc)
                raise
            self._update_diagnostics(
                generation, api="ONLINE", api_error="", auth="ONLINE", auth_error="",
                last_sync_at=_milliseconds(), limited_endpoints=limited,
            )
        return self.snapshot()

    def _reconcile(self, generation, sequence, resource, items):
        id_field = _RESOURCE_IDS[resource]
        with self._lock:
            if generation != self._generation:
                return
            if resource == "models" and self._model_catalog_sequence > sequence:
                return
            records = self._data[resource]
            revisions = self._revisions[resource]
            incoming = {item[id_field]: item for item in items}
            for identifier in set(records) - incoming.keys():
                if revisions.get(identifier, 0) <= sequence:
                    del records[identifier]
                    revisions.pop(identifier, None)
            for identifier, record in incoming.items():
                if revisions.get(identifier, 0) <= sequence:
                    records[identifier] = record
                else:
                    records[identifier] = {**record, **records[identifier]}
            if resource == "devices":
                camera_ids = set()
                for device in records.values():
                    camera_ids.update(self._sync_camera_risks(device["device_id"], device.get("cameras", [])))
                for camera_id in (self._camera_risks.keys() | self._camera_history.keys()) - camera_ids:
                    self._camera_risks.pop(camera_id, None)
                    self._camera_history.pop(camera_id, None)

    def _sync_camera_risks(self, device_id, cameras):
        camera_ids = set()
        for camera in cameras:
            camera_id = camera["camera_id"]
            camera_ids.add(camera_id)
            if camera.get("risk") is not None and camera.get("inferred_at") is not None:
                self._record_risk(device_id, camera)
            elif "source_status" in camera and camera.get("risk") is None:
                self._camera_risks.pop(camera_id, None)
        return camera_ids

    def _record_risk(self, device_id, risk):
        camera_id = risk.get("camera_id")
        score = risk.get("risk")
        inferred_at = risk.get("inferred_at")
        if (
            not camera_id or type(score) not in (int, float) or not 0 <= score <= 1
            or type(inferred_at) is not int or inferred_at < 0
            or risk.get("risk_level") not in ("SAFE", "WARNING", "CRITICAL")
        ):
            return False
        previous = self._camera_risks.get(camera_id)
        if previous and previous["inferred_at"] >= inferred_at:
            return True
        point = {**risk, "device_id": device_id}
        self._camera_risks[camera_id] = point
        history = self._camera_history.setdefault(camera_id, deque(maxlen=180))
        history.append(point)
        return True

    def _merge_record(self, resource, record):
        identifier = record.get(_RESOURCE_IDS[resource])
        if not isinstance(identifier, str) or not identifier:
            raise ApiError(None, "INVALID_RESPONSE", f"云端记录缺少 {_RESOURCE_IDS[resource]}")
        records = self._data[resource]
        previous = records.get(identifier, {})
        if resource == "alarms":
            incoming_version = (record.get("updated_at", record["created_at"]), len(record.get("timeline", [])))
            previous_version = (previous.get("updated_at", previous.get("created_at", 0)), len(previous.get("timeline", [])))
            if incoming_version < previous_version:
                return
        if resource in ("commands", "deployments"):
            if record.get("status") == "PENDING" and previous.get("status") in ("SUCCESS", "SUCCEEDED", "FAILED"):
                return
        merged = {**previous, **record}
        if merged != previous:
            self._sequence += 1
            self._revisions[resource][identifier] = self._sequence
            records[identifier] = merged

    def _action(self, resource, operation, *args, **kwargs):
        with self._lock:
            generation = self._generation
        try:
            result = operation(*args, **kwargs)
            with self._lock:
                if generation == self._generation:
                    self._merge_record(resource, result)
        except ApiError as exc:
            self._api_failed(generation, exc)
            raise
        self._update_diagnostics(generation, api="ONLINE", api_error="")
        return result

    def alarm_action(self, alarm_id, operation, **fields):
        return self._action("alarms", self.cloud.alarm_action, alarm_id, operation, **fields)

    def feedback(self, event_id, result, notes=""):
        return self._action("events", self.cloud.feedback, event_id, result, notes)

    def device_command(self, device_id, command_type, parameters=None):
        return self._action("commands", self.cloud.device_command, device_id, command_type, parameters)

    def model_action(self, model_id, operation, device_ids=None):
        return self._action("deployments", self.cloud.model_action, model_id, operation, device_ids)

    def start_live(self):
        with self._lock:
            if self._stop is not None or not self.cloud.user:
                return
            self._stop = threading.Event()
            generation, stop = self._generation, self._stop
        threading.Thread(
            target=self._watch, args=(generation, stop), name="fall-jepa-websocket", daemon=True,
        ).start()

    def stop_live(self):
        with self._lock:
            if self._stop is None:
                return
            self._stop.set()
            self._stop = None
            connection, self._connection = self._connection, None
            generation = self._generation
        if connection is not None:
            with suppress(OSError, AttributeError):
                connection.abort()
        self._update_diagnostics(generation, websocket="IDLE", websocket_error="")

    def _watch(self, generation, stop):
        backoff = 1
        while not stop.is_set():
            with self._lock:
                if self._generation != generation or stop.is_set():
                    return
                previous_error = self._diagnostics["websocket_error"]
            self._update_diagnostics(generation, stop=stop, websocket="CONNECTING", websocket_error=previous_error)
            connection = None
            connected_at = 0.0
            try:
                connection = self.cloud._connect_websocket()
                with self._lock:
                    if stop.is_set() or generation != self._generation:
                        return
                    self._connection = connection
                connected_at = time.monotonic()
                self._update_diagnostics(generation, stop=stop, websocket="ONLINE", websocket_error="")
                # Subscribe first. Changes emitted during the fetch are queued on the socket.
                try:
                    self.refresh()
                except ApiError as exc:
                    if exc.status == 401:
                        raise
                connection.settimeout(1.0)
                self._receive(connection, generation, stop)
            except ApiError as exc:
                if stop.is_set():
                    break
                if exc.status in (401, 403):
                    self._update_diagnostics(
                        generation, stop=stop, websocket="UNAUTHORIZED", websocket_error=str(exc),
                        auth="UNAUTHORIZED" if exc.status == 401 else "ONLINE",
                        auth_error=str(exc) if exc.status == 401 else "",
                    )
                    break
                if exc.status == 503 or exc.code in ("TIMEOUT", "CLOUD_UNREACHABLE", "TLS_ERROR"):
                    self._api_failed(generation, exc, stop=stop)
                self._update_diagnostics(generation, stop=stop, websocket="OFFLINE", websocket_error=str(exc))
            except (OSError, websocket.WebSocketException) as exc:
                if not stop.is_set():
                    reason = "实时连接已断开"
                    if isinstance(exc, (TimeoutError, websocket.WebSocketTimeoutException)):
                        reason = "实时连接超时"
                    elif isinstance(exc, ssl.SSLError):
                        reason = "实时服务 TLS 验证失败"
                    self._update_diagnostics(generation, stop=stop, websocket="OFFLINE", websocket_error=reason)
            finally:
                if connection is not None:
                    with self._lock:
                        if self._connection is connection:
                            self._connection = None
                    connection.shutdown()
            if connected_at and time.monotonic() - connected_at > 15:
                backoff = 1
            if stop.wait(backoff):
                break
            backoff = min(backoff * 2, 15)
        with self._lock:
            if self._stop is stop:
                self._stop = None

    def _receive(self, connection, generation, stop):
        next_ping = time.monotonic() + 15
        ping_deadline = None
        while not stop.is_set():
            now = time.monotonic()
            if ping_deadline is not None and now >= ping_deadline:
                raise websocket.WebSocketTimeoutException()
            if now >= next_ping:
                connection.ping("fall-jepa-pc")
                next_ping = now + 15
                ping_deadline = now + 10
            try:
                opcode, raw = connection.recv_data(control_frame=True)
            except websocket.WebSocketTimeoutException:
                continue
            if opcode == websocket.ABNF.OPCODE_PONG:
                ping_deadline = None
            elif opcode == websocket.ABNF.OPCODE_CLOSE:
                if self.cloud.config.cloud_stream and len(raw) >= 2:
                    close_code = int.from_bytes(raw[:2], "big")
                    if close_code == 4403:
                        raise ApiError(403, "AUTH_FORBIDDEN", "云端拒绝实时连接")
                    if close_code == 4401:
                        raise ApiError(401, "AUTH_UNAUTHORIZED", "云端实时连接需要重新登录")
                raise websocket.WebSocketConnectionClosedException()
            elif opcode == websocket.ABNF.OPCODE_TEXT:
                try:
                    packet = json.loads(raw)
                    if self.cloud.config.cloud_stream:
                        changed = self._apply_cloud_message(generation, packet, stop)
                    else:
                        changed = self._apply_envelope(generation, packet, stop=stop)
                except (ValueError, TypeError, KeyError, ApiError):
                    self._update_diagnostics(
                        generation, stop=stop, websocket_error="忽略了一条不符合契约的实时消息",
                    )
                    continue
                if changed:
                    self.on_change()

    def _apply_cloud_message(self, generation, packet, stop):
        if not isinstance(packet, dict) or not isinstance(packet.get("data"), dict):
            raise ValueError("invalid cloud message")
        if packet.get("type") not in {"ALARM_CREATED", "ALARM_UPDATED", "ALARM_ESCALATED"}:
            return False
        alarm = self.cloud._normalize("alarms", packet["data"])
        if not isinstance(alarm.get("alarm_id"), str) or not alarm["alarm_id"]:
            raise ValueError("missing alarm id")
        if type(alarm.get("created_at")) is not int or not alarm.get("status"):
            alarm = self.cloud.alarm(alarm["alarm_id"])
        with self._lock:
            if generation != self._generation or stop is not self._stop or stop.is_set():
                return False
            self._merge_record("alarms", alarm)
            self._diagnostics.update(last_message_at=_milliseconds(), websocket_error="")
        return True

    def _apply_envelope(self, generation, envelope, *, stop=None):
        if not isinstance(envelope, dict) or envelope.get("protocol_version") != PROTOCOL_VERSION:
            raise ValueError("unexpected envelope protocol")
        message_id = envelope["message_id"]
        device_id = envelope["device_id"]
        published_at = envelope["published_at"]
        operation = envelope["message_type"]
        payload = envelope["payload"]
        if (
            not all(isinstance(value, str) and value for value in (message_id, device_id, envelope["trace_id"]))
            or not isinstance(payload, dict) or type(published_at) is not int or published_at < 0
        ):
            raise ValueError("invalid envelope fields")
        with self._lock:
            if (
                generation != self._generation or message_id in self._message_ids
                or (stop is not None and stop is not self._stop)
            ):
                return False
            self._apply_payload(operation, device_id, published_at, payload)
            self._message_ids[message_id] = None
            if len(self._message_ids) > 4096:
                self._message_ids.popitem(last=False)
            self._diagnostics.update(last_message_at=_milliseconds(), websocket_error="")
        return True

    def _apply_payload(self, operation, device_id, published_at, payload):
        if operation == "RISK_UPDATE":
            if not self._record_risk(device_id, payload):
                raise ValueError("invalid risk update")
            return
        if operation == "DEVICE_STATUS":
            current = self._data["devices"].get(device_id, {})
            if payload.get("device_status") not in ("ONLINE", "OFFLINE", "DEGRADED", "ERROR"):
                raise ValueError("invalid device status")
            last_seen = payload.get("last_seen")
            if last_seen is not None and (type(last_seen) is not int or last_seen < 0):
                raise ValueError("invalid device timestamp")
            if "last_seen" in current and (last_seen or published_at) < (current["last_seen"] or 0):
                return
            device = {**payload, "device_id": device_id}
            if "model_catalog" in device:
                catalog = device.pop("model_catalog")
                if not isinstance(catalog, list) or any(
                    not isinstance(model, dict) or not isinstance(model.get("model_id"), str)
                    or not model["model_id"] for model in catalog
                ):
                    raise ValueError("invalid model catalog")
                self._sequence += 1
                self._model_catalog_sequence = self._sequence
                self._data["models"] = {model["model_id"]: model for model in catalog}
            if "cameras" in device and any("source_status" in camera for camera in device["cameras"]):
                camera_ids = self._sync_camera_risks(device_id, device["cameras"])
                for camera_id in {camera["camera_id"] for camera in current.get("cameras", [])} - camera_ids:
                    self._camera_risks.pop(camera_id, None)
                    self._camera_history.pop(camera_id, None)
            self._merge_record("devices", device)
            return
        if operation == "EVENT_CREATED":
            self._merge_record("events", {**payload, "device_id": device_id})
            return
        if operation in ("ALARM_CREATED", "ALARM_UPDATED"):
            self._merge_record("alarms", payload)
            return
        if operation == "COMMAND_RESULT":
            self._merge_record("commands", payload)
            return
        if operation == "UPDATE_RESULT":
            self._merge_record("deployments", payload)
            return
        raise ValueError("unexpected envelope type")
