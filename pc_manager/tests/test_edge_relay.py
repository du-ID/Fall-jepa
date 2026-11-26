"""Regression coverage for the real relay's separation and durable alarm workflow."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from pc_manager.client import ApiError, CloudClient, ConnectionConfig
from pc_manager.edge_relay import start_relay
from pc_manager.service_api import now_ms


class EdgeRelayTest(unittest.TestCase):
    def test_empty_start_authentication_and_durable_alarm(self):
        with TemporaryDirectory() as directory:
            device_id, camera_id, resident_id, event_id = [str(uuid4()) for _ in range(4)]
            identity = {"device_id": device_id, "camera_id": camera_id, "resident_id": resident_id}
            heartbeat = {
                **identity, "name": "Test Edge", "source_status": "streaming", "source_type": "file",
                "inference_status": "ready", "model_version": "Test version",
            }
            event = {
                **identity, "event_id": event_id, "created_at": now_ms(), "model_version": "Test version",
                "risk": .93, "risk_level": "CRITICAL", "clip_status": "recording",
            }
            with start_relay(port=0, data_dir=Path(directory)) as relay:
                cloud = self.operator_client(relay)
                for records in (cloud.devices(), cloud.events(), cloud.alarms(), cloud.residents(), cloud.models()):
                    self.assertEqual(records, [])
                with self.assertRaises(ApiError) as denied_demo:
                    cloud.login("test1", "test1")
                self.assertEqual(denied_demo.exception.status, 401)
                cloud = self.operator_client(relay)
                with self.assertRaises(HTTPError) as denied_edge:
                    self.edge_post(relay, "heartbeat", heartbeat, token="wrong")
                self.assertEqual(denied_edge.exception.code, 401)
                self.edge_post(relay, "heartbeat", heartbeat)
                device = cloud.device(device_id)
                self.assertEqual(device["device_status"], "ONLINE")
                self.assertEqual(device["cameras"][0]["camera_id"], camera_id)
                self.assertIsNone(device["cameras"][0]["risk"])
                session = cloud.live_session(device_id, camera_id)
                with self.assertRaises(HTTPError) as no_frame:
                    urlopen(session["stream_url"], timeout=3)
                self.assertEqual(no_frame.exception.code, 503)
                for _ in range(2):
                    self.edge_post(relay, "events", event)
                self.assertEqual(len(cloud.events()), 1)
                alarm, = cloud.alarms()
                alarm_id = alarm["alarm_id"]
                cloud.alarm_action(alarm_id, "acknowledge")
                cloud.alarm_action(alarm_id, "resolve", result="CONFIRMED_FALL", notes="Reviewed")
                self.edge_post(relay, "events", {**event, "clip_status": "failed"})
                self.assertEqual(cloud.event(event_id)["result"], "CONFIRMED_FALL")
                self.assertFalse(cloud.event(event_id)["video_available"])
            with start_relay(port=0, data_dir=Path(directory)) as relay:
                cloud = self.operator_client(relay)
                self.assertEqual(cloud.device(device_id)["device_status"], "OFFLINE")
                self.assertEqual(cloud.alarm(alarm_id)["status"], "RESOLVED")
                self.assertEqual(cloud.event(event_id)["notes"], "Reviewed")

    @staticmethod
    def operator_client(relay):
        cloud = CloudClient(ConnectionConfig(relay.base_url, relay.ws_url))
        cloud.login("operator", relay.operator_password)
        return cloud

    @staticmethod
    def edge_post(relay, path, body, token=None):
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token or relay.edge_token}"}
        request = Request(relay.base_url + "/api/edge/" + path, json.dumps(body).encode(), headers, method="POST")
        with urlopen(request, timeout=3) as response:
            return json.load(response)
