from __future__ import annotations

import asyncio
import io
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import socket
import ssl
import subprocess
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch
from uuid import uuid4

from jsonschema import ValidationError

import paho.mqtt.client as mqtt

from edge.cloud import (
    CloudBridge, HttpsUploadFinalizer, HttpsUploadTargetProvider, MqttConfig,
    ObsUploader, _trusted_context, envelope, topic_for, validate_message,
)
from edge.mock_cloud import MockCloud

try:
    from amqtt.broker import Broker
except ImportError:
    Broker = None


class MemoryOutbox:
    def __init__(self):
        self.messages = {}
        self.lock = Lock()

    def put(self, message):
        with self.lock:
            self.messages[message["message_id"]] = message

    def pending_messages(self, limit=20):
        with self.lock:
            return list(self.messages.values())[:limit]

    def acknowledge_message(self, message_id):
        with self.lock:
            del self.messages[message_id]


class CloudContractTests(unittest.TestCase):
    def test_common_golden_and_incorrect_topic(self):
        base = Path(__file__).resolve().parents[2] / "common" / "examples" / "golden_messages"
        for path in base.glob("*.json"):
            if path.stem == "alarm_updated":
                continue
            message = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(golden=path.name):
                validate_message(message, topic_for(message["message_type"], message["device_id"]))
                with self.assertRaises(ValidationError):
                    validate_message(message, str(uuid4()))

    def test_obs_adapters_keep_cloud_token_off_object_storage(self):
        event_id = str(uuid4())
        recording_id = f"rec-{event_id}"
        signer = HttpsUploadTargetProvider("https://cloud.example", "edge-1", "dev-token")
        finalize = HttpsUploadFinalizer("https://cloud.example", "edge-1", "dev-token")
        seen = []

        def intercept(request, timeout):
            headers = {k.lower(): v for k, v in request.header_items()}
            if request.method == "PUT":
                seen.append((request.method, request.full_url, headers, request.data.read()))
                return io.BytesIO(b"")
            data = json.loads(request.data)
            seen.append((request.method, request.full_url, headers, data))
            answer = {"success": True, "data": {
                "recording_id": recording_id,
                "upload_url": "https://obs.example/video?signature=signed",
                "headers": {"x-content-tag": "test"},
            }}
            return io.BytesIO(json.dumps(answer).encode())

        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as root, patch(
            "edge.cloud._open_https", side_effect=intercept,
        ):
            path = Path(root) / "video.mp4"
            path.write_bytes(b"video contents")
            cid = ObsUploader(signer).upload(event_id, path)
            finalize(cid, 14)
        self.assertEqual(cid, recording_id)
        self.assertEqual([request[0] for request in seen], ["POST", "PUT", "POST"])
        self.assertEqual(seen[0][2]["x-device-token"], "dev-token")
        self.assertEqual(seen[0][3], {"device_id": "edge-1", "content_type": "video/mp4", "size_bytes": 14})
        self.assertTrue(seen[0][1].endswith(f"/api/v1/events/{event_id}/recordings/upload-url"))
        self.assertNotIn("authorization", seen[1][2])
        self.assertEqual(seen[1][2]["x-content-tag"], "test")
        self.assertEqual(seen[1][2]["content-length"], "14")
        self.assertEqual(seen[2][3], {"device_id": "edge-1", "size_bytes": 14})
        self.assertTrue(seen[2][1].endswith(f"/api/v1/recordings/{recording_id}/complete"))

    def test_https_open_adds_custom_ca_on_top_of_system_roots(self):
        context = unittest.mock.Mock()
        with patch.dict(os.environ, {"REQUESTS_CA_BUNDLE": "/tmp/ca.crt"}), patch(
            "edge.cloud.ssl.create_default_context", return_value=context,
        ):
            self.assertIs(_trusted_context(), context)
        context.load_verify_locations.assert_called_once_with(cafile="/tmp/ca.crt")

    def test_https_open_ignores_unusable_ca_bundle(self):
        context = unittest.mock.Mock()
        context.load_verify_locations.side_effect = ssl.SSLError("bad bundle")
        with patch.dict(os.environ, {"SSL_CERT_FILE": "/tmp/ca.crt"}), patch(
            "edge.cloud.ssl.create_default_context", return_value=context,
        ):
            self.assertIsNone(_trusted_context())

    def test_https_open_uses_default_verification_without_ca_bundle(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(_trusted_context())


@unittest.skipIf(Broker is None, "install amqtt==0.11.3 to run the MQTT loopback")
class CloudLoopbackTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for a disposable test certificate")
    async def test_mqtt_tls_with_hostname_and_custom_ca(self):
        device_id = str(uuid4())
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as root:
            cert = Path(root) / "cert.pem"
            key = Path(root) / "key.pem"
            openssl_config = Path(root) / "openssl.cnf"
            openssl_config.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-config", str(openssl_config),
                "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                "-keyout", str(key), "-out", str(cert),
            ], check=True, stdout=subprocess.DEVNULL)
            broker = Broker({
                "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}",
                                           "ssl": True, "certfile": str(cert), "keyfile": str(key),
                                           "cafile": str(cert)}},
                "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
            })
            await broker.start()
            statuses = Queue()
            bridge = CloudBridge(MqttConfig(device_id, "127.0.0.1", port, True, ca_file=str(cert)),
                                 MemoryOutbox(), lambda message: None, statuses.put)
            rejected = CloudBridge(MqttConfig(str(uuid4()), "127.0.0.1", port, True),
                                   MemoryOutbox(), lambda message: None, statuses.put)
            try:
                bridge.start()
                await self._wait_for(lambda: bridge.connected)
                self.assertEqual(statuses.get_nowait(), "connecting")
                self.assertEqual(statuses.get_nowait(), "connected")
                rejected.start()
                self.assertEqual(statuses.get_nowait(), "connecting")
                self.assertEqual(await asyncio.to_thread(statuses.get, True, 3), "disconnected")
                self.assertFalse(rejected.connected)
            finally:
                rejected.close()
                bridge.close()
                await broker.shutdown()

    async def _wait_for(self, predicate):
        for _ in range(120):
            if predicate():
                return
            await asyncio.sleep(0.05)
        self.fail("Timed out waiting for MQTT state change")

    async def test_command_result_and_offline_event_replay(self):
        device_id = str(uuid4())
        store = MemoryOutbox()
        commands = Queue()
        statuses = Queue()
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]

        async def start_broker():
            running = Broker({
                "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
                "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
            })
            await running.start()
            return running

        def queue_event():
            message = envelope("EVENT_CREATED", device_id, {
                "event_id": str(uuid4()), "resident_id": str(uuid4()),
                "camera_id": str(uuid4()), "risk": 0.94, "risk_level": "CRITICAL",
                "model_version": "1.0.0", "created_at": 1793703212123,
            })
            store.put(message)
            bridge.wake()
            return message

        broker = await start_broker()
        cloud = MockCloud("127.0.0.1", port, device_id)
        bridge = CloudBridge(MqttConfig(device_id, "127.0.0.1", port, False), store, commands.put, statuses.put)
        try:
            cloud.start()
            await self._wait_for(cloud.ready.is_set)
            bridge.start()
            await self._wait_for(lambda: bridge.connected)
            heartbeat = bridge.send("HEARTBEAT", {"agent_version": "1.2.0", "model_version": "1.0.0",
                                                  "device_type": "EDGE", "platform": "WINDOWS"})
            await self._wait_for(lambda: cloud.counts["HEARTBEAT"] == 1)
            self.assertIn(heartbeat["message_id"], cloud.message_ids)
            ping = cloud.send_command(device_id, "PING")
            await self._wait_for(lambda: not commands.empty())
            self.assertEqual(commands.get_nowait(), ping)
            update = cloud.publish("MODEL_UPDATE", device_id, {
                "deployment_id": str(uuid4()), "model_id": str(uuid4()),
                "model_version": "1.0.0", "artifact_url": "https://example.test/m.zip",
                "sha256": "0" * 64, "size_bytes": 1, "min_edge_version": "1.0.0",
                "issued_at": 0, "expires_at": 9999999999999,
            })
            await self._wait_for(lambda: not commands.empty())
            self.assertEqual(commands.get_nowait(), update)
            result = envelope("COMMAND_RESULT", device_id, {
                "command_id": ping["payload"]["command_id"], "result": "SUCCEEDED",
            }, ping["trace_id"])
            store.put(result)
            bridge.wake()
            await self._wait_for(lambda: not store.pending_messages() and cloud.counts["COMMAND_RESULT"] == 1)
            self.assertIn(result["message_id"], cloud.message_ids)

            await broker.shutdown()
            broker = None
            await self._wait_for(lambda: not bridge.connected and not cloud.ready.is_set())
            bridge.send("HEARTBEAT", {"agent_version": "1.2.0", "model_version": "1.0.0",
                                      "device_type": "EDGE", "platform": "WINDOWS"})
            event = queue_event()
            self.assertEqual(store.pending_messages(), [event])
            broker = await start_broker()
            await self._wait_for(lambda: cloud.ready.is_set() and bridge.connected)
            await self._wait_for(lambda: not store.pending_messages() and cloud.counts["EVENT_CREATED"] == 1)
            received = []
            while not cloud.records.empty():
                received.append(cloud.records.get_nowait())
            self.assertTrue(any(record["message"] == event and record["qos"] == 1 for record in received))
            self.assertEqual(cloud.counts["HEARTBEAT"], 1)
            self.assertEqual(cloud.errors, 0)
        finally:
            bridge.close()
            cloud.close()
            if broker is not None:
                await broker.shutdown()
