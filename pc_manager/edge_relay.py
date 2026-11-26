"""Local Cloud-compatible relay for actual Edge telemetry and media."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from concurrent.futures import Future
from contextlib import suppress
import ipaddress
import json
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Thread
from time import monotonic
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from aiohttp import web

from .service_api import (
    ADMIN, API, COMMANDS, SOCKET, STATE, ServiceError, ServiceState, build_alarm,
    error_reply, invalid, now_ms, object_body, routes as shared_routes, success,
)


DEVICE_TIMEOUT = 8
FRAME_TIMEOUT = 3
COMMAND_TIMEOUT = 45
JPEG_LIMIT = 2 * 1024 * 1024
CLIP_LIMIT = 256 * 1024 * 1024
OPERATOR = "operator"
RISK_LEVELS = {"SAFE", "WARNING", "CRITICAL"}
CLIP_STATES = {"recording", "saved", "partial", "failed", "interrupted"}
HEARTBEAT_KEYS = (
    "name", "camera_name", "room_name", "source_type", "source_status", "inference_status",
    "model_version", "fps", "cpu", "memory", "warning_threshold", "critical_threshold",
    "risk", "risk_level", "inferred_at",
)
EVENT_KEYS = ("resident_id", "camera_id", "model_version", "risk_level", "risk", "created_at", "clip_status")


def data_root():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FallJEPA" / "Edge Relay"


def _uuid(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise invalid("A valid UUID is required.") from exc


def _optional_text(value, field, limit=160):
    if value is not None and (not isinstance(value, str) or len(value) > limit):
        raise invalid(f"Invalid {field}.")
    return value


def _number(value, field, upper):
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= upper):
        raise invalid(f"Invalid {field}.")
    return value


def _timestamp(value):
    if type(value) is not int or value < 0 or value > 253402300799999:
        raise invalid("Invalid timestamp.")
    return value


def _member(value, options, field):
    if not isinstance(value, str) or value not in options:
        raise invalid(f"Invalid {field}.")
    return value


class RelayState(ServiceState):
    def __init__(self, directory, edge_token, operator_password):
        super().__init__()
        self.directory = directory
        self.clips = directory / "clips"
        self.clips.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "relay.sqlite3")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                kind TEXT NOT NULL, id TEXT NOT NULL, document TEXT NOT NULL,
                PRIMARY KEY (kind, id)
            )
        """)
        credentials = self.db.execute(
            "SELECT document FROM entries WHERE kind = 'config' AND id = 'operator'"
        ).fetchone()
        credentials = json.loads(credentials[0]) if credentials else {}
        self.edge_token = edge_token or credentials.get("edge_token") or secrets.token_urlsafe(32)
        self.operator_password = operator_password or credentials.get("password") or secrets.token_urlsafe(24)
        operator_id = credentials.get("operator_id") or str(uuid4())
        self.operator = {
            "user_id": operator_id, "username": OPERATOR, "role": "SYSTEM_ADMIN", "display_name": "本地值班员",
        }
        self.users[operator_id] = self.operator
        self._write(("config", "operator", {
            "edge_token": self.edge_token, "password": self.operator_password, "operator_id": operator_id,
        }))
        for kind, identifier, document in self.db.execute(
            "SELECT kind, id, document FROM entries WHERE kind IN ('devices','events','alarms')"
        ):
            value = json.loads(document)
            if kind == "devices":
                value["device_status"] = "OFFLINE"
                self.clear_live(value)
            elif kind == "events":
                value["video_available"] = self.clip_path(identifier).is_file()
            getattr(self, kind)[identifier] = value
        for alarm in self.alarms.values():
            self.events[alarm["event_id"]]["timeline"] = alarm["timeline"]
        self.frames = {}
        self.last_received = {}
        self.risk_history = defaultdict(lambda: deque(maxlen=240))
        self.commands = {}
        self.update_model_list()

    def _write(self, *entries):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO entries VALUES (?, ?, ?)", [
                (kind, identifier, json.dumps(data, ensure_ascii=False, allow_nan=False))
                for kind, identifier, data in entries
            ])

    def save_history(self, event, alarm=None):
        entries = [("events", event["event_id"], event)]
        if alarm is not None:
            entries.append(("alarms", alarm["alarm_id"], alarm))
        self._write(*entries)

    def device(self, identifier):
        device = self.devices.get(identifier)
        if device is None:
            raise ServiceError(409, "EDGE_HEARTBEAT_REQUIRED", "Send the Edge heartbeat first.")
        return device

    def clip_path(self, event_id):
        return self.clips / f"{event_id}.mp4"

    @staticmethod
    def clear_live(device):
        for camera in device["cameras"]:
            camera.update(source_status="offline", video_available=False, risk=None, risk_level=None, inferred_at=None)

    def current_frame(self, device_id, camera_id):
        frame = self.frames.get((device_id, camera_id))
        seen = self.last_received.get(device_id)
        if frame and seen is not None and monotonic() - seen < DEVICE_TIMEOUT and monotonic() - frame[0] < FRAME_TIMEOUT:
            return frame
        return None

    def update_model_list(self):
        versions = {}
        for device in self.devices.values():
            version = device.get("model_version")
            if version:
                versions[version] = versions.get(version, 0) + 1
        self.models = {
            str(identifier): {
                "model_id": str(identifier), "name": "Fall-JEPA", "model_version": version, "deployed_devices": count,
            }
            for version, count in versions.items()
            for identifier in (uuid5(NAMESPACE_URL, f"falljepa:observed-model:{version}"),)
        }

    def media_url(self, request, kind, scope):
        expires_at = now_ms() + 120_000
        token = secrets.token_urlsafe(24)
        self.media[token] = ((kind, scope), expires_at)
        return f"{request.scheme}://{request.host}/media/{kind}/{token}", expires_at

    def media_scope(self, request, kind):
        grant = self.media.get(request.match_info["token"])
        if not grant or grant[1] <= now_ms() or grant[0][0] != kind:
            raise ServiceError(404, "VIDEO_UNAVAILABLE", "The media URL expired or is invalid.")
        return grant[0][1]

    def pending_commands(self, device_id):
        return [
            {field: entry[field] for field in ("command_id", "command_type", "parameters", "trace_id")}
            for entry in self.commands.values()
            if entry["device_id"] == device_id and entry["status"] == "PENDING" and monotonic() < entry["deadline"]
        ]

    async def report_command(self, entry, status, message=None):
        entry["status"] = status
        payload = {key: entry[key] for key in ("command_id", "command_type", "device_id", "status")}
        if message:
            payload["message"] = message
        await self.broadcast("COMMAND_RESULT", entry["device_id"], payload, trace_id=entry["trace_id"])


routes = web.RouteTableDef()


@web.middleware
async def relay_requests(request, handler):
    try:
        if request.path.startswith("/api/edge/"):
            expected = "Bearer " + request.app[STATE].edge_token
            supplied = request.headers.get("Authorization", "")
            if not secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
                raise ServiceError(401, "EDGE_TOKEN_INVALID", "Edge relay token is missing or invalid.")
        else:
            peer = request.remote
            if not peer or not ipaddress.ip_address(peer).is_loopback:
                raise ServiceError(403, "AUTH_FORBIDDEN", "The operator API is local to the PC.")
        return await handler(request)
    except ServiceError as exc:
        return error_reply(exc)
    except web.HTTPException as exc:
        return error_reply(ServiceError(exc.status, "HTTP_ERROR", exc.reason))


@routes.post(f"{API}/auth/login")
async def login(request):
    state = request.app[STATE]
    body = await object_body(request, required=("username", "password"))
    password = body["password"]
    if (body["username"] != OPERATOR or not isinstance(password, str)
            or not secrets.compare_digest(password.encode("utf-8", "surrogatepass"), state.operator_password.encode("utf-8"))):
        raise ServiceError(401, "AUTH_INVALID_CREDENTIALS", "Check your username and password.")
    return success(state.mint(state.operator))


@routes.post("/api/edge/heartbeat")
async def heartbeat(request):
    state = request.app[STATE]
    body = await object_body(request, required=("device_id", "camera_id", "resident_id"),
                             allowed=HEARTBEAT_KEYS)
    device_id, camera_id, resident_id = (_uuid(body[key]) for key in ("device_id", "camera_id", "resident_id"))
    for key in ("name", "camera_name", "room_name", "source_type", "source_status", "inference_status", "model_version"):
        _optional_text(body.get(key), key)
    for key in ("cpu", "memory", "risk", "warning_threshold", "critical_threshold", "fps"):
        _number(body.get(key), key, 1000 if key == "fps" else 1)
    risk_level = body.get("risk_level")
    if risk_level is not None:
        _member(risk_level, RISK_LEVELS, "risk_level")
    inferred_at = body.get("inferred_at")
    if inferred_at is not None:
        _timestamp(inferred_at)
    stamp = now_ms()
    source = body.get("source_status")
    inference = body.get("inference_status")
    status = "DEGRADED"
    if source == "streaming" and inference == "ready":
        status = "ONLINE"
    elif source in {"error", "failed", "invalid_source", "source_error"} or inference == "error":
        status = "ERROR"
    name = body.get("name") or device_id
    state.last_received[device_id] = monotonic()
    frame_key = (device_id, camera_id)
    if source != "streaming":
        state.frames.pop(frame_key, None)
    valid_risk = status == "ONLINE" and risk_level is not None and inferred_at is not None and body.get("risk") is not None
    previous = state.devices.get(device_id, {})
    old_cameras = previous.get("cameras") or []
    for old_camera in old_cameras:
        if old_camera["camera_id"] != camera_id:
            state.frames.pop((device_id, old_camera["camera_id"]), None)
    camera = {
        "camera_id": camera_id, "resident_id": resident_id, "name": body.get("camera_name") or "Edge 视频源",
        "room_name": body.get("room_name") or name, "source_type": body.get("source_type"),
        "source_status": source, "video_available": state.current_frame(*frame_key) is not None,
        "risk": body["risk"] if valid_risk else None, "risk_level": risk_level if valid_risk else None,
        "inferred_at": inferred_at if valid_risk else None,
    }
    device = {
        "device_id": device_id, "name": name, "cameras": [camera], "device_status": status,
        "last_seen": stamp, "inference_status": inference, "model_version": body.get("model_version"),
        **{key: body.get(key) for key in ("fps", "cpu", "memory", "warning_threshold", "critical_threshold")},
    }
    state._write(("devices", device_id, device))
    state.devices[device_id] = device
    catalog_changed = not previous or previous.get("model_version") != device["model_version"]
    if catalog_changed:
        state.update_model_list()
    if valid_risk:
        history = state.risk_history[frame_key]
        if not history or history[-1]["inferred_at"] != inferred_at:
            history.append({"inferred_at": inferred_at, "risk": camera["risk"]})
    packet = {**device, "model_catalog": list(state.models.values())} if catalog_changed else device
    await state.broadcast("DEVICE_STATUS", device_id, packet)
    return success({"commands": state.pending_commands(device_id)})


@routes.post("/api/edge/frame")
async def frame_upload(request):
    state = request.app[STATE]
    device_id, camera_id = (_uuid(request.headers.get(name)) for name in ("X-Device-Id", "X-Camera-Id"))
    device = state.device(device_id)
    camera = next((camera for camera in device["cameras"] if camera["camera_id"] == camera_id), None)
    if camera is None or camera["source_status"] != "streaming":
        raise ServiceError(409, "EDGE_HEARTBEAT_REQUIRED", "Send a heartbeat for the streaming camera first.")
    try:
        captured_at = _timestamp(int(request.headers.get("X-Captured-At", "")))
    except ValueError as exc:
        raise invalid("Invalid frame capture time.") from exc
    if request.content_type != "image/jpeg":
        raise invalid("Expected an image/jpeg frame.")
    frame = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        frame.extend(chunk)
        if len(frame) > JPEG_LIMIT:
            raise web.HTTPRequestEntityTooLarge(max_size=JPEG_LIMIT, actual_size=len(frame))
    if not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
        raise invalid("Invalid JPEG frame.")
    if not any(camera["camera_id"] == camera_id and camera["source_status"] == "streaming"
               for camera in state.device(device_id)["cameras"]):
        raise ServiceError(409, "EDGE_HEARTBEAT_REQUIRED", "The source stopped while uploading the frame.")
    current = state.current_frame(device_id, camera_id)
    if current is None or captured_at > current[1]:
        state.frames[(device_id, camera_id)] = (monotonic(), captured_at, bytes(frame))
    return success({})


@routes.post("/api/edge/events")
async def event_upload(request):
    state = request.app[STATE]
    body = await object_body(request, required=("device_id", "event_id", *EVENT_KEYS), allowed=("sensor_summary",))
    device_id, event_id, camera_id, resident_id = (_uuid(body[key]) for key in ("device_id", "event_id", "camera_id", "resident_id"))
    device = state.device(device_id)
    _timestamp(body["created_at"])
    if _number(body["risk"], "risk", 1) is None:
        raise invalid("Event risk is required.")
    _member(body["risk_level"], RISK_LEVELS, "risk_level")
    _member(body["clip_status"], CLIP_STATES, "clip_status")
    _optional_text(body["model_version"], "model_version")
    current = state.events.get(event_id)
    alarm = None
    if current:
        if current["device_id"] != device_id or current["camera_id"] != camera_id:
            raise ServiceError(409, "EVENT_CONFLICT", "The event belongs to a different camera.")
        event = {**current, "clip_status": body["clip_status"]}
    else:
        camera = next((camera for camera in device["cameras"] if camera["camera_id"] == camera_id), {})
        event = {
            **{key: body[key] for key in EVENT_KEYS}, "event_id": event_id,
            "device_id": device_id, "camera_id": camera_id, "resident_id": resident_id,
            "camera_name": camera.get("name", "Edge 视频源"), "room_name": camera.get("room_name", device["name"]),
            "resident_name": "", "video_available": state.clip_path(event_id).is_file(),
            "risk_curve": [point for point in state.risk_history.get((device_id, camera_id), ())
                           if 0 <= body["created_at"] - point["inferred_at"] <= 60_000],
        }
        event["risk_curve"].append({"inferred_at": body["created_at"], "risk": body["risk"]})
        if event["risk_level"] == "CRITICAL":
            alarm = build_alarm(event, str(uuid4()))
    if event != current:
        state.save_history(event, alarm)
        state.events[event_id] = event
        if alarm:
            state.alarms[alarm["alarm_id"]] = alarm
        await state.broadcast("EVENT_CREATED", device_id, event)
        if alarm:
            await state.broadcast("ALARM_CREATED", device_id, alarm)
    return success({})


@routes.post("/api/edge/events/{id}/clip")
async def clip_upload(request):
    state = request.app[STATE]
    device_id = _uuid(request.headers.get("X-Device-Id"))
    event_id = _uuid(request.match_info["id"])
    event = state.events.get(event_id)
    if event is None or event["device_id"] != device_id:
        raise ServiceError(404, "EVENT_NOT_FOUND", "Send the event metadata before uploading its recording.")
    if request.content_type != "video/mp4":
        raise invalid("Expected a video/mp4 recording.")
    if event["video_available"] and state.clip_path(event_id).is_file():
        return success({})
    target = state.clip_path(event_id)
    temporary = target.with_suffix(f".{uuid4().hex}.part")
    size = 0
    signature = bytearray()
    try:
        with temporary.open("wb") as output:
            async for chunk in request.content.iter_chunked(128 * 1024):
                size += len(chunk)
                if size > CLIP_LIMIT:
                    raise web.HTTPRequestEntityTooLarge(max_size=CLIP_LIMIT, actual_size=size)
                if len(signature) < 12:
                    signature.extend(chunk[:12 - len(signature)])
                output.write(chunk)
        if signature[4:8] != b"ftyp" or size < 32:
            raise invalid("Invalid MP4 recording.")
        if state.events[event_id]["video_available"] and target.is_file():
            return success({})
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    event = {**state.events[event_id], "video_available": True}
    state.save_history(event)
    state.events[event_id] = event
    await state.broadcast("EVENT_CREATED", device_id, event)
    return success({})


@routes.post(f"{API}/live/sessions")
async def live_session(request):
    state = request.app[STATE]
    user = state.authenticate(request)
    body = await object_body(request, required=("device_id", "camera_id"))
    device_id, camera_id = (_uuid(body[key]) for key in ("device_id", "camera_id"))
    device = state.resource(user, "devices", device_id)
    if not any(camera["camera_id"] == camera_id for camera in device["cameras"]):
        raise ServiceError(404, "CAMERA_NOT_FOUND", "This camera isn't connected.")
    url, expires_at = state.media_url(request, "jpeg", (device_id, camera_id))
    return success({"session_id": str(uuid4()), "stream_type": "jpeg_snapshot", "stream_url": url,
                    "expires_at": expires_at})


@routes.get("/media/jpeg/{token}")
async def live_frame(request):
    state = request.app[STATE]
    frame = state.current_frame(*state.media_scope(request, "jpeg"))
    if not frame:
        raise ServiceError(503, "VIDEO_UNAVAILABLE", "No recent frame from Edge.")
    return web.Response(body=frame[2], content_type="image/jpeg", headers={
        "Cache-Control": "no-store", "X-Captured-At": str(frame[1]),
    })


@routes.get(f"{API}/events/{{id}}/playback")
async def playback(request):
    state = request.app[STATE]
    user = state.authenticate(request)
    event = state.resource(user, "events", request.match_info["id"])
    if not state.clip_path(event["event_id"]).is_file():
        raise ServiceError(404, "VIDEO_UNAVAILABLE", "The Edge recording is unavailable.")
    url, expires_at = state.media_url(request, "clip", event["event_id"])
    return success({"url": url, "expires_at": expires_at})


@routes.get("/media/clip/{token}")
async def event_clip(request):
    state = request.app[STATE]
    target = state.clip_path(state.media_scope(request, "clip"))
    return web.FileResponse(target, headers={"Cache-Control": "no-store", "Content-Type": "video/mp4"})


@routes.post(f"{API}/devices/{{id}}/commands")
async def send_command(request):
    state = request.app[STATE]
    user = state.authenticate(request, ADMIN)
    device = state.resource(user, "devices", request.match_info["id"])
    device_id = device["device_id"]
    body = await object_body(request, required=("command_type", "parameters"))
    command_type = _member(body["command_type"], COMMANDS, "command_type")
    if not isinstance(body["parameters"], dict):
        raise invalid("Expected a parameters object.")
    if monotonic() - state.last_received.get(device_id, -DEVICE_TIMEOUT) >= DEVICE_TIMEOUT:
        raise ServiceError(409, "DEVICE_OFFLINE", "The Edge heartbeat has expired.")
    command_id, trace_id = str(uuid4()), str(uuid4())
    result = {"command_id": command_id, "command_type": command_type, "device_id": device_id, "status": "PENDING"}
    state.commands[command_id] = {
        **result, "trace_id": trace_id, "parameters": body["parameters"], "deadline": monotonic() + COMMAND_TIMEOUT,
    }
    return success(result, status=202, trace_id=trace_id)


@routes.post("/api/edge/commands/{id}/result")
async def command_result(request):
    state = request.app[STATE]
    body = await object_body(request, required=("device_id", "status"), allowed=("message",))
    command = state.commands.get(_uuid(request.match_info["id"]))
    if command is None or command["device_id"] != _uuid(body["device_id"]):
        raise ServiceError(404, "COMMAND_NOT_FOUND", "Command is unknown or expired.")
    status = _member(body["status"], {"SUCCEEDED", "FAILED"}, "status")
    message = _optional_text(body.get("message"), "message", 300)
    if command["status"] == "PENDING":
        await state.report_command(command, status, message)
    return success({})


async def expire_state(state):
    while True:
        await asyncio.sleep(.5)
        now = monotonic()
        for device_id, device in tuple(state.devices.items()):
            expired = now - state.last_received.get(device_id, -DEVICE_TIMEOUT) >= DEVICE_TIMEOUT
            changed = False
            if expired and device["device_status"] != "OFFLINE":
                device["device_status"] = "OFFLINE"
                state.clear_live(device)
                changed = True
            for camera in device["cameras"]:
                key = (device_id, camera["camera_id"])
                frame = state.current_frame(*key)
                if frame is None:
                    state.frames.pop(key, None)
                has_frame = frame is not None
                if camera["video_available"] != has_frame:
                    camera["video_available"] = has_frame
                    changed = True
            if changed:
                await state.broadcast("DEVICE_STATUS", device_id, device)
        for command_id, command in tuple(state.commands.items()):
            if now >= command["deadline"] and command["status"] == "PENDING":
                await state.report_command(command, "FAILED", "等待 Edge 回执超时")
            if now >= command["deadline"] + 120:
                state.commands.pop(command_id, None)
        stamp = now_ms()
        for token, (_, expires_at) in tuple(state.media.items()):
            if stamp >= expires_at:
                state.media.pop(token, None)


async def lifecycle(app):
    state = app[STATE]
    task = asyncio.create_task(expire_state(state))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        state.db.close()


async def close_sockets(app):
    await app[STATE].close_sockets()


def _application(directory, edge_token, operator_password):
    app = web.Application(middlewares=[relay_requests], client_max_size=64 * 1024)
    app[STATE] = RelayState(directory, edge_token, operator_password)
    app.add_routes(shared_routes)
    app.add_routes(routes)
    app.cleanup_ctx.append(lifecycle)
    app.on_shutdown.append(close_sockets)
    return app


class EdgeRelay:
    """Own the real service and its asyncio thread."""

    def __init__(self, host, port, directory, edge_token, operator_password):
        self.host = host
        self.directory = directory
        # This TCP-only service does not need Windows' proactor transport, whose
        # shutdown callback can raise when a player closes a range request early.
        self.loop = asyncio.SelectorEventLoop()
        self._started = Future()
        self.thread = Thread(target=self._run, args=(port, edge_token, operator_password),
                             name="Fall-JEPA Edge relay", daemon=True)
        self.thread.start()
        self.port, self.edge_token, self.operator_password = self._started.result(timeout=10)
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.ws_url = f"ws://127.0.0.1:{self.port}{SOCKET}"

    async def _serve(self, port, edge_token, operator_password):
        app = _application(self.directory, edge_token, operator_password)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
        await runner.setup()
        try:
            listen = web.TCPSite(runner, self.host, port)
            await listen.start()
            port = runner.addresses[0][1]
            if self.host not in {"127.0.0.1", "0.0.0.0"}:
                await web.TCPSite(runner, "127.0.0.1", port).start()
            self._close_event = asyncio.Event()
            state = app[STATE]
            self._started.set_result((port, state.edge_token, state.operator_password))
            await self._close_event.wait()
        finally:
            await runner.cleanup()

    def _run(self, port, edge_token, operator_password):
        try:
            self.loop.run_until_complete(self._serve(port, edge_token, operator_password))
        except Exception as exc:
            if self._started.done():
                raise
            self._started.set_exception(exc)
        finally:
            self.loop.close()

    def close(self):
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self._close_event.set)
            self.thread.join(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def start_relay(host="127.0.0.1", port=8766, *, data_dir=None, edge_token=None, operator_password=None):
    host = str(ipaddress.IPv4Address(host))
    directory = Path(data_dir or data_root()).expanduser().resolve()
    return EdgeRelay(host, port, directory, edge_token, operator_password)
