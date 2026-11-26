"""Smoke-test Qt navigation, device status rendering and an actual alarm action."""

from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from pc_manager.mock_data import TEMPORARY_PASSWORD, TEMPORARY_USERNAME
from pc_manager.ui.theme import STYLE
from pc_manager.ui.window import Window


class PcWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-manager-gui-test", "-platform", "offscreen"])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def wait_for(self, condition, timeout=7):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            sleep(0.03)
        self.fail("未在规定时间内收到 UI 更新")

    def test_dashboard_to_alarm_acknowledgment(self):
        with patch("pc_manager.ui.window.load_config", return_value=None):
            window = Window()
        try:
            window.start()
            self.assertFalse(window.isVisible())
            self.assertIsNone(window.controller)
            self.assertIsNone(window.mock)
            login = window.login_dialog
            self.assertTrue(login.isVisible())
            self.assertEqual(login.environment.currentData(), "edge")
            login.environment.setCurrentIndex(login.environment.findData("local"))
            login.username.setText(TEMPORARY_USERNAME)
            login.password.setText("invalid")
            login.login.click()
            self.wait_for(lambda: bool(login.password_field.error.text()))
            self.assertFalse(window.isVisible())
            self.assertIsNone(window.controller)
            login.password.setText(TEMPORARY_PASSWORD)
            login.login.click()
            self.wait_for(lambda: window.controller and window.pages.metrics["online"].text() == "3 / 4")
            self.assertTrue(window.isVisible())
            self.assertIsNone(window.login_dialog)
            self.assertEqual(window.role, "ORGANIZATION_ADMIN")
            self.assertEqual(window.pages.metrics["residents"].text(), "4")
            self.assertEqual(window.pages.metrics["active"].text(), "2")
            self.assertIn("演示模式", window.connection.text())
            self.assertTrue(window.demo_toggle.isChecked())

            device, camera = window.cameras()[0]
            card = window.pages.room_card({**device, "device_status": "ERROR"}, camera, compact=True)
            self.assertTrue(any("设备故障" in item.text() for item in card.findChildren(QLabel)))
            self.assertFalse(card.findChild(QPushButton).isEnabled())

            pending = next(alarm for alarm in window.state["alarms"] if alarm["status"] == "NEW")
            window.select_alarm(pending["alarm_id"])
            self.app.processEvents()
            alarm_table = window.pages.tables["alarms"]
            self.assertEqual(alarm_table.current_id(), pending["alarm_id"])
            actions = window.pages.views["alarms"].findChildren(QPushButton)
            acknowledge = next(action for action in actions if action.text() == "确认" and action.isVisible())
            acknowledge.click()
            self.wait_for(lambda: window.record("alarms", pending["alarm_id"])["status"] == "ACKNOWLEDGED")
            self.assertIn("已确认", alarm_table.item(alarm_table.currentRow(), 2).text())
        finally:
            window.close()
            self.wait_for(lambda: not window.isVisible())


if __name__ == "__main__":
    unittest.main()
