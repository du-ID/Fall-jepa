"""Check the desktop's client against a real loopback Mock Cloud."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from pc_manager.client import ApiError, CloudClient, ConnectionConfig, PcController, load_config, save_config
from pc_manager.mock_cloud import start_mock
from pc_manager.mock_data import DEMO_PASSWORD, mock_id


class ConnectionConfigTest(unittest.TestCase):
    def test_settings_round_trip(self):
        secure = ConnectionConfig("https://cloud.example.org/prefix/api/v1/")
        self.assertEqual(secure.base_url, "https://cloud.example.org/prefix")
        self.assertEqual(secure.ws_url, "wss://cloud.example.org/prefix/api/v1/ws/stream")
        with TemporaryDirectory() as folder:
            filename = Path(folder) / "nested" / "connection.json"
            self.assertIsNone(load_config(filename))
            save_config(secure, filename)
            self.assertEqual(load_config(filename), secure)
            with self.assertRaises(ValueError):
                ConnectionConfig("http://cloud.example.org")

    def test_edge_snapshot_url_must_use_the_connected_service(self):
        cloud = CloudClient(ConnectionConfig("http://127.0.0.1:8766"))
        ticket = {"stream_type": "jpeg_snapshot", "stream_url": "http://127.0.0.1:8766/frame/ticket"}
        with patch.object(cloud, "_request", return_value=ticket):
            self.assertEqual(cloud.live_session("device", "camera"), ticket)
        for url in ("http://127.0.0.1:9999/frame/ticket", "https://cloud.example.org/frame/ticket"):
            with self.subTest(url=url), patch.object(cloud, "_request", return_value={**ticket, "stream_url": url}):
                with self.assertRaises(ApiError) as invalid:
                    cloud.live_session("device", "camera")
                self.assertEqual(invalid.exception.code, "INVALID_LIVE_SESSION")


class CloudStreamTest(unittest.TestCase):
    def setUp(self):
        self.cloud = CloudClient(ConnectionConfig("https://cloud.example.org:8443"))

    def test_alarm_stream_and_actions(self):
        url = urlsplit(self.cloud._websocket_url("test+token"))
        self.assertEqual(url.path, "/api/v1/ws/stream")
        self.assertEqual(parse_qs(url.query)["token"], ["test+token"])
        self.assertIn("ALARM_UPDATED", parse_qs(url.query)["types"][0].split(","))
        alarm = {"alarm_id": "alarm", "alarm_status": "ASSIGNED", "created_at": 100,
                 "assignee_user_id": "operator"}
        with patch.object(self.cloud, "_request", return_value=alarm) as request:
            record = self.cloud.alarm_action("alarm", "assign", handler_user_id="operator")
        request.assert_called_once_with("POST", "/alarms/alarm/assign", {"assignee_user_id": "operator"})
        self.assertEqual((record["status"], record["handler_user_id"]), ("ASSIGNED", "operator"))

        controller = PcController(self.cloud)
        stop = controller._stop = Event()
        self.assertTrue(controller._apply_cloud_message(
            controller._generation, {"type": "ALARM_UPDATED", "data": alarm}, stop,
        ))
        self.assertEqual(controller.snapshot()["alarms"][0]["status"], "ASSIGNED")

    def test_signed_recording_and_live_session_lifecycle(self):
        with patch.object(self.cloud, "_request", return_value={"url": "/storage/recordings/x?token=signed"}) as request:
            video = self.cloud.event_video("event")
        self.assertEqual(video["url"], "https://cloud.example.org:8443/storage/recordings/x?token=signed")
        request.assert_called_once_with("POST", "/events/event/playback-url")

        ticket = {"session_id": "session", "status": "PENDING", "preview_url": "/edge/live.mjpg?token=signed"}
        with patch.object(self.cloud, "_request", side_effect=[ticket, {"status": "ACTIVE"}, {}]) as request:
            with patch("pc_manager.client.time.sleep"):
                stream = self.cloud.live_session("device", "camera")
            self.cloud.leave_live_session(stream["session_id"])
        self.assertEqual(stream["stream_type"], "mjpeg")
        self.assertEqual(stream["stream_url"], "https://cloud.example.org:8443/edge/live.mjpg?token=signed")
        self.assertEqual([call.args[:2] for call in request.call_args_list], [
            ("POST", "/devices/device/live-sessions"), ("GET", "/live-sessions/session"),
            ("POST", "/live-sessions/session/leave"),
        ])
        self.assertEqual(request.call_args_list[0].args[2], {"camera_id": "camera"})

    def test_live_session_is_released_when_canceled(self):
        stop = Event()
        stop.set()
        ticket = {"session_id": "session", "status": "PENDING", "preview_url": "/edge/live.mjpg"}
        with patch.object(self.cloud, "_request", side_effect=[ticket, {}]) as request:
            self.assertEqual(self.cloud.live_session("device", "camera", canceled=stop), {})
        self.assertEqual(request.call_args.args[:2], ("POST", "/live-sessions/session/leave"))

    def test_device_live_sessions_queries_with_limit(self):
        payload = {"items": [{"session_id": "s", "camera_id": "cam-b", "recording_url": "https://x/rec.mjpg"}], "total": 1}
        with patch.object(self.cloud, "_request", return_value=payload) as request:
            data = self.cloud.device_live_sessions("device", limit=5)
        request.assert_called_once_with("GET", "/devices/device/live-sessions?limit=5")
        self.assertEqual(data, payload)

    def test_device_events_queries_device_filter(self):
        payload = {"items": [{"event_id": "e", "device_id": "device", "camera_id": "cam-b", "risk_level": "WARNING"}]}
        with patch.object(self.cloud, "_request", return_value=payload) as request:
            data = self.cloud.device_events("device", limit=5)
        request.assert_called_once_with("GET", "/events?device_id=device&page=1&page_size=5")
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["event_id"], "e")


class EdgeTelemetryTest(unittest.TestCase):
    def test_nested_camera_risk_updates_then_clears(self):
        pc = PcController(CloudClient(ConnectionConfig("http://127.0.0.1:8766")))
        camera = {"camera_id": "camera", "source_status": "streaming", "risk": .55,
                  "risk_level": "SAFE", "inferred_at": 1}
        device = {"device_id": "device", "device_status": "ONLINE", "cameras": [camera]}
        pc._reconcile(0, 0, "devices", [device])

        new_camera = {**camera, "risk": .9, "risk_level": "CRITICAL", "inferred_at": 2}
        pc._apply_payload("DEVICE_STATUS", "device", 2, {**device, "cameras": [new_camera]})
        snapshot = pc.snapshot()
        self.assertEqual(snapshot["camera_risks"]["camera"]["risk"], .9)
        self.assertEqual(len(snapshot["camera_risk_history"]["camera"]), 2)

        paused = {**camera, "source_status": "idle", "risk": None, "risk_level": None, "inferred_at": None}
        pc._apply_payload("DEVICE_STATUS", "device", 3, {**device, "cameras": [paused]})
        snapshot = pc.snapshot()
        self.assertNotIn("camera", snapshot["camera_risks"])
        self.assertIsNone(snapshot["devices"][0]["cameras"][0]["risk"])


class PcControllerTest(unittest.TestCase):
    def setUp(self):
        self.server = start_mock(fault_delay=1.0)
        self.addCleanup(self.server.close)
        self.cloud = CloudClient(ConnectionConfig(self.server.base_url, self.server.ws_url, 0.75))
        self.pc = PcController(self.cloud)
        self.addCleanup(self.pc.logout)

    def wait_for(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            snapshot = self.pc.snapshot()
            if predicate(snapshot):
                return snapshot
            time.sleep(0.03)
        self.fail(f"Condition not reached. Diagnostics: {self.pc.snapshot()['diagnostics']}")

    def sign_in(self, username="admin"):
        self.pc.login(username, DEMO_PASSWORD)
        return self.pc.refresh()

    def start_live(self):
        self.pc.start_live()
        self.wait_for(lambda snapshot: snapshot["diagnostics"]["websocket"] == "ONLINE")

    def test_alarm_actions_media_and_command_result(self):
        initial = self.sign_in()
        self.assertEqual(len(initial["devices"]), 4)
        self.assertEqual(len(initial["residents"]), 4)
        self.assertEqual(len(initial["camera_risks"]), 3)
        self.start_live()

        self.server.set_scenario("new_alarm")
        pushed = self.wait_for(lambda snapshot: len(snapshot["alarms"]) > len(initial["alarms"]))
        newest = max(pushed["alarms"], key=lambda alarm: alarm["created_at"])
        self.assertEqual(newest["room_name"], "Room103")
        alarm_id, event_id = newest["alarm_id"], newest["event_id"]
        self.assertEqual(self.pc.alarm_action(alarm_id, "acknowledge")["status"], "ACKNOWLEDGED")
        result = self.pc.alarm_action(alarm_id, "resolve", result="CONFIRMED_FALL", notes="已检查")
        self.assertEqual(result["status"], "RESOLVED")
        self.assertEqual(self.pc.feedback(event_id, "CONFIRMED_FALL")["result"], "CONFIRMED_FALL")
        self.assertTrue(self.cloud.event_video(event_id)["url"].startswith(self.server.base_url))

        device_id = mock_id("device:101")
        self.assertTrue(
            self.cloud.live_session(device_id, mock_id("camera:101"))["stream_url"].startswith(self.server.base_url)
        )
        self.pc.device_command(device_id, "PING")
        self.pc.model_action(mock_id("model:1.4.0"), "deploy", [device_id])
        complete = self.wait_for(
            lambda snapshot: bool(snapshot["commands"] and snapshot["deployments"])
            and snapshot["commands"][0]["status"] == snapshot["deployments"][0]["status"] == "SUCCEEDED"
        )
        self.assertEqual(complete["deployments"][0]["device_ids"], [device_id])

    def test_disconnect_reconciles_missed_alarm_and_refreshes_access(self):
        initial = self.sign_in()
        self.start_live()
        self.server.set_scenario("ws_disconnect")
        self.wait_for(lambda snapshot: snapshot["diagnostics"]["websocket"] == "OFFLINE")
        self.server.set_scenario("new_alarm")
        self.wait_for(
            lambda snapshot: snapshot["diagnostics"]["websocket"] == "ONLINE"
            and len(snapshot["alarms"]) == len(initial["alarms"]) + 1
        )

        self.server.set_scenario("token_expired")
        self.assertEqual(len(self.cloud.devices()), 4)
        self.wait_for(lambda snapshot: snapshot["diagnostics"]["websocket"] == "ONLINE")
        self.assertEqual(self.cloud.user["role"], "SYSTEM_ADMIN")

    def test_permission_and_service_failures(self):
        with self.assertRaises(ApiError) as invalid:
            self.pc.login("viewer", "incorrect password")
        self.assertEqual(invalid.exception.status, 401)
        self.assertTrue(invalid.exception.trace_id)
        viewer = self.sign_in("viewer")
        self.assertEqual(viewer["user"]["role"], "VIEWER")
        with self.assertRaises(ApiError) as forbidden:
            self.pc.alarm_action(mock_id("alarm:0"), "acknowledge")
        self.assertEqual(forbidden.exception.status, 403)

        for scenario, status, code in (
            ("404", 404, None),
            ("500", 500, None),
            ("timeout", None, "TIMEOUT"),
            ("cloud_offline", 503, None),
        ):
            with self.subTest(scenario=scenario):
                self.server.set_scenario(scenario)
                with self.assertRaises(ApiError) as failed:
                    self.pc.refresh()
                self.assertEqual(failed.exception.status, status)
                if code:
                    self.assertEqual(failed.exception.code, code)
        self.assertEqual(self.pc.snapshot()["diagnostics"]["api"], "OFFLINE")
        self.server.set_scenario("normal")
        self.assertEqual(self.pc.refresh()["diagnostics"]["api"], "ONLINE")


if __name__ == "__main__":
    unittest.main()
