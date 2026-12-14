"""Verify EquiGuard display editing against stable IDs and account-scoped storage."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest

from pc_manager.mock_data import build_devices, mock_id, now_ms
from pc_manager.ui.equi_data import apply_profiles, owner_name, present, record_profile, save_profile, save_room
from pc_manager.ui.notifications import AlarmNotifications
from pc_manager.ui.workspace import Workspaces
from pc_manager.ui.workspace_store import WorkspaceStore


def fixture():
    devices, residents = build_devices()
    device = devices[mock_id("device:103")]
    camera = device["cameras"][0]
    stamp = now_ms()
    event = {
        "event_id": mock_id("event:equi"), "device_id": device["device_id"],
        "camera_id": camera["camera_id"], "resident_id": camera["resident_id"],
        "room_name": camera["room_name"], "resident_name": camera["resident_name"],
        "created_at": stamp, "risk": .91, "risk_level": "CRITICAL", "result": "UNKNOWN",
    }
    alarm = {
        **event, "alarm_id": mock_id("alarm:equi"), "status": "ASSIGNED",
        "handler_user_id": "caregiver-id",
    }
    return {
        "user": {"user_id": "operator-id", "organization_id": "organization-one",
                 "role": "ORGANIZATION_ADMIN", "display_name": "原机构管理员"},
        "users": [{"user_id": "operator-id", "display_name": "原机构管理员", "role": "ORGANIZATION_ADMIN"},
                  {"user_id": "caregiver-id", "display_name": "原护理员", "role": "CARE_STAFF"}],
        "devices": list(devices.values()), "residents": list(residents.values()),
        "events": [event], "alarms": [alarm], "models": [],
        "diagnostics": {"auth": "ONLINE", "api": "ONLINE", "websocket": "ONLINE", "last_sync_at": stamp},
    }


class EquiDataTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / ".build")
        self.addCleanup(self.folder.cleanup)
        self.directory = Path(self.folder.name)
        self.raw = fixture()
        self.window = self.make_window()
        self.camera_id = mock_id("camera:103")

    def make_window(self, *, server="http://127.0.0.1:8765", state=None):
        window = SimpleNamespace(
            state=deepcopy(state or self.raw), mock=None, relay_mode=True, mode_name="本机 Edge",
            controller=SimpleNamespace(cloud=SimpleNamespace(config=SimpleNamespace(base_url=server))),
            pages=SimpleNamespace(), notifications=AlarmNotifications(), inform=lambda *_: None,
        )
        window.relay_mode = False
        workspace = Workspaces(window)
        workspace.store = WorkspaceStore(self.directory)
        window.pages.workspaces = workspace
        window.notifications.sync(window.controller, window.state["alarms"])
        return window

    def test_saved_room_overlays_survive_reload_and_keep_business_identity(self):
        before = deepcopy(self.window.state["events"][0])
        fields = {"name": "东区<3>&\"房'", "person": "陈先生", "caregiver": "", "note": "靠窗\n床位"}
        self.assertTrue(save_room(self.window, self.camera_id, fields)["ok"])
        self.assertTrue(save_profile(self.window, "夜班管理员")["ok"])
        self.window.state = deepcopy(self.raw)
        apply_profiles(self.window)
        payload = present(self.window)
        room = next(room for room in payload["rooms"] if room["id"] == self.camera_id)
        self.assertEqual(room["name"], fields["name"])
        self.assertEqual(room["person"], "陈先生")
        self.assertEqual(room["caregiver"], "")
        self.assertEqual(payload["alerts"][0]["owner"], "护理员姓名未填写")
        self.assertEqual(payload["events"][0]["name"], fields["name"])
        self.assertEqual(payload["notifications"][0]["name"], fields["name"])
        self.assertEqual(self.window.state["residents"][2]["name"], "陈先生")
        self.assertEqual(self.window.state["users"][0]["display_name"], "夜班管理员")
        self.assertEqual(payload["events"][0]["event_id"], before["event_id"])
        self.assertEqual(payload["events"][0]["created_at"], before["created_at"])
        self.assertEqual(payload["events"][0]["score"], 91)
        self.assertIsNone(next(room for room in payload["rooms"] if room["device_status"] == "OFFLINE")["score"])
        json.dumps(payload, ensure_ascii=False, allow_nan=False)

        reloaded = self.make_window()
        again = present(reloaded)
        self.assertEqual(again["profile"]["name"], "夜班管理员")
        self.assertEqual(next(room["name"] for room in again["rooms"] if room["id"] == self.camera_id), fields["name"])
        self.assertEqual(self.raw["events"][0], before)
        detail = record_profile(self.window, before)
        self.assertEqual(detail["room_name"], fields["name"])
        self.assertEqual(detail["event_id"], before["event_id"])
        self.assertEqual(before, self.raw["events"][0])
        self.assertEqual(owner_name(self.window, self.window.state["alarms"][0]), "护理员姓名未填写")
        self.assertEqual(owner_name(self.window, {"handler_user_id": "operator-id"}), "夜班管理员")

    def test_validation_authorization_and_scope(self):
        fields = {"name": " room１０１ ", "person": "陈先生", "caregiver": "", "note": ""}
        self.assertIn("name", save_room(self.window, self.camera_id, fields)["errors"])
        fields["name"] = "东区房"
        fields["person"] = "😀" * 9
        self.assertIn("person", save_room(self.window, self.camera_id, fields)["errors"])
        fields["person"] = "😀" * 8
        self.assertTrue(save_room(self.window, self.camera_id, fields)["ok"])
        self.assertTrue(save_profile(self.window, "夜班管理员")["ok"])
        viewer = deepcopy(self.raw)
        viewer["user"]["role"] = "VIEWER"
        viewer_window = self.make_window(state=viewer)
        self.assertFalse(save_room(viewer_window, self.camera_id, fields)["ok"])
        self.assertFalse(save_room(self.window, "not-authorized-camera", fields)["ok"])
        changed = deepcopy(self.raw)
        changed["user"]["user_id"] = "second-user"
        self.assertEqual(present(self.make_window(state=changed))["profile"]["name"], "原机构管理员")
        changed["user"]["user_id"] = self.raw["user"]["user_id"]
        changed["user"]["organization_id"] = "second-organization"
        self.assertEqual(present(self.make_window(state=changed))["profile"]["name"], "原机构管理员")
        self.assertEqual(present(self.make_window(server="http://127.0.0.1:8766"))["profile"]["name"], "原机构管理员")

    def test_missing_camera_fallback_does_not_copy_current_risk_or_unrelated_notifications(self):
        fields = {"name": "东区三号房", "person": "陈先生", "caregiver": "王护理", "note": ""}
        self.assertTrue(save_room(self.window, self.camera_id, fields)["ok"])
        missing = {**self.raw["events"][0], "event_id": "removed-camera-event", "camera_id": "removed-camera",
                   "room_name": "旧通道", "resident_name": "旧住户", "risk": None}
        self.window.state["events"].append(missing)
        self.window.notifications.items["unknown-alarm"] = {
            **self.raw["alarms"][0], "alarm_id": "unknown-alarm",
        }
        payload = present(self.window)
        item = next(event for event in payload["events"] if event["event_id"] == "removed-camera-event")
        self.assertEqual((item["name"], item["person"], item["score"]), ("旧通道", "旧住户", None))
        self.assertNotIn("unknown-alarm", {alarm["alarm_id"] for alarm in payload["notifications"]})
        self.assertEqual(payload["stats"]["active"], 1)
        self.assertEqual(payload["stats"]["pending"], 0)
        self.assertEqual(payload["stats"]["assigned"], 1)
        self.assertIsNone(payload["stats"]["lead_time_ms"])
        self.assertIsNone(payload["stats"]["resolve_time_ms"])


if __name__ == "__main__":
    unittest.main()
