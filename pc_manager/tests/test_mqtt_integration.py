"""Verify two independent Edge clients behind the same enrolled-device Cloud."""

import asyncio
from queue import Queue
import socket
import unittest
from uuid import uuid4

from aiohttp import ClientSession, ClientTimeout

from pc_manager.mock_cloud import start_mock
from pc_manager.mock_data import DEMO_PASSWORD, TEMPORARY_PASSWORD

try:
    from amqtt.broker import Broker
    from edge.cloud import CloudBridge, MqttConfig, envelope
    from edge.enrollment import redeem_enrollment
except ImportError:
    Broker = None


class Outbox:
    def __init__(self):
        self.message = None

    def pending_messages(self, limit=20):
        return [self.message] if self.message else []

    def acknowledge_message(self, message_id):
        if self.message and message_id == self.message["message_id"]:
            self.message = None


@unittest.skipIf(Broker is None, "install edge/requirements-dev.txt for local MQTT integration")
class MultiEdgeMockTest(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_registration_risk_and_command_receipt(self):
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            mqtt_port = reserved.getsockname()[1]
        mock = await asyncio.to_thread(start_mock, mqtt_port=mqtt_port, serve_broker=True)
        self.addAsyncCleanup(asyncio.to_thread, mock.close)
        session = ClientSession(timeout=ClientTimeout(total=4))
        self.addAsyncCleanup(session.close)

        async def api(method, path, *, token=None, body=None, status=200):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            async with session.request(method, mock.base_url + "/api/v1" + path, json=body, headers=headers) as response:
                packet = await response.json()
                self.assertEqual(response.status, status, packet)
                return packet.get("data", packet)

        admin = await api("POST", "/auth/login", body={"username": "test1", "password": TEMPORARY_PASSWORD})
        other = await api("POST", "/auth/login", body={"username": "orgadmin", "password": DEMO_PASSWORD})
        token, other_token = admin["access_token"], other["access_token"]
        websocket = await session.ws_connect(mock.ws_url, headers={"Authorization": f"Bearer {token}"})
        self.addAsyncCleanup(websocket.close)
        denied_socket = await session.ws_connect(mock.ws_url, headers={"Authorization": f"Bearer {other_token}"})
        self.addAsyncCleanup(denied_socket.close)

        async def frame(kind, device_id):
            async def next_matching():
                while True:
                    packet = await websocket.receive_json()
                    if packet["message_type"] == kind and packet["device_id"] == device_id:
                        return packet

            return await asyncio.wait_for(next_matching(), timeout=6)

        nodes = []
        for name in ("联调 Edge 01", "联调 Edge 02"):
            issued = await api("POST", "/enrollments", token=token, body={"target": "EDGE", "name": name}, status=201)
            enrollment = await asyncio.to_thread(redeem_enrollment, mock.base_url, issued["enrollment_code"])
            device_id = enrollment.device_id
            outbox, commands = Outbox(), Queue()
            leader = CloudBridge(MqttConfig(device_id, "127.0.0.1", mqtt_port, False), outbox,
                                 commands.put, lambda status: None)
            leader.start()
            self.addAsyncCleanup(asyncio.to_thread, leader.close)
            for _ in range(100):
                if leader.connected:
                    break
                await asyncio.sleep(.05)
            self.assertTrue(leader.connected)
            leader.send("HEARTBEAT", {"agent_version": "1.2.0", "model_version": "1.0.0",
                                      "device_type": "EDGE", "platform": "WINDOWS"})
            leader.send("DEVICE_STATUS", {"device_status": "DEGRADED", "reported_at": 0})
            self.assertEqual((await frame("DEVICE_STATUS", device_id))["payload"]["device_status"], "DEGRADED")
            identity = {"camera_id": str(uuid4()), "resident_id": str(uuid4()), "model_version": "1.0.0"}
            leader.send("RISK_UPDATE", {**identity, "risk": .2, "risk_level": "SAFE", "inferred_at": 42})
            self.assertEqual((await frame("RISK_UPDATE", device_id))["payload"]["camera_id"], identity["camera_id"])
            nodes.append((device_id, leader, outbox, commands, identity))

        node_a, node_b = nodes
        self.assertNotEqual(node_a[0], node_b[0])
        devices = (await api("GET", "/devices", token=token))["items"]
        by_id = {device["device_id"]: device for device in devices}
        for device_id, _, _, _, identity in nodes:
            self.assertEqual(by_id[device_id]["cameras"][0]["camera_id"], identity["camera_id"])
        denied = await api("GET", "/devices", token=other_token)
        self.assertTrue({node_a[0], node_b[0]}.isdisjoint(item["device_id"] for item in denied["items"]))
        command = {"command_type": "UPDATE_CONFIG", "parameters": {"risk": {"warning": .7}}}
        command_path = f"/devices/{node_b[0]}/commands"
        await api("POST", command_path, token=other_token, body=command, status=404)
        pending = await api("POST", command_path, token=token, body=command, status=202)
        received = await asyncio.to_thread(node_b[3].get, True, 3)
        self.assertEqual(received["payload"], {**pending, "parameters": command["parameters"]})
        self.assertTrue(node_a[3].empty())
        node_b[2].message = envelope("COMMAND_RESULT", node_b[0], {**pending, "status": "SUCCEEDED"}, received["trace_id"])
        node_b[1].wake()
        self.assertEqual((await frame("COMMAND_RESULT", node_b[0]))["payload"]["status"], "SUCCEEDED")

        event_id = str(uuid4())
        node_a[2].message = envelope("EVENT_CREATED", node_a[0], {
            **node_a[4], "event_id": event_id, "risk": .95, "risk_level": "CRITICAL", "created_at": 43,
        })
        node_a[1].wake()
        self.assertEqual((await frame("EVENT_CREATED", node_a[0]))["payload"]["event_id"], event_id)
        alarm_id = (await frame("ALARM_CREATED", node_a[0]))["payload"]["alarm_id"]
        await api("GET", f"/events/{event_id}", token=other_token, status=404)
        await api("POST", f"/alarms/{alarm_id}/acknowledge", token=other_token, body={}, status=404)
        with self.assertRaises(asyncio.TimeoutError):
            while True:
                packet = await denied_socket.receive_json(timeout=.15)
                self.assertNotIn(packet["device_id"], {node_a[0], node_b[0]})
