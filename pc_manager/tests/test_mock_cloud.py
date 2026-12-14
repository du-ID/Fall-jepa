"""Exercise the PC demo's actual HTTP, WebSocket and media transport."""

import asyncio
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from aiohttp import ClientSession, ClientTimeout, WSMsgType, WSServerHandshakeError
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from pc_manager.mock_cloud import start_mock
from pc_manager.mock_data import DEMO_PASSWORD, TEMPORARY_PASSWORD, TEMPORARY_USERNAME, mock_id


CONTRACTS = Path(__file__).resolve().parents[2] / "common" / "contracts"
OPENAPI = CONTRACTS / "openapi" / "openapi.yaml"
ENVELOPE = CONTRACTS / "json-schema" / "envelope.schema.json"
ERRORS = CONTRACTS / "errors" / "error_codes.yaml"
API = "/api/v1"
ENROLLMENTS = f"{API}/enrollments"


def read_json(path):
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def pointer(*segments):
    return "/".join(str(segment).replace("~", "~0").replace("/", "~1") for segment in segments)


class MockCloudTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.openapi = read_json(OPENAPI)
        cls.errors = read_json(ERRORS)
        paths = [OPENAPI, ERRORS, CONTRACTS / "enums" / "enums.yaml"]
        paths.extend(ENVELOPE.parent.glob("*.schema.json"))
        cls.registry = Registry().with_resources(
            (path.as_uri(), Resource.from_contents(read_json(path), default_specification=DRAFT202012))
            for path in paths
        )

    async def asyncSetUp(self):
        self.mock = start_mock(fault_delay=0.8)
        self.addCleanup(self.mock.close)
        self.session = ClientSession(timeout=ClientTimeout(total=3))
        self.addAsyncCleanup(self.session.close)

    def validator(self, reference):
        return Draft202012Validator({"$ref": reference}, registry=self.registry, format_checker=FormatChecker())

    async def api(self, method, path, *, expected=200, token=None, body=None, query=None):
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        async with self.session.request(method, self.mock.base_url + path, headers=headers, json=body,
                                        params=query) as response:
            packet = await response.json()
            self.assertEqual(response.status, expected, packet)
        actual_path = next(
            item for item, methods in self.openapi["paths"].items()
            if method.lower() in methods and re.fullmatch(re.escape(item).replace(r"\{id\}", "[^/]+"), path)
        )
        operation = self.openapi["paths"][actual_path][method.lower()]
        if expected < 400 and "requestBody" in operation and body is not None:
            location = pointer("paths", actual_path, method.lower(), "requestBody", "content",
                               "application/json", "schema")
            self.validator(f"{OPENAPI.as_uri()}#/{location}").validate(body)
        declared = operation["responses"][str(expected)]
        if "$ref" in declared:
            location = declared["$ref"] + "/content/application~1json/schema"
        else:
            location = "#/" + pointer("paths", actual_path, method.lower(), "responses", expected,
                                      "content", "application/json", "schema")
        self.validator(OPENAPI.as_uri() + location).validate(packet)
        if expected >= 400:
            self.assertEqual(self.errors[packet["code"]]["http_status"], expected)
            return packet
        return packet["data"]

    async def authenticate(self, username="admin"):
        password = TEMPORARY_PASSWORD if username == TEMPORARY_USERNAME else DEMO_PASSWORD
        return await self.api("POST", f"{API}/auth/login", body={"username": username, "password": password})

    async def websocket(self, token):
        socket = await self.session.ws_connect(self.mock.ws_url, headers={"Authorization": f"Bearer {token}"})
        self.addAsyncCleanup(socket.close)
        return socket

    async def frame(self, socket, message_type, *, match=None):
        validate = self.validator(ENVELOPE.as_uri())

        async def ready():
            while True:
                packet = await socket.receive_json()
                validate.validate(packet)
                if packet["message_type"] == message_type and (match is None or match(packet)):
                    return packet

        return await asyncio.wait_for(ready(), timeout=4.0)

    async def test_inventory_dashboard_and_playback_transport(self):
        token = (await self.authenticate())["access_token"]
        for path in ("/health", "/ready"):
            self.assertEqual(await self.api("GET", path), {"status": "ok"})
        data = await self.api("GET", f"{API}/devices", token=token)
        rooms = {device["cameras"][0]["room_name"]: device for device in data["items"]}
        self.assertEqual({room: device["cameras"][0].get("risk_level", device["device_status"])
                          for room, device in rooms.items()}, {
            "Room101": "SAFE", "Room102": "WARNING", "Room103": "CRITICAL", "Room104": "OFFLINE",
        })
        page = await self.api("GET", f"{API}/devices", token=token, query={"page": 2, "page_size": 2})
        self.assertEqual((page["total"], len(page["items"])), (4, 2))
        for name, count in (("users", 6), ("residents", 4), ("models", 3), ("events", 4), ("alarms", 2)):
            self.assertEqual((await self.api("GET", f"{API}/{name}", token=token))["total"], count)
        device = rooms["Room101"]
        camera = device["cameras"][0]
        fetched = await self.api("GET", f"{API}/devices/{device['device_id']}", token=token)
        self.assertEqual(fetched["cameras"][0]["camera_id"], camera["camera_id"])
        ticket = await self.api("POST", f"{API}/live/sessions", token=token,
                                body={"device_id": device["device_id"], "camera_id": camera["camera_id"]})
        event_id = mock_id("event:0")
        event = await self.api("GET", f"{API}/events/{event_id}", token=token)
        self.assertTrue(event["risk_curve"] and event["timeline"])
        replay = await self.api("GET", f"{API}/events/{event_id}/playback", token=token)
        for url in (ticket["stream_url"], replay["url"]):
            async with self.session.get(url, headers={"Range": "bytes=0-31"}) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.content_type, "video/mp4")
                self.assertRegex(response.headers["Content-Range"], r"^bytes 0-31/\d+$")
                prefix = await response.read()
                self.assertEqual(prefix[4:8], b"ftyp")
        offline = rooms["Room104"]
        error = await self.api("POST", f"{API}/live/sessions", expected=409, token=token, body={
            "device_id": offline["device_id"], "camera_id": offline["cameras"][0]["camera_id"],
        })
        self.assertEqual(error["code"], "DEVICE_OFFLINE")
        unavailable = await self.api("GET", f"{API}/events/{mock_id('event:3')}/playback", expected=404,
                                     token=token)
        self.assertEqual(unavailable["code"], "VIDEO_UNAVAILABLE")

    async def test_realtime_alarm_handoff_acknowledge_resolve_feedback(self):
        admin = await self.authenticate()
        family = await self.authenticate("family")
        token = admin["access_token"]
        socket = await self.websocket(token)
        risk = await self.frame(socket, "RISK_UPDATE")
        self.assertIn(risk["payload"]["risk_level"], {"SAFE", "WARNING", "CRITICAL"})
        await self.frame(socket, "DEVICE_STATUS", match=lambda frame: frame["payload"]["device_status"] == "OFFLINE")
        await asyncio.to_thread(self.mock.set_scenario, "new_alarm")
        created = await self.frame(socket, "EVENT_CREATED")
        new = await self.frame(socket, "ALARM_CREATED")
        self.assertEqual(new["payload"]["event_id"], created["payload"]["event_id"])
        self.assertEqual(new["trace_id"], created["trace_id"])
        path = f"{API}/alarms/{new['payload']['alarm_id']}"
        self.assertEqual((await self.api("GET", path, token=token))["status"], "NEW")
        await self.api("POST", f"{path}/resolve", expected=409, token=token, body={"result": "NEAR_FALL"})
        assigned = await self.api("POST", f"{path}/assign", token=family["access_token"],
                                  body={"action": "ON_MY_WAY"})
        self.assertEqual((assigned["status"], assigned["handler_user_id"]), ("ASSIGNED", family["user"]["user_id"]))
        self.assertEqual((await self.frame(socket, "ALARM_UPDATED"))["payload"], assigned)
        ack = await self.api("POST", f"{path}/acknowledge", token=token, body={})
        self.assertEqual((await self.frame(socket, "ALARM_UPDATED"))["payload"], ack)
        self.assertEqual(ack["status"], "ACKNOWLEDGED")
        self.assertEqual(ack, await self.api("POST", f"{path}/acknowledge", token=token, body={}))
        on_my_way = {"action": "ON_MY_WAY"}
        progress = await self.api("POST", f"{path}/assign", token=token, body=on_my_way)
        self.assertEqual(progress["status"], "IN_PROGRESS")
        self.assertEqual((await self.frame(socket, "ALARM_UPDATED"))["payload"], progress)
        self.assertEqual(progress, await self.api("POST", f"{path}/assign", token=token, body=on_my_way))
        result = {"result": "CONFIRMED_FALL", "notes": "synthetic demo"}
        resolved = await self.api("POST", f"{path}/resolve", token=token, body=result)
        self.assertEqual((await self.frame(socket, "ALARM_UPDATED"))["payload"], resolved)
        self.assertEqual([step["status"] for step in resolved["timeline"]],
                         ["NEW", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "RESOLVED"])
        event_path = f"{API}/events/{created['payload']['event_id']}"
        event = await self.api("GET", event_path, token=token)
        self.assertEqual(event["result"], result["result"])
        event = await self.api("POST", f"{event_path}/feedback", token=token, body={"result": "NEAR_FALL"})
        self.assertEqual(event["result"], "NEAR_FALL")

    async def test_operator_permission_and_edge_request_completion(self):
        viewer = (await self.authenticate("viewer"))["access_token"]
        admin = (await self.authenticate())["access_token"]
        socket = await self.websocket(admin)
        alarm_id = mock_id("alarm:0")
        denied = await self.api("POST", f"{API}/alarms/{alarm_id}/acknowledge", expected=403, token=viewer, body={})
        self.assertEqual(denied["code"], "AUTH_FORBIDDEN")
        device = mock_id("device:101")
        command_path = f"{API}/devices/{device}/commands"
        command = {"command_type": "UPDATE_CONFIG", "parameters": {"debug": True}}
        await self.api("POST", command_path, expected=403, token=viewer, body=command)
        await self.api("POST", command_path, expected=400, token=admin, body={**command, "command_type": "UNKNOWN"})
        pending = await self.api("POST", command_path, expected=202, token=admin, body=command)
        self.assertEqual(pending["status"], "PENDING")
        self.assertEqual((await self.frame(socket, "COMMAND_RESULT"))["payload"], {**pending, "status": "SUCCEEDED"})
        for version, action in (("1.4.0", "deploy"), ("1.3.0", "rollback")):
            model = mock_id(f"model:{version}")
            pending = await self.api("POST", f"{API}/models/{model}/{action}", expected=202, token=admin,
                                     body={"device_ids": [device]})
            result = await self.frame(socket, "UPDATE_RESULT")
            self.assertEqual(result["payload"], {**pending, "status": "SUCCEEDED"})
            updated = await self.api("GET", f"{API}/devices/{device}", token=admin)
            self.assertEqual(updated["model_version"], version)

    async def test_faults_token_rotation_websocket_reconnect(self):
        auth = await self.authenticate()
        token = auth["access_token"]
        with self.assertRaises(WSServerHandshakeError) as denied:
            await self.websocket("wrong-token")
        self.assertEqual(denied.exception.status, 401)
        for scenario, status, path in (
            ("401", 401, f"{API}/devices"),
            ("403", 403, f"{API}/devices"),
            ("404", 404, f"{API}/devices/{mock_id('device:101')}"),
            ("500", 500, f"{API}/devices"),
            ("cloud_offline", 503, "/health"),
            ("video_unavailable", 404, f"{API}/events/{mock_id('event:0')}/playback"),
        ):
            with self.subTest(scenario=scenario):
                await asyncio.to_thread(self.mock.set_scenario, scenario)
                await self.api("GET", path, expected=status, token=token)
        await asyncio.to_thread(self.mock.set_scenario, "timeout")
        with self.assertRaises(asyncio.TimeoutError):
            await self.session.get(self.mock.base_url + "/health", timeout=ClientTimeout(total=0.1))
        await asyncio.to_thread(self.mock.set_scenario, "normal")
        socket = await self.websocket(token)
        disconnect = asyncio.to_thread(self.mock.set_scenario, "ws_disconnect")
        closed, _ = await asyncio.gather(socket.receive(), disconnect)
        self.assertEqual(closed.type, WSMsgType.CLOSE)
        socket = await self.websocket(token)
        expiry = asyncio.to_thread(self.mock.set_scenario, "token_expired")
        closed, _ = await asyncio.gather(socket.receive(), expiry)
        self.assertEqual(closed.type, WSMsgType.CLOSE)
        rejected = await self.api("GET", f"{API}/devices", expected=401, token=token)
        self.assertEqual(rejected["code"], "AUTH_TOKEN_EXPIRED")
        body = {"refresh_token": auth["refresh_token"]}
        refreshed = await self.api("POST", f"{API}/auth/refresh", body=body)
        self.assertNotEqual(refreshed["access_token"], token)
        await self.api("POST", f"{API}/auth/refresh", expected=401, body=body)
        socket = await self.websocket(refreshed["access_token"])
        await self.frame(socket, "RISK_UPDATE")

    async def test_institutional_enrollment_redemption_and_role_boundaries(self):
        session = await self.authenticate(TEMPORARY_USERNAME)
        self.assertEqual(session["user"]["role"], "ORGANIZATION_ADMIN")
        token = session["access_token"]
        other = (await self.authenticate("orgadmin"))["access_token"]
        viewer = (await self.authenticate("viewer"))["access_token"]
        admin = (await self.authenticate())["access_token"]
        await self.api("POST", f"{API}/auth/login", expected=401,
                       body={"username": TEMPORARY_USERNAME, "password": DEMO_PASSWORD})
        await self.api("GET", ENROLLMENTS, expected=401)
        await self.api("GET", ENROLLMENTS, expected=403, token=viewer)
        body = {"target": "MOBILE", "name": "护理团队 2", "expires_in": 120, "role": "CARE_STAFF"}
        await self.api("POST", ENROLLMENTS, expected=403, token=viewer, body=body)
        for change in ({"organization_id": session["user"]["user_id"]}, {"name": " "},
                       {"expires_in": True}, {"role": "SYSTEM_ADMIN"}, {"target": "EDGE"}):
            await self.api("POST", ENROLLMENTS, expected=400, token=token, body={**body, **change})
        invite = await self.api("POST", ENROLLMENTS, expected=201, token=token, body=body)
        self.assertEqual((invite["status"], invite["role"]), ("PENDING", "CARE_STAFF"))
        self.assertEqual(invite["expires_at"] - invite["created_at"], 120_000)
        invite_id = invite["enrollment_id"]
        detail = f"{ENROLLMENTS}/{invite_id}"
        code = invite["enrollment_code"]
        self.assertNotIn("enrollment_code", await self.api("GET", detail, token=token))
        self.assertNotIn("enrollment_code", (await self.api("GET", ENROLLMENTS, token=token))["items"][0])
        self.assertEqual((await self.api("GET", ENROLLMENTS, token=other))["total"], 0)
        self.assertEqual((await self.api("GET", ENROLLMENTS, token=admin))["total"], 1)
        await self.api("GET", detail, expected=404, token=other)
        await self.api("POST", f"{detail}/revoke", expected=404, token=other, body={})
        unusable = await self.api("POST", f"{ENROLLMENTS}/redeem", expected=404,
                                  body={"target": "EDGE", "enrollment_code": code})
        self.assertEqual(unusable["code"], "ENROLLMENT_CODE_INVALID")
        redeem_body = {"target": "MOBILE", "enrollment_code": code}
        outcome = await asyncio.gather(*(
            self.session.post(self.mock.base_url + f"{ENROLLMENTS}/redeem", json=redeem_body)
            for _ in range(2)
        ))
        self.assertEqual(sorted(response.status for response in outcome), [200, 404])
        for response in outcome:
            async with response:
                packet = await response.json()
                if response.status == 200:
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    redeemed = packet["data"]
                    self.assertEqual(redeemed["status"], "REDEEMED")
                    self.assertNotIn("enrollment_code", redeemed)
                    self.assertNotIn("device_id", redeemed)
                else:
                    self.assertEqual((packet["code"], packet["message"]),
                                     (unusable["code"], unusable["message"]))
        self.assertEqual(await self.api("GET", detail, token=token), redeemed)
        # Signing in again changes the bearer token, while the Cloud keeps the same institution and enrollment.
        renewed = (await self.authenticate(TEMPORARY_USERNAME))["access_token"]
        self.assertNotEqual(token, renewed)
        self.assertEqual(await self.api("GET", detail, token=renewed), redeemed)
        users = (await self.api("GET", f"{API}/users", token=token))["items"]
        self.assertIn(redeemed["user_id"], {user["user_id"] for user in users})
        others = (await self.api("GET", f"{API}/users", token=other))["items"]
        self.assertNotIn(redeemed["user_id"], {user["user_id"] for user in others})
        await self.api("POST", f"{detail}/revoke", expected=409, token=token, body={})

    async def test_edge_registration_revoke_and_expiry(self):
        token = (await self.authenticate(TEMPORARY_USERNAME))["access_token"]
        other = (await self.authenticate("orgadmin"))["access_token"]
        body = {"target": "EDGE", "name": "护理院东区 Edge", "expires_in": 60}
        request = await self.api("POST", ENROLLMENTS, expected=201, token=token, body=body)
        self.assertNotIn("role", request)
        confirmed = await self.api("POST", f"{ENROLLMENTS}/redeem", body={
            "target": "EDGE", "enrollment_code": request["enrollment_code"],
        })
        device = await self.api("GET", f"{API}/devices/{confirmed['device_id']}", token=token)
        self.assertEqual((device["name"], device["device_status"], device["cameras"]), (body["name"], "OFFLINE", []))
        await self.api("GET", f"{API}/devices/{confirmed['device_id']}", expected=404, token=other)
        self.assertEqual((await self.api("GET", f"{API}/devices", token=other))["total"], 4)

        revoked = await self.api("POST", ENROLLMENTS, expected=201, token=token, body=body)
        revoke_path = f"{ENROLLMENTS}/{revoked['enrollment_id']}/revoke"
        first = await self.api("POST", revoke_path, token=token, body={})
        self.assertEqual(await self.api("POST", revoke_path, token=token, body={}), first)
        self.assertEqual(first["status"], "REVOKED")
        self.assertNotIn("enrollment_code", first)
        self.assertEqual((await self.api("POST", f"{ENROLLMENTS}/redeem", expected=404, body={
            "target": "EDGE", "enrollment_code": revoked["enrollment_code"],
        }))["code"], "ENROLLMENT_CODE_INVALID")

        expiring = await self.api("POST", ENROLLMENTS, expected=201, token=token, body=body)
        expiring_path = f"{ENROLLMENTS}/{expiring['enrollment_id']}"
        with patch("pc_manager.mock_cloud.now_ms", return_value=expiring["expires_at"]):
            self.assertEqual((await self.api("POST", f"{ENROLLMENTS}/redeem", expected=404, body={
                "target": "EDGE", "enrollment_code": expiring["enrollment_code"],
            }))["code"], "ENROLLMENT_CODE_INVALID")
            self.assertEqual((await self.api("GET", expiring_path, token=token))["status"], "EXPIRED")
            await self.api("POST", f"{expiring_path}/revoke", expected=409, token=token, body={})


if __name__ == "__main__":
    unittest.main()
