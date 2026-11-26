"""Exercise connection cancellation, per-field errors and event review feedback."""

from threading import Event
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from pc_manager.ui.dialogs import ConnectionDialog, EventDialog
from pc_manager.ui.theme import STYLE
from pc_manager.ui.window import Window


class DialogsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-dialog-test", "-platform", "offscreen"])
        cls.app.setStyleSheet(STYLE)

    def make_host(self):
        host = QWidget()
        host.busy = False
        self.addCleanup(self.dispose, host)
        return host

    @staticmethod
    def dispose(widget):
        # Destroy Qt widgets on the GUI thread before a subsequent test starts workers.
        widget.close()
        widget.deleteLater()
        QCoreApplication.sendPostedEvents(widget, QEvent.Type.DeferredDelete.value)

    def test_login_inline_validation_and_failed_authentication(self):
        host = self.make_host()
        host.open_connection = Mock()
        dialog = ConnectionDialog(host, None, None, prefer_cloud=True)
        self.addCleanup(self.dispose, dialog)
        dialog.show()
        dialog.submit()
        self.assertEqual([field.error.isVisible() for field in dialog.fields], [True, False, True, True])
        host.open_connection.assert_not_called()

        dialog.base.setText("https://test.example.org")
        dialog.ws.setText("ws://127.0.0.1:8765/api/v1/ws")
        dialog.username.setText("operator")
        dialog.password.setText("secret")
        dialog.submit()
        self.assertTrue(dialog.fields[1].error.isVisible())
        self.assertFalse(dialog.fields[0].error.isVisible())
        host.open_connection.assert_not_called()

        dialog.base.setText("http://unsecured.example.org")
        dialog.base.editingFinished.emit()
        self.assertTrue(dialog.fields[0].error.isVisible())
        dialog.base.setText("https://test.example.org")
        dialog.ws.clear()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.reveal.click()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Normal)
        dialog.reveal.click()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.submit()
        self.assertFalse(dialog.login.isEnabled())
        self.assertFalse(dialog.environment.isEnabled())
        self.assertTrue(dialog.cancel.isEnabled())
        failure = host.open_connection.call_args.kwargs["on_error"]
        failure("凭据错误（401 · AUTH_INVALID_CREDENTIALS）")
        self.assertTrue(dialog.login.isEnabled())
        self.assertEqual(dialog.username.text(), "operator")
        self.assertEqual(dialog.password.text(), "")
        self.assertTrue(dialog.fields[-1].error.isVisible())
        dialog.reject()
        self.assertTrue(host.open_connection.call_args.kwargs["canceled"].is_set())

    def test_environment_switch_clears_credentials_and_requires_login(self):
        host = self.make_host()
        host.open_connection = Mock()
        dialog = ConnectionDialog(host, None, None)
        self.addCleanup(self.dispose, dialog)
        dialog.show()
        self.assertFalse(dialog.addresses.isVisible())
        self.assertFalse(dialog.credentials.isVisible())
        self.assertEqual(dialog.environment.currentData(), "edge")
        dialog.submit()
        host.open_connection.assert_not_called()
        dialog.environment.setCurrentIndex(dialog.environment.findData("local"))
        self.assertTrue(dialog.credentials.isVisible())
        dialog.username.setText("test1")
        dialog.password.setText("fake input")
        dialog.reveal.click()
        dialog.environment.setCurrentIndex(dialog.environment.findData("cloud"))
        self.assertTrue(dialog.addresses.isVisible())
        self.assertEqual(dialog.username.text(), "")
        self.assertEqual(dialog.password.text(), "")
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)

    def test_canceled_candidate_connection_is_discarded(self):
        cancel = Event()
        window = Mock()
        old_connection = window.controller
        candidate = Mock()
        candidate.login.side_effect = lambda *_: cancel.set()

        def run(work, success=None, *_callbacks, **_settings):
            result = work()
            if success:
                success(result)

        window.run.side_effect = run
        success = Mock()
        with (
            patch("pc_manager.ui.window.CloudClient"),
            patch("pc_manager.ui.window.PcController", return_value=candidate),
            patch("pc_manager.ui.window.save_config") as save,
        ):
            Window.open_connection(window, Mock(), "operator", "secret", canceled=cancel, on_success=success)
        self.assertIs(window.controller, old_connection)
        candidate.refresh.assert_not_called()
        candidate.start_live.assert_not_called()
        save.assert_not_called()
        success.assert_not_called()
        window.close_session.assert_called_once_with(candidate, None)

    def test_event_feedback_dirty_pending_error_success_and_dismiss(self):
        host = self.make_host()
        host.role = "CARE_STAFF"
        host.controller = Mock()
        host.run = Mock()
        host.user_name = Mock(return_value="值班员")
        event = {
            "event_id": "some-event", "created_at": 1793703212123, "risk_level": "CRITICAL",
            "risk": 0.9, "room_name": "Room103", "result": "UNKNOWN",
        }
        dialog = EventDialog(host, event, None, back_label="返回事件列表")
        self.addCleanup(self.dispose, dialog)
        dialog.show()
        self.assertTrue(dialog.edit.isVisible())
        dialog.open_feedback()
        self.assertFalse(dialog.save_feedback.isEnabled())
        dialog.notes.setPlainText("过" * 2001)
        dialog.submit_feedback()
        self.assertTrue(dialog.notes_field.error.isVisible())
        host.run.assert_not_called()
        dialog.notes.setPlainText("已查看录像")
        dialog.submit_feedback()
        self.assertFalse(dialog.save_feedback.isEnabled())
        _, result, failed = host.run.call_args.args
        failed("Cloud 暂不可用")
        self.assertTrue(dialog.save_feedback.isEnabled())
        self.assertEqual(dialog.notes.toPlainText(), "已查看录像")
        dialog.submit_feedback()
        _, result, _ = host.run.call_args.args
        result({"result": "FALSE_ALARM", "notes": "已查看录像"})
        self.assertFalse(dialog.editor.isVisible())
        self.assertIn("误报", dialog.result.text())
        self.assertIn("已保存", dialog.feedback_message.text())
        dialog.play()
        _, playback, _ = host.run.call_args.args
        dialog.reject()
        with patch.object(dialog.media, "load") as load:
            playback({"url": "https://test.example.org/event.mp4"})
        load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
