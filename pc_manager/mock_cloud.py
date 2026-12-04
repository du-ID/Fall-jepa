"""Mock REST, WebSocket and synthetic video service for PC and Mobile testing."""

import argparse
import asyncio
from concurrent.futures import Future
from contextlib import suppress
from hashlib import sha256
from ipaddress import IPv4Address
import json
from pathlib import Path
import secrets
from threading import Thread
from time import monotonic
from uuid import uuid4

from aiohttp import web

from .mock_data import (
    DEMO_ORGANIZATION_ID, DEMO_PASSWORD, ROOMS, SECOND_ORGANIZATION_ID, TEMPORARY_PASSWORD,
    TEMPORARY_USERNAME, USERS, build_devices, build_event, build_models, mock_id, now_ms,
)


from .service_api import (
    ADMIN, API, COMMANDS, SOCKET, STATE, ServiceError as MockError, ServiceState,
    build_alarm, error_reply, invalid, lookup, object_body, paginated,
    routes as shared_routes, success,
)


ENROLLMENT_TARGETS = {"MOBILE", "EDGE"}
MOBILE_ROLES = {"CARE_STAFF", "FAMILY", "VIEWER"}
MEDIA = Path(__file__).with_name("resources") / "mock_room.mp4"
EDGE_STATUS_FIELDS = ("device_status", "last_seen", "model_version", "fps", "cpu", "gpu", "memory", "edge_version")
EDGE_STALE_SECONDS = 18
SCENARIOS = (
    "normal", "401", "403", "404", "500", "timeout", "ws_disconnect",
    "video_unavailable", "cloud_offline", "new_alarm", "token_expired",
)
MOBILE_TEST_ROOM = 101
MOBILE_TEST_USERNAME = "caregiver"
MOBILE_TEST_ROUTES = {
    ("GET", "/health"), ("GET", "/ready"),
    ("POST", f"{API}/auth/login"), ("POST", f"{API}/auth/refresh"),
    ("GET", f"{API}/{{collection}}"), ("GET", f"{API}/{{collection}}/{{id}}"),
    ("POST", f"{API}/alarms/{{id}}/{{action}}"),
    ("GET", f"{API}/events/{{id}}/playback"), ("GET", SOCKET),
    ("GET", "/_mock/media/{token}.mp4"), ("HEAD", "/_mock/media/{token}.mp4"),
}


FAULTS = {
    "401": (401, "AUTH_UNAUTHENTICATED", "Mock authorization failure."),
    "403": (403, "AUTH_FORBIDDEN", "Mock permission denied."),
    "404": (404, "NOT_FOUND", "Mock resource missing."),
    "500": (500, "INTERNAL_ERROR", "Mock internal error."),
    "cloud_offline": (503, "CLOUD_UNAVAILABLE", "Mock Cloud is unavailable."),
}


def code_digest(code):
    return sha256(code.encode("ascii")).digest()


def account_organization(user):
    if user.get("username") == "orgadmin":
        return SECOND_ORGANIZATION_ID
    return DEMO_ORGANIZATION_ID


def scoped_to(user, organization_id):
    return user["role"] == "SYSTEM_ADMIN" or account_organization(user) == organization_id


class MockState(ServiceState):
    def __init__(self, *, fault_delay=12.0, mobile_test_password=None):
        super().__init__()
        self.scenario = "normal"
        self.fault_delay = fault_delay
        self.mobile_test_password = mobile_test_password
        self.devices, self.residents = build_devices()
        self.users = {record["user_id"]: record for record in USERS.values()}
        self.models = build_models()
        self.enrollments, self.enrollment_codes = {}, {}
        self.enrolled_device_owners, self.enrolled_user_owners = {}, {}
        self.edge_messages = None
        self.edge_last_seen = {}
        self.edge_commands = {}
        self.jobs = set()
        if mobile_test_password is not None:
            device_id = mock_id(f"device:{MOBILE_TEST_ROOM}")
            resident_id = mock_id(f"resident:{MOBILE_TEST_ROOM}")
            self.devices = {device_id: self.devices[device_id]}
            self.residents = {resident_id: self.residents[resident_id]}
            return
        for index, (room, minutes) in enumerate(((103, 2), (102, 12), (103, 35), (102, 63))):
            event = build_event(
                self.devices[mock_id(f"device:{room}")], now_ms() - minutes * 60_000,
                event_id=mock_id(f"event:{index}"), video=index != 3,
            )
            if index == 0:
                alarm = build_alarm(event, mock_id(f"alarm:{index}"))
                self.alarms[alarm["alarm_id"]] = alarm
            elif index == 1:
                alarm = build_alarm(event, mock_id(f"alarm:{index}"))
                self.alarms[alarm["alarm_id"]] = alarm
                self.advance_alarm(alarm, "ASSIGNED", self.users[mock_id("user:caregiver")],
                                   stamp=event["created_at"] + 15_000)
            elif index == 2:
                event["result"] = "NEAR_FALL"
            self.events[event["event_id"]] = event

    def can_receive(self, user, device_id):
        organization_id = self.enrolled_device_owners.get(device_id)
        return organization_id is None or scoped_to(user, organization_id)

    def visible_resource(self, user, collection, item):
        if collection in {"devices", "events", "alarms", "residents"}:
            organization_id = self.enrolled_device_owners.get(item["device_id"])
        elif collection == "users":
            organization_id = self.enrolled_user_owners.get(item["user_id"])
        else:
            organization_id = None
        return organization_id is None or scoped_to(user, organization_id)

    def stop_enrollment(self, record, status, *, stamp=None):
        digest = record.pop("_code_digest", None)
        if digest is not None:
            self.enrollment_codes.pop(digest, None)
        record["status"] = status
        if stamp is not None:
            record[f"{status.lower()}_at"] = stamp

    def refresh_enrollment(self, record, stamp):
        if record["status"] == "PENDING" and stamp >= record["expires_at"]:
            self.stop_enrollment(record, "EXPIRED")
        return {key: value for key, value in record.items() if key != "_code_digest"}

    def enrollment_for(self, user, identifier):
        record = lookup(self.enrollments, identifier, "ENROLLMENT")
        if not scoped_to(user, record["organization_id"]):
            raise MockError(404, "ENROLLMENT_NOT_FOUND", "Enrollment not found.")
        return record

    def signed_media(self, request):
        token = secrets.token_urlsafe(24)
        expires_at = now_ms() + 120_000
        self.media[token] = (MEDIA, expires_at)
        base = f"{request.scheme}://{request.host}"
        return f"{base}/_mock/media/{token}.mp4", expires_at

    @staticmethod
    def edge_channel(device, payload):
        camera_id, resident_id = payload["camera_id"], payload["resident_id"]
        for camera in device["cameras"]:
            if camera["camera_id"] == camera_id:
                break
        else:
            camera = {"camera_id": camera_id, "name": "Edge 视频源", "room_name": device["name"]}
            device["cameras"].append(camera)
        camera["resident_id"] = resident_id
        return camera

    async def ingest_edge(self, message):
        device_id = message["device_id"]
        if device_id not in self.enrolled_device_owners:
            return
        device = self.devices[device_id]
        kind, payload, trace_id = message["message_type"], message["payload"], message["trace_id"]
        if kind in {"HEARTBEAT", "DEVICE_STATUS", "TELEMETRY"}:
            self.edge_last_seen[device_id] = monotonic()
            snapshot = {key: payload[key] for key in EDGE_STATUS_FIELDS if key in payload}
            snapshot["last_seen"] = max(now_ms(), device.get("last_seen") or 0)
            changed = any(device.get(key) != value for key, value in snapshot.items())
            device.update(snapshot)
            if changed:
                await self.broadcast("DEVICE_STATUS", device_id, {**snapshot, "name": device["name"],
                                     "cameras": device["cameras"]}, trace_id=trace_id)
        elif kind == "RISK_UPDATE":
            camera = self.edge_channel(device, payload)
            if payload["inferred_at"] <= (camera.get("inferred_at") or -1):
                return
            camera.update({key: payload[key] for key in ("risk", "risk_level", "inferred_at")})
            await self.broadcast(kind, device_id, payload, trace_id=trace_id)
        elif kind == "EVENT_CREATED":
            event_id = payload["event_id"]
            if event_id in self.events:
                return
            camera = self.edge_channel(device, payload)
            event = {**payload, "device_id": device_id, "camera_name": camera["name"],
                     "room_name": camera["room_name"], "resident_name": camera.get("resident_name") or "",
                     "video_available": False}
            self.events[event_id] = event
            alarm = None
            if event["risk_level"] == "CRITICAL":
                alarm = build_alarm(event, str(uuid4()))
                self.alarms[alarm["alarm_id"]] = alarm
            await self.broadcast(kind, device_id, event, trace_id=trace_id)
            if alarm is not None:
                await self.broadcast("ALARM_CREATED", device_id, alarm, trace_id=trace_id)
        elif kind == "COMMAND_RESULT":
            expected = self.edge_commands.get(payload["command_id"])
            if (expected != (device_id, payload["command_type"], trace_id)
                    or payload["status"] not in {"SUCCEEDED", "FAILED"}):
                return
            self.edge_commands.pop(payload["command_id"])
            await self.broadcast(kind, device_id, payload, trace_id=trace_id)

    async def set_scenario(self, scenario):
        if scenario not in SCENARIOS:
            raise invalid("Unknown mock scenario.")
        if scenario == "ws_disconnect":
            await self.close_sockets()
        elif scenario == "token_expired":
            self.access.update({token: (user, 0) for token, (user, _) in self.access.items()})
            await self.close_sockets()
        elif scenario == "new_alarm":
            mobile_test = self.mobile_test_password is not None
            device_id = mock_id(f"device:{MOBILE_TEST_ROOM if mobile_test else 103}")
            trace_id = str(uuid4())
            event = build_event(
                self.devices[device_id], now_ms(), event_id=str(uuid4()),
                risk=0.96 if mobile_test else None,
                risk_level="CRITICAL" if mobile_test else None,
            )
            alarm = build_alarm(event, str(uuid4()))
            self.events[event["event_id"]] = event
            self.alarms[alarm["alarm_id"]] = alarm
            await self.broadcast("EVENT_CREATED", device_id, event, trace_id=trace_id)
            await self.broadcast("ALARM_CREATED", device_id, alarm, trace_id=trace_id)
        else:
            self.scenario = scenario
            if scenario == "cloud_offline":
                await self.close_sockets()

    def job(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)


@web.middleware
async def mock_responses(request, handler):
    mock = request.app[STATE]
    try:
        if mock.mobile_test_password is not None and request.remote != "127.0.0.1":
            resource = request.match_info.route.resource
            if resource is None or (request.method, resource.canonical) not in MOBILE_TEST_ROUTES:
                raise MockError(404, "NOT_FOUND", "Route not available for the Mobile Wi-Fi test.")
            if request.match_info.get("collection") in {"users", "models"}:
                raise MockError(404, "NOT_FOUND", "Collection not available for the Mobile Wi-Fi test.")
        if not request.path.startswith("/_mock/"):
            failure = FAULTS.get(mock.scenario)
            if failure:
                raise MockError(*failure)
            if mock.scenario == "timeout":
                await asyncio.sleep(mock.fault_delay)
        return await handler(request)
    except MockError as exc:
        return error_reply(exc)
    except web.HTTPException as exc:
        if exc.status == 404:
            return error_reply(MockError(404, "NOT_FOUND", "Route not found."))
        if exc.status == 405:
            reply = error_reply(MockError(405, "METHOD_NOT_ALLOWED", "Method not allowed."))
            reply.headers["Allow"] = exc.headers["Allow"]
            return reply
        raise


routes = web.RouteTableDef()


@routes.post(f"{API}/auth/login")
async def login(request):
    body = await object_body(request, required=("username", "password"))
    user = USERS.get(body["username"]) if isinstance(body["username"], str) else None
    expected = TEMPORARY_PASSWORD if body["username"] == TEMPORARY_USERNAME else DEMO_PASSWORD
    mobile_test_password = request.app[STATE].mobile_test_password
    if mobile_test_password is not None and request.remote != "127.0.0.1":
        expected = mobile_test_password
        if body["username"] != MOBILE_TEST_USERNAME:
            user = None
    if user is None or not isinstance(body["password"], str) or not secrets.compare_digest(
        body["password"].encode("utf-8", "surrogatepass"), expected.encode("utf-8"),
    ):
        raise MockError(401, "AUTH_INVALID_CREDENTIALS", "Check your username and password.")
    return success(request.app[STATE].mint(user))


@routes.get(f"{API}/enrollments")
async def enrollment_list(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    stamp = now_ms()
    records = (
        mock.refresh_enrollment(record, stamp)
        for record in reversed(mock.enrollments.values())
        if scoped_to(user, record["organization_id"])
    )
    return paginated(request, records)


@routes.post(f"{API}/enrollments")
async def enrollment_create(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    body = await object_body(request, required=("target", "name"), allowed=("role", "expires_in"))
    target, name = body["target"], body["name"]
    ttl = body.get("expires_in", 1800)
    if not isinstance(target, str) or target not in ENROLLMENT_TARGETS:
        raise invalid("target must be MOBILE or EDGE.")
    if not isinstance(name, str) or not 1 <= len(name) <= 100 or not name.strip():
        raise invalid("name must be non-empty and contain no more than 100 characters.")
    if type(ttl) is not int or not 60 <= ttl <= 86_400:
        raise invalid("expires_in must be an integer between 60 and 86400 seconds.")
    role = body.get("role", "FAMILY")
    if target == "MOBILE" and (not isinstance(role, str) or role not in MOBILE_ROLES):
        raise invalid("Mobile enrollment requires a supported role.")
    if target == "EDGE" and "role" in body:
        raise invalid("Edge enrollment cannot grant a Mobile role.")
    code = secrets.token_urlsafe(24)
    digest = code_digest(code)
    identifier, stamp = str(uuid4()), now_ms()
    record = {
        "enrollment_id": identifier,
        "organization_id": account_organization(user),
        "target": target,
        "name": name.strip(),
        "status": "PENDING",
        "created_at": stamp,
        "expires_at": stamp + ttl * 1000,
    }
    if target == "MOBILE":
        record["role"] = role
    mock.enrollments[identifier] = {**record, "_code_digest": digest}
    mock.enrollment_codes[digest] = identifier
    response = success({**record, "enrollment_code": code}, status=201)
    response.headers["Cache-Control"] = "no-store"
    return response


@routes.get(f"{API}/enrollments/{{id}}")
async def enrollment_detail(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    record = mock.enrollment_for(user, request.match_info["id"])
    return success(mock.refresh_enrollment(record, now_ms()))


@routes.post(f"{API}/enrollments/{{id}}/revoke")
async def enrollment_revoke(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    await object_body(request)
    record = mock.enrollment_for(user, request.match_info["id"])
    stamp = now_ms()
    mock.refresh_enrollment(record, stamp)
    if record["status"] == "PENDING":
        mock.stop_enrollment(record, "REVOKED", stamp=stamp)
    elif record["status"] != "REVOKED":
        raise MockError(409, "ENROLLMENT_STATE_CONFLICT", "Only pending enrollments can be revoked.")
    return success(mock.refresh_enrollment(record, stamp))


@routes.post(f"{API}/enrollments/redeem")
async def enrollment_redeem(request):
    mock = request.app[STATE]
    body = await object_body(request, required=("target", "enrollment_code"))
    target, code = body["target"], body["enrollment_code"]
    identifier = None
    if isinstance(code, str) and len(code) == 32 and code.isascii():
        identifier = mock.enrollment_codes.get(code_digest(code))
    record = mock.enrollments.get(identifier)
    stamp = now_ms()
    if record is not None:
        mock.refresh_enrollment(record, stamp)
    if record is None or record["status"] != "PENDING" or record["target"] != target:
        raise MockError(404, "ENROLLMENT_CODE_INVALID", "Enrollment code is invalid or no longer available.")
    # The Mock creates scoped identities. A real Cloud service provisions credentials separately.
    resource_id = str(uuid4())
    if target == "EDGE":
        mock.devices[resource_id] = {"device_id": resource_id, "name": record["name"],
                                     "device_status": "OFFLINE", "cameras": []}
        mock.enrolled_device_owners[resource_id] = record["organization_id"]
        record["device_id"] = resource_id
    else:
        mock.users[resource_id] = {"user_id": resource_id, "display_name": record["name"], "role": record["role"]}
        mock.enrolled_user_owners[resource_id] = record["organization_id"]
        record["user_id"] = resource_id
    mock.stop_enrollment(record, "REDEEMED", stamp=stamp)
    response = success(mock.refresh_enrollment(record, stamp))
    response.headers["Cache-Control"] = "no-store"
    return response


def check_media(mock):
    if mock.scenario == "video_unavailable" or not MEDIA.is_file():
        raise MockError(404, "VIDEO_UNAVAILABLE", "Synthetic video is unavailable.")


@routes.get(f"{API}/events/{{id}}/playback")
async def playback(request):
    mock = request.app[STATE]
    user = mock.authenticate(request)
    event = mock.resource(user, "events", request.match_info["id"])
    check_media(mock)
    if not event.get("video_available"):
        raise MockError(404, "VIDEO_UNAVAILABLE", "No recording is available for this event.")
    url, expires_at = mock.signed_media(request)
    return success({"url": url, "expires_at": expires_at})


@routes.post(f"{API}/live/sessions")
async def live(request):
    mock = request.app[STATE]
    user = mock.authenticate(request)
    body = await object_body(request, required=("device_id", "camera_id"))
    device = mock.resource(user, "devices", body["device_id"])
    if not any(camera["camera_id"] == body["camera_id"] for camera in device["cameras"]):
        raise MockError(404, "CAMERA_NOT_FOUND", "Camera not found on the selected device.")
    if device["device_status"] != "ONLINE":
        raise MockError(409, "DEVICE_OFFLINE", "The device is offline.")
    if device["device_id"] in mock.enrolled_device_owners:
        raise MockError(404, "VIDEO_UNAVAILABLE", "Live video for enrolled devices requires Cloud WebRTC signaling.")
    check_media(mock)
    url, expires_at = mock.signed_media(request)
    return success({"session_id": str(uuid4()), "expires_at": expires_at, "stream_url": url})


@routes.get(f"{API}/devices/{{device_id}}/live-sessions")
async def device_live_sessions(request):
    mock = request.app[STATE]
    mock.authenticate(request)
    return success({"items": [], "total": 0})


@routes.get("/_mock/media/{token}.mp4")
async def video_file(request):
    mock = request.app[STATE]
    check_media(mock)
    token = request.match_info["token"]
    grant = mock.media.get(token)
    if grant is None or grant[1] <= now_ms():
        raise MockError(404, "VIDEO_UNAVAILABLE", "The media URL expired or is invalid.")
    return web.FileResponse(grant[0], headers={"Cache-Control": "no-store", "Content-Type": "video/mp4"})


@routes.post(f"{API}/devices/{{id}}/commands")
async def device_command(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    device = mock.resource(user, "devices", request.match_info["id"])
    body = await object_body(request, required=("command_type", "parameters"))
    kind, parameters = body["command_type"], body["parameters"]
    if not isinstance(kind, str) or kind not in COMMANDS or not isinstance(parameters, dict):
        raise invalid("An allowed command_type and parameters object are required.")
    is_edge = device["device_id"] in mock.enrolled_device_owners
    if device["device_status"] != "ONLINE" and not (is_edge and device["device_status"] == "DEGRADED"):
        raise MockError(409, "DEVICE_OFFLINE", "The device is offline.")
    result = {"command_id": str(uuid4()), "command_type": kind, "device_id": device["device_id"],
              "status": "PENDING"}
    trace_id = str(uuid4())

    if is_edge:
        if mock.edge_messages is None or not mock.edge_messages.send_command(result, parameters, trace_id):
            raise MockError(503, "CLOUD_UNAVAILABLE", "The local MQTT bridge is unavailable.")
        mock.edge_commands[result["command_id"]] = (device["device_id"], kind, trace_id)
        return success(result, status=202, trace_id=trace_id)

    async def complete():
        await asyncio.sleep(0.5)
        await mock.broadcast("COMMAND_RESULT", device["device_id"], {**result, "status": "SUCCEEDED"},
                             trace_id=trace_id)

    mock.job(complete())
    return success(result, status=202, trace_id=trace_id)


@routes.post(f"{API}/models/{{id}}/{{action:deploy|rollback}}")
async def deployment(request):
    mock = request.app[STATE]
    user = mock.authenticate(request, ADMIN)
    model = lookup(mock.models, request.match_info["id"], "MODEL")
    body = await object_body(request, required=("device_ids",))
    device_ids = body["device_ids"]
    if not isinstance(device_ids, list) or not device_ids or any(not isinstance(item, str) for item in device_ids):
        raise invalid("device_ids must be a non-empty array of device IDs.")
    if len(device_ids) != len(set(device_ids)):
        raise invalid("device_ids must be unique.")
    devices = [mock.resource(user, "devices", entry) for entry in device_ids]
    if any(device["device_status"] != "ONLINE" for device in devices):
        raise MockError(409, "DEVICE_OFFLINE", "A target device is offline.")
    if any(device_id in mock.enrolled_device_owners for device_id in device_ids):
        raise MockError(503, "CLOUD_UNAVAILABLE", "Model artifact delivery for enrolled devices is not configured.")
    result = {"deployment_id": str(uuid4()), "model_id": model["model_id"], "device_ids": device_ids,
              "status": "PENDING"}
    trace_id = str(uuid4())

    async def complete():
        await asyncio.sleep(0.7)
        for device in devices:
            device["model_version"] = model["model_version"]
        for candidate in mock.models.values():
            candidate["deployed_devices"] = sum(
                device["model_version"] == candidate["model_version"] for device in mock.devices.values()
            )
        completed = {**result, "status": "SUCCEEDED"}
        for device_id in device_ids:
            await mock.broadcast("UPDATE_RESULT", device_id, completed, trace_id=trace_id)

    mock.job(complete())
    return success(result, status=202, trace_id=trace_id)


@routes.post("/_mock/scenario")
async def scenario(request):
    body = await object_body(request, required=("scenario",))
    value = body["scenario"]
    await request.app[STATE].set_scenario(value)
    return success({"scenario": value})


async def send_telemetry(mock):
    tick = 0
    while True:
        await asyncio.sleep(2.0)
        if mock.scenario in FAULTS or mock.scenario == "timeout":
            continue
        tick += 1
        for device in list(mock.devices.values()):
            device_id = device["device_id"]
            if device_id in mock.enrolled_device_owners:
                last_seen = mock.edge_last_seen.get(device_id)
                if device["device_status"] != "OFFLINE" and last_seen is not None and monotonic() - last_seen > EDGE_STALE_SECONDS:
                    device["device_status"] = "OFFLINE"
                    await mock.broadcast("DEVICE_STATUS", device_id, {
                        key: device[key] for key in EDGE_STATUS_FIELDS if key in device
                    })
                continue
            if not device["cameras"]:
                continue
            if device["device_status"] == "ONLINE":
                device["last_seen"] = now_ms()
                camera = device["cameras"][0]
                _, _, _, baseline = ROOMS[int(camera["room_name"].removeprefix("Room"))]
                camera.update(risk=round(baseline + (tick % 5 - 2) * .01, 2), inferred_at=now_ms())
                payload = {key: camera[key] for key in
                           ("camera_id", "resident_id", "risk", "risk_level", "inferred_at")}
                payload["model_version"] = device["model_version"]
                await mock.broadcast("RISK_UPDATE", device_id, payload)
            if tick == 1 or tick % 5 == 0:
                fields = {key: device[key] for key in
                          ("device_status", "last_seen", "model_version", "fps", "cpu", "gpu", "memory")
                          if key in device}
                await mock.broadcast("DEVICE_STATUS", device_id, fields)


async def mqtt_lifecycle(app, port, serve_broker):
    from .mock_mqtt import EdgeMqttBridge, dev_broker

    mock = app[STATE]
    broker = dev_broker(port) if serve_broker else None
    if broker:
        await broker.start()
    bridge = EdgeMqttBridge(mock, port)
    try:
        await bridge.start()
        mock.edge_messages = bridge
        yield
    finally:
        mock.edge_messages = None
        await bridge.close()
        if broker:
            await broker.shutdown()


async def telemetry_lifecycle(app):
    mock = app[STATE]
    telemetry = asyncio.create_task(send_telemetry(mock))
    yield
    telemetry.cancel()
    with suppress(asyncio.CancelledError):
        await telemetry
    jobs = list(mock.jobs)
    for job in jobs:
        job.cancel()
    await asyncio.gather(*jobs, return_exceptions=True)


async def shutdown(app):
    await app[STATE].close_sockets()


def create_app(*, fault_delay=12.0, mqtt_port=None, serve_broker=False, mobile_test_password=None):
    app = web.Application(middlewares=[mock_responses], client_max_size=64 * 1024)
    app[STATE] = MockState(fault_delay=fault_delay, mobile_test_password=mobile_test_password)
    app.add_routes(shared_routes)
    app.add_routes(routes)
    app.cleanup_ctx.append(telemetry_lifecycle)
    if mqtt_port is not None:
        app.cleanup_ctx.append(lambda application: mqtt_lifecycle(application, mqtt_port, serve_broker))
    app.on_shutdown.append(shutdown)
    return app


class MockServer:
    """Owns the development service and its asyncio thread."""

    def __init__(self, host, port, *, fault_delay, mqtt_port, serve_broker, mobile_test_host=None):
        self.host = host
        self.mobile_test_host = mobile_test_host
        self.mobile_test_password = secrets.token_urlsafe(12) if mobile_test_host is not None else None
        self.loop = asyncio.new_event_loop()
        self._started = Future()
        self.thread = Thread(target=self._serve, args=(port, fault_delay, mqtt_port, serve_broker),
                             name="Fall-JEPA mock", daemon=True)
        self.thread.start()
        self.port = self._started.result(timeout=10)
        self.base_url = f"http://{host}:{self.port}"
        self.ws_url = f"ws://{host}:{self.port}{SOCKET}"

    def _serve(self, port, fault_delay, mqtt_port, serve_broker):
        asyncio.set_event_loop(self.loop)
        try:
            self.app = create_app(fault_delay=fault_delay, mqtt_port=mqtt_port,
                                  serve_broker=serve_broker, mobile_test_password=self.mobile_test_password)
            self.runner = web.AppRunner(self.app, access_log=None, shutdown_timeout=1.0)
            self.loop.run_until_complete(self.runner.setup())
            listener = web.TCPSite(self.runner, self.host, port)
            self.loop.run_until_complete(listener.start())
            bound_port = self.runner.addresses[0][1]
            if self.mobile_test_host is not None:
                mobile_listener = web.TCPSite(self.runner, self.mobile_test_host, bound_port)
                self.loop.run_until_complete(mobile_listener.start())
            self._started.set_result(bound_port)
            self.loop.run_forever()
        except Exception as exc:
            if not self._started.done():
                self._started.set_exception(exc)
            else:
                raise
        finally:
            if hasattr(self, "runner"):
                self.loop.run_until_complete(self.runner.cleanup())
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.close()

    def set_scenario(self, scenario):
        coroutine = self.app[STATE].set_scenario(scenario)
        asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout=8)

    def close(self):
        if self.thread.is_alive() and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=8)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def start_mock(host="127.0.0.1", port=0, *, fault_delay=12.0, mqtt_port=None,
               serve_broker=False, mobile_test_host=None):
    if host != "127.0.0.1":
        raise ValueError("Mock Cloud binds only to IPv4 loopback 127.0.0.1.")
    if serve_broker and mqtt_port is None:
        raise ValueError("The development broker needs an MQTT port.")
    if mobile_test_host is not None:
        address = IPv4Address(mobile_test_host)
        if not address.is_private or address.is_loopback or address.is_link_local or address.is_reserved or address.is_unspecified:
            raise ValueError("Use the PC's private Wi-Fi IPv4 address for the Mobile test.")
        if mqtt_port is not None:
            raise ValueError("The single-room Mobile simulation uses local synthetic data.")
        mobile_test_host = str(address)
    return MockServer(host, port, fault_delay=fault_delay, mqtt_port=mqtt_port,
                      serve_broker=serve_broker, mobile_test_host=mobile_test_host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--scenario", default="normal", choices=SCENARIOS)
    parser.add_argument("--mqtt-port", type=int, help="Connect to a loopback MQTT broker on this port")
    parser.add_argument("--serve-broker", action="store_true", help="Start an anonymous MQTT broker on loopback")
    parser.add_argument("--mobile-test-host", type=IPv4Address, help="PC Wi-Fi IPv4 for a one-room Mobile test")
    args = parser.parse_args()
    if args.serve_broker and args.mqtt_port is None:
        parser.error("--serve-broker requires --mqtt-port")
    with start_mock(port=args.port, mqtt_port=args.mqtt_port, serve_broker=args.serve_broker,
                    mobile_test_host=args.mobile_test_host) as server:
        server.set_scenario(args.scenario)
        print(f"REST {server.base_url}\nWebSocket {server.ws_url}", flush=True)
        if server.mobile_test_host is not None:
            print(f"Mobile REST http://{server.mobile_test_host}:{server.port}\n"
                  f"Mobile WebSocket ws://{server.mobile_test_host}:{server.port}{SOCKET}\n"
                  f"Mobile username {MOBILE_TEST_USERNAME}\n"
                  f"Mobile password {server.mobile_test_password}", flush=True)
        try:
            while server.thread.is_alive():
                server.thread.join(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
