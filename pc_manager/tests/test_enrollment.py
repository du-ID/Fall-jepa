"""Exercise institutional login, code issuance and linked Edge registration in Qt."""

import json
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPushButton

from pc_manager.mock_data import TEMPORARY_PASSWORD, TEMPORARY_USERNAME
from pc_manager.ui.theme import STYLE
from pc_manager.ui.window import Window


class EnrollmentUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-manager-enrollment", "-platform", "offscreen"])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def wait_for(self, condition, timeout=7):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            sleep(0.025)
        self.fail("等待终端接入界面更新超时")

    def test_edge_code_is_disclosed_once_then_reports_cloud_registration(self):
        with patch("pc_manager.ui.window.load_config", return_value=None):
            window = Window()
        timer = QTimer()
        result = {}

        def automate_modal():
            dialog = self.app.activeModalWidget()
            if not dialog:
                return
            if dialog.windowTitle() == "生成一次性接入码":
                kind = next(field for field in dialog.findChildren(QComboBox) if field.accessibleName() == "接入类型")
                name = next(field for field in dialog.findChildren(QLineEdit) if field.accessibleName() == "接入名称")
                role = next(field for field in dialog.findChildren(QComboBox) if field.accessibleName() == "移动端角色")
                kind.setCurrentIndex(kind.findData("EDGE"))
                result["role_disabled"] = not role.isEnabled()
                name.setText("二号楼 Edge")
                next(action for action in dialog.findChildren(QPushButton) if action.text() == "生成接入码").click()
            elif dialog.windowTitle() == "一次性接入码":
                field = next(item for item in dialog.findChildren(QLineEdit) if item.accessibleName() == "一次性接入码")
                result["code"] = field.text()
                result["read_only"] = field.isReadOnly()
                next(action for action in dialog.findChildren(QPushButton) if action.text() == "复制接入码").click()
                result["copied"] = self.app.clipboard().text() == result["code"]
                dialog.accept()

        try:
            window.start()
            login = window.login_dialog
            login.environment.setCurrentIndex(login.environment.findData("local"))
            login.username.setText(TEMPORARY_USERNAME)
            login.password.setText(TEMPORARY_PASSWORD)
            login.login.click()
            self.wait_for(lambda: window.controller is not None and window.isVisible())
            self.assertEqual(window.role, "ORGANIZATION_ADMIN")
            self.assertTrue(window.navigation["enrollment"].isVisible())
            window.navigate("enrollment")
            page = window.pages.enrollment
            self.wait_for(lambda: "暂无接入记录" in page.status.text() and page.issue.isEnabled())

            timer.timeout.connect(automate_modal)
            timer.start(25)
            QTimer.singleShot(5000, lambda: self.app.activeModalWidget().reject() if timer.isActive() and self.app.activeModalWidget() else None)
            page.issue.click()
            self.wait_for(lambda: bool(result.get("code")))
            timer.stop()
            self.assertTrue(result["role_disabled"] and result["read_only"] and result["copied"])
            enrollment_id = page.table.current_id()
            self.assertEqual(page.table.item(0, 2).text(), "待接入")
            self.assertNotIn("enrollment_code", page.records[enrollment_id])
            self.assertNotIn("enrollment_code", window.controller.cloud.enrollment(enrollment_id))
            self.assertNotIn("enrollment_code", window.controller.cloud.enrollments()[0])

            request = Request(
                window.mock.base_url + "/api/v1/enrollments/redeem",
                data=json.dumps({"target": "EDGE", "enrollment_code": result["code"]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=3) as response:
                registered = json.load(response)["data"]
            self.assertEqual(registered["status"], "REDEEMED")
            self.assertEqual(window.controller.cloud.device(registered["device_id"])["device_status"], "OFFLINE")
            page.reload.click()
            self.wait_for(lambda: page.table.item(0, 2).text() == "已接入")
            self.assertEqual(page.table.item(0, 5).text(), registered["device_id"])
            self.assertFalse(page.cancel_code.isEnabled())
        finally:
            timer.stop()
            self.app.clipboard().clear()
            window.close()
            self.wait_for(lambda: not window.isVisible())
