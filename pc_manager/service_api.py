"""Shared PC REST and WebSocket protocol for the real relay and the simulator."""

import asyncio
import json
import secrets
from time import time_ns
from uuid import uuid4

from aiohttp import web


API = "/api/v1"
SOCKET = f"{API}/ws"
ADMIN = {"SYSTEM_ADMIN", "ORGANIZATION_ADMIN"}
HANDLERS = ADMIN | {"CARE_STAFF", "FAMILY"}
RESULTS = {"CONFIRMED_FALL", "FALSE_ALARM", "NEAR_FALL", "NO_PERSON", "DEVICE_ERROR", "UNKNOWN"}
COMMANDS = {"UPDATE_CONFIG", "RESTART_INFERENCE", "PING"}


def now_ms():
    return time_ns() // 1_000_000


class ServiceError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def success(data, status=200, *, trace_id=None):
    return web.json_response({"success": True, "data": data, "trace_id": trace_id or str(uuid4())}, status=status)


def error_reply(exc):
    return web.json_response(
        {"code": exc.code, "message": str(exc), "trace_id": str(uuid4())}, status=exc.status,
    )


def invalid(message):
    return ServiceError(400, "INVALID_REQUEST", message)


async def object_body(request, *, required=(), allowed=()):
    if not request.can_read_body:
        if required:
            raise invalid("A JSON request body is required.")
        return {}
    if request.content_type != "application/json":
        raise invalid("Content-Type must be application/json.")
    try:
        value = await request.json()
    except (ValueError, UnicodeError) as exc:
        raise invalid("Malformed JSON request body.") from exc
    if not isinstance(value, dict) or not set(required) <= value.keys():
        raise invalid("Missing required request fields.")
    if value.keys() - (set(required) | set(allowed)):
        raise invalid("Unexpected request fields.")
    return value


def paginated(request, values):
    try:
        page = int(request.query.get("page", 1))
        page_size = int(request.query.get("page_size", 50))
    except ValueError as exc:
        raise invalid("page and page_size must be integers.") from exc
    if page < 1 or not 1 <= page_size <= 100:
        raise invalid("page must be positive and page_size must be between 1 and 100.")
    offset = (page - 1) * page_size
    values = list(values)
    return success({"items": values[offset:offset + page_size], "total": len(values),
                    "page": page, "page_size": page_size})


def lookup(records, identifier, entity):
    found = records.get(identifier) if isinstance(identifier, str) else None
    if found is None:
        raise ServiceError(404, f"{entity}_NOT_FOUND", f"{entity.title()} not found.")
    return found


def decision(body):
    result, notes = body["result"], body.get("notes", "")
    if not isinstance(result, str) or result not in RESULTS or not isinstance(notes, str) or len(notes) > 2000:
        raise invalid("Provide an allowed result and text notes of at most 2000 characters.")
    return {"result": result, "notes": notes}


def build_alarm(event, alarm_id):
    alarm = {
        key: event[key]
        for key in ("event_id", "device_id", "camera_id", "room_name", "resident_id",
                    "resident_name", "risk", "risk_level", "created_at")
    }
    initial = {"status": "NEW", "created_at": event["created_at"]}
    alarm.update(alarm_id=alarm_id, status="NEW", updated_at=event["created_at"], timeline=[initial])
    event.update(alarm_id=alarm_id, timeline=alarm["timeline"])
    return alarm


class ServiceState:
    def __init__(self):
        self.devices, self.residents, self.users, self.models = {}, {}, {}, {}
        self.events, self.alarms = {}, {}
        self.sockets = {}
        self.access, self.refresh, self.media = {}, {}, {}

    def visible_resource(self, user, collection, item):
        return True

    def can_receive(self, user, device_id):
        return True

    def save_history(self, event, alarm=None):
        pass

    def mint(self, user):
        timestamp = now_ms()
        for tokens in (self.access, self.refresh, self.media):
            for token in [entry for entry, (_, expires_at) in tokens.items() if expires_at <= timestamp]:
                tokens.pop(token)
        access = secrets.token_urlsafe(24)
        refresh = secrets.token_urlsafe(32)
        self.access[access] = (user, timestamp + 3_600_000)
        self.refresh[refresh] = (user, timestamp + 86_400_000)
        return {
            "access_token": access,
            "refresh_token": refresh,
            "expires_in": 3600,
            "user": {key: user[key] for key in ("user_id", "role", "display_name")},
        }

    def authenticate(self, request, roles=None):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        identity = self.access.get(token) if scheme.lower() == "bearer" else None
        if identity is None:
            raise ServiceError(401, "AUTH_UNAUTHENTICATED", "Sign in first.")
        user, expiration = identity
        if expiration <= now_ms():
            raise ServiceError(401, "AUTH_TOKEN_EXPIRED", "Access token expired.")
        if roles is not None and user["role"] not in roles:
            raise ServiceError(403, "AUTH_FORBIDDEN", "Your role cannot perform this action.")
        return user

    def resource(self, user, collection, identifier):
        entity_name = collection[:-1].upper()
        record = lookup(getattr(self, collection), identifier, entity_name)
        if not self.visible_resource(user, collection, record):
            raise ServiceError(404, f"{entity_name}_NOT_FOUND", f"{entity_name.title()} not found.")
        return record

    async def broadcast(self, message_type, device_id, payload, *, trace_id=None):
        packet = {
            "protocol_version": "1.0",
            "message_id": str(uuid4()),
            "message_type": message_type,
            "device_id": device_id,
            "trace_id": trace_id or str(uuid4()),
            "published_at": now_ms(),
            "payload": payload,
        }
        encoded = json.dumps(packet, ensure_ascii=False)
        for socket, user in list(self.sockets.items()):
            if socket.closed or not self.can_receive(user, device_id):
                continue
            try:
                await socket.send_str(encoded)
            except (ConnectionError, RuntimeError):
                self.sockets.pop(socket, None)

    async def close_sockets(self):
        await asyncio.gather(*(socket.close(code=1012, message=b"Service reconnect")
                               for socket in list(self.sockets)), return_exceptions=True)

    def advance_alarm(self, alarm, status, handler, *, stamp=None, **outcome):
        stamp = now_ms() if stamp is None else stamp
        action = {"status": status, "created_at": stamp, "handler_user_id": handler["user_id"]}
        if outcome.get("notes"):
            action["notes"] = outcome["notes"]
        alarm["timeline"].append(action)
        alarm.update(status=status, updated_at=stamp, handler_user_id=handler["user_id"], **outcome)
        if status == "ACKNOWLEDGED":
            alarm["acknowledged_at"] = stamp
        elif status == "RESOLVED":
            alarm["resolved_at"] = stamp
        if outcome:
            self.events[alarm["event_id"]].update(outcome)
        return alarm


STATE = web.AppKey("state", ServiceState)
routes = web.RouteTableDef()


@routes.get("/health")
@routes.get("/ready")
async def health(request):
    return success({"status": "ok"})


@routes.post(f"{API}/auth/refresh")
async def refresh(request):
    state = request.app[STATE]
    body = await object_body(request, required=("refresh_token",))
    token = body["refresh_token"]
    identity = state.refresh.pop(token, None) if isinstance(token, str) else None
    if identity is None or identity[1] <= now_ms():
        raise ServiceError(401, "AUTH_TOKEN_EXPIRED", "Refresh token expired or was already used.")
    return success(state.mint(identity[0]))


@routes.get(f"{API}/{{collection:devices|events|alarms|models|users|residents}}")
async def collection(request):
    state = request.app[STATE]
    name = request.match_info["collection"]
    user = state.authenticate(request)
    items = (item for item in getattr(state, name).values() if state.visible_resource(user, name, item))
    if name in {"events", "alarms"}:
        items = sorted(items, key=lambda item: item["created_at"], reverse=True)
    return paginated(request, items)


@routes.get(f"{API}/{{collection:devices|events|alarms}}/{{id}}")
async def detail(request):
    state = request.app[STATE]
    user = state.authenticate(request)
    name = request.match_info["collection"]
    return success(state.resource(user, name, request.match_info["id"]))


@routes.post(f"{API}/alarms/{{id}}/{{action:assign|acknowledge|resolve}}")
async def alarm_action(request):
    state = request.app[STATE]
    user = state.authenticate(request, HANDLERS)
    alarm = state.resource(user, "alarms", request.match_info["id"])
    action = request.match_info["action"]
    outcome = {}
    handler = user
    if action == "assign":
        body = await object_body(request, allowed=("action", "handler_user_id"))
        current = alarm["status"]
        if set(body) == {"action"} and body["action"] == "ON_MY_WAY":
            if current in {"ACKNOWLEDGED", "IN_PROGRESS"}:
                target, previous = "IN_PROGRESS", {"ACKNOWLEDGED"}
            else:
                target, previous = "ASSIGNED", {"NEW", "ASSIGNED"}
        elif set(body) == {"handler_user_id"} and user["role"] in ADMIN | {"CARE_STAFF"}:
            handler = state.resource(user, "users", body["handler_user_id"])
            if handler["role"] not in HANDLERS:
                raise invalid("An alarm handler must have an alarm-handling role.")
            target, previous = "ASSIGNED", {"NEW", "ASSIGNED"}
        else:
            raise invalid("Provide ON_MY_WAY or a handler_user_id you may assign.")
    elif action == "acknowledge":
        await object_body(request)
        target, previous = "ACKNOWLEDGED", {"NEW", "ASSIGNED"}
    else:
        body = await object_body(request, required=("result",), allowed=("notes",))
        outcome = decision(body)
        target, previous = "RESOLVED", {"ACKNOWLEDGED", "IN_PROGRESS"}
    current = alarm["status"]
    if current == target and all(alarm.get(key) == value for key, value in outcome.items()):
        if action != "assign" or alarm.get("handler_user_id") == handler["user_id"]:
            return success(alarm)
    if current not in previous:
        raise ServiceError(409, "ALARM_STATE_CONFLICT", f"The alarm is already {current}.")
    state.advance_alarm(alarm, target, handler, **outcome)
    state.save_history(state.events[alarm["event_id"]], alarm)
    trace_id = str(uuid4())
    response = success(alarm, trace_id=trace_id)
    await state.broadcast("ALARM_UPDATED", alarm["device_id"], alarm, trace_id=trace_id)
    return response


@routes.post(f"{API}/events/{{id}}/feedback")
async def feedback(request):
    state = request.app[STATE]
    user = state.authenticate(request, HANDLERS)
    event = state.resource(user, "events", request.match_info["id"])
    body = await object_body(request, required=("result",), allowed=("notes",))
    event.update(decision(body))
    state.save_history(event)
    return success(event)


@routes.get(SOCKET)
async def websocket(request):
    state = request.app[STATE]
    user = state.authenticate(request)
    socket = web.WebSocketResponse(heartbeat=15.0, timeout=1.0, max_msg_size=1024)
    await socket.prepare(request)
    state.sockets[socket] = user
    try:
        async for _ in socket:
            pass
    finally:
        state.sockets.pop(socket, None)
    return socket
