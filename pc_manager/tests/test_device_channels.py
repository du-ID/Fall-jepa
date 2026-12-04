"""校验设备管理页的监控通道下拉：按 Device.cameras 填充且切通道能取选中 camera_id。"""

from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pc_manager.ui.theme import STYLE
from pc_manager.ui.window import Window


class DeviceChannelSelectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-manager-device-test", "-platform", "offscreen"])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def wait_for(self, condition, timeout=6):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            sleep(.025)
        self.fail("等待界面状态超时")

    def setUp(self):
        with patch("pc_manager.ui.window.load_config", return_value=None):
            self.window = Window()
        self.window.show()
        self.window.open_connection(None, "admin", "demo123", demo=True)
        self.wait_for(lambda: self.window.state.get("diagnostics", {}).get("websocket") == "ONLINE")

    def tearDown(self):
        self.window.close()
        self.wait_for(lambda: self.window.closing)

    def test_switch_channel_opens_selected_camera(self):
        window = self.window
        device = next(d for d in window.state["devices"] if d.get("device_status") == "ONLINE")
        extra = {**device["cameras"][0], "camera_id": "cam-extra", "name": "CAM-extra", "room_name": "卧室备路"}
        device["cameras"].append(extra)

        window.navigate("devices")
        table = window.pages.tables["devices"]
        self.wait_for(lambda: table.rowCount() > 0)
        row = next(
            i for i in range(table.rowCount())
            if table.item(i, 0) and table.item(i, 0).data(Qt.ItemDataRole.UserRole) == device["device_id"]
        )
        table.selectRow(row)
        self.app.processEvents()

        selector = window.pages.device_channel
        self.assertTrue(selector.isEnabled())
        self.assertEqual(selector.count(), len(device["cameras"]))
        extra_index = selector.findData("cam-extra")
        self.assertGreaterEqual(extra_index, 0)
        selector.setCurrentIndex(extra_index)
        self.app.processEvents()

        open_button = window.pages.device_channel_open
        self.assertTrue(open_button.isEnabled())
        open_button.click()
        self.wait_for(lambda: window.page == "live")
        self.assertEqual(window.pages.live_channels.currentData(), (device["device_id"], "cam-extra"))

    def test_channel_selector_clears_without_selection(self):
        window = self.window
        window.navigate("devices")
        window.pages.tables["devices"].clearSelection()
        self.app.processEvents()
        self.assertFalse(window.pages.device_channel.isEnabled())
        self.assertFalse(window.pages.device_channel_open.isEnabled())

    def test_recent_sessions_display_channel_name(self):
        window = self.window
        device = next(d for d in window.state["devices"] if d.get("device_status") == "ONLINE")
        camera = device["cameras"][0]
        window.navigate("devices")
        table = window.pages.tables["devices"]
        self.wait_for(lambda: table.rowCount() > 0)
        row = next(
            i for i in range(table.rowCount())
            if table.item(i, 0) and table.item(i, 0).data(Qt.ItemDataRole.UserRole) == device["device_id"]
        )
        table.selectRow(row)
        self.app.processEvents()

        window.pages.device_session_device = device
        window.pages.device_sessions = [{
            "session_id": "sess-1", "camera_id": camera["camera_id"], "status": "ENDED",
            "recording_url": "https://example.org/rec.mjpg", "created_at": 1700000000000,
        }]
        window.pages.render()

        sessions = window.pages.tables["device_sessions"]
        self.wait_for(lambda: sessions.rowCount() == 1)
        expected = camera.get("room_name") or camera.get("name") or camera["camera_id"]
        self.assertEqual(sessions.item(0, 0).text(), expected)
        self.assertEqual(sessions.item(0, 2).text(), "可回看")

    def test_refresh_recent_sessions_uses_mock_route(self):
        window = self.window
        device = next(d for d in window.state["devices"] if d.get("device_status") == "ONLINE")
        window.navigate("devices")
        table = window.pages.tables["devices"]
        self.wait_for(lambda: table.rowCount() > 0)
        row = next(
            i for i in range(table.rowCount())
            if table.item(i, 0) and table.item(i, 0).data(Qt.ItemDataRole.UserRole) == device["device_id"]
        )
        table.selectRow(row)
        self.app.processEvents()

        window.load_device_live_sessions()
        self.wait_for(lambda: window.pages.device_session_device is device)
        self.assertEqual(window.pages.device_sessions, [])


if __name__ == "__main__":
    unittest.main()