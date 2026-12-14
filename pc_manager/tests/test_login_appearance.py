"""Check native login scaling, keyboard interaction and shared theme updates."""

import unittest
from unittest.mock import Mock

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from pc_manager.ui import theme
from pc_manager.ui.dialogs import ConnectionDialog
from pc_manager.ui.widgets import risk_badge


class LoginAppearanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["login-reference-test", "-platform", "offscreen"])

    def setUp(self):
        theme.apply_theme(self.app, "light")
        self.host = QWidget()
        self.host.busy = False
        self.host.last_account_name = "夜班管理员"
        self.host.open_connection = Mock()
        self.host.open_relay = Mock()
        self.dialog = ConnectionDialog(self.host, None, None, relay=Mock(base_url="http://127.0.0.1:8766"))
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        self.host.close()
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        self.app.setProperty("reduceMotion", None)
        theme.apply_theme(self.app, "light")

    def test_reference_geometry_and_both_theme_paths(self):
        for width, height in ((1280, 720), (1024, 576), (736, 414)):
            self.dialog.resize(width, height)
            self.app.processEvents()
            self.assertEqual((self.dialog.canvas.width(), self.dialog.canvas.height()), (width, height))
            self.assertAlmostEqual(self.dialog.card.width() / width, 360 / 1024, delta=.002)
            self.assertLess(self.dialog.card.geometry().bottom(), self.dialog.theme_button.y())
            self.assertEqual(self.dialog.account_name.text(), "夜班管理员")
        changed = Mock()
        self.dialog.theme_changed.connect(changed)
        self.dialog.theme_button.click()
        self.assertEqual(theme.current_theme(), "dark")
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), "#101720")
        changed.assert_called_once_with("dark")
        theme.apply_theme(self.app, "light")
        self.assertEqual(theme.current_theme(), "light")
        self.assertIn("深色", self.dialog.theme_button.text())
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Base).name(), "#ffffff")

    def test_live_secondary_badge_and_logout_alias_follow_theme(self):
        badge = risk_badge("CRITICAL")
        badge.setParent(self.host)
        badge.show()
        self.host.show()
        self.app.processEvents()
        self.assertEqual(badge.palette().color(QPalette.ColorRole.WindowText).name(), "#b74759")
        theme.apply_theme(self.app, "dark")
        self.app.processEvents()
        self.assertEqual(badge.palette().color(QPalette.ColorRole.WindowText).name(), "#eda0aa")
        self.dialog.environment.setCurrentIndex(self.dialog.environment.findData("local"))
        self.assertIn("夜班管理员", self.dialog.description.text())

    def test_native_environment_popup_and_submission(self):
        self.dialog.environment.showPopup()
        self.app.processEvents()
        self.assertTrue(self.dialog.environment.view().isVisible())
        QTest.keyClick(self.dialog.environment, Qt.Key.Key_End)
        QTest.keyClick(self.dialog.environment, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.dialog.environment.currentData(), "local")
        self.assertTrue(self.dialog.credentials.isVisible())
        self.assertFalse(self.dialog.addresses.isVisible())
        self.dialog.username.setText("test1")
        self.dialog.password.setText("typed password")
        self.dialog.login.click()
        self.host.open_connection.assert_called_once()
        self.assertEqual(self.host.open_connection.call_args.args[1:], ("test1", "typed password"))
        self.assertTrue(self.host.open_connection.call_args.kwargs["demo"])

    def test_cloud_errors_remain_inside_reference_canvas(self):
        self.dialog.environment.setCurrentIndex(self.dialog.environment.findData("cloud"))
        self.dialog.submit()
        self.app.processEvents()
        self.assertTrue(self.dialog.base_field.error.isVisible())
        self.assertTrue(self.dialog.username_field.error.isVisible())
        self.assertTrue(self.dialog.password_field.error.isVisible())
        for width, height in ((1280, 720), (1024, 576), (736, 414)):
            self.dialog.resize(width, height)
            self.app.processEvents()
            self.assertLess(self.dialog.card.geometry().bottom(), self.dialog.theme_button.y())

    def test_password_pointer_toggle_keeps_focus_selection_and_cursor(self):
        self.dialog.environment.setCurrentIndex(self.dialog.environment.findData("cloud"))
        self.dialog.password.setText("密Ab123")
        QTest.mouseClick(self.dialog.password, Qt.MouseButton.LeftButton)
        self.dialog.password.setSelection(5, -3)
        selected = self.dialog.password.selectedText()
        cursor = self.dialog.password.cursorPosition()
        self.assertTrue(self.dialog.password.hasFocus())
        QTest.mouseClick(self.dialog.reveal, Qt.MouseButton.LeftButton)
        self.assertEqual(self.dialog.password.selectedText(), selected)
        self.assertEqual(self.dialog.password.cursorPosition(), cursor)
        self.assertTrue(self.dialog.password.hasFocus())
        QTest.mouseClick(self.dialog.reveal, Qt.MouseButton.LeftButton)
        self.assertEqual(self.dialog.password.selectedText(), selected)
        self.assertEqual(self.dialog.password.cursorPosition(), cursor)
        self.assertTrue(self.dialog.password.hasFocus())

    def test_interrupted_pointer_feedback_and_reduced_motion_busy_state(self):
        self.app.setProperty("reduceMotion", False)
        self.dialog.login.pressProgress = .4
        QTest.mousePress(self.dialog.login, Qt.MouseButton.LeftButton)
        self.assertAlmostEqual(self.dialog.login.press_animation.startValue(), .4)
        QTest.mouseRelease(self.dialog.login, Qt.MouseButton.LeftButton)
        self.dialog.theme_button.last_input = "pointer"
        self.dialog.set_theme("dark")
        self.dialog.theme_button.animation.setCurrentTime(70)
        position = self.dialog.theme_button.nightProgress
        self.dialog.set_theme("light")
        self.assertAlmostEqual(self.dialog.theme_button.animation.startValue(), position)
        self.app.setProperty("reduceMotion", True)
        self.dialog.set_theme("dark")
        self.assertEqual(self.dialog.theme_button.nightProgress, 1.)
        self.assertEqual(self.dialog.theme_button.animation.state(), QAbstractAnimation.State.Stopped)
        self.dialog.set_pending(True)
        self.assertFalse(self.dialog.login.isEnabled())
        self.assertFalse(self.dialog.login.busy_timer.isActive())
        self.assertIn("正在", self.dialog.login.text())
        self.dialog.set_pending(False)
        self.assertTrue(self.dialog.login.isEnabled())


if __name__ == "__main__":
    unittest.main()
