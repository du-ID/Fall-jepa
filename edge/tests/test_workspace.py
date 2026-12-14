import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from edge.app import EdgeService
from edge.config import Settings, SourceConfig
from edge.ui import EdgeWindow, PAGES


class WorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication(["edge-workspace"])

    def setUp(self):
        self.directory = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.service = EdgeService(Settings(self.root))
        self.addCleanup(self.service.close)
        self.window = EdgeWindow(self.service, open_instance=lambda name: None)
        self.addCleanup(self.window.close)
        self.window.show()
        self.qt.processEvents()

    def login(self, name="test11"):
        self.window.login.username.setText(name)
        self.window.login.password.setText("123456")
        QTest.keyClick(self.window.login.password, Qt.Key.Key_Return)
        self.qt.processEvents()
        self.assertEqual(self.window.operator, name)

    def test_login_route_visibility_and_account_scope(self):
        window = self.window
        window.login.submit.click()
        self.assertTrue(window.login.error.isVisible())
        self.assertFalse(self.service.started)
        self.login()
        self.assertEqual(window.active_page, "overview")
        window.edit_account()
        window.name_field.setText("𠮷" * 9)
        window.save_account()
        self.assertTrue(window.name_error.text())
        window.name_field.setText("夜班<值守>&A")
        window.save_account()
        window.edit_account()
        window.name_field.setText("未保存")
        window.navigate("events")
        window.sign_out()
        self.assertFalse(window.shell.isVisible())
        self.assertFalse(window.overview_timer.isActive())
        self.assertFalse(window.monitor.timer.isActive())
        self.assertEqual(Settings(self.root).display_name("test11"), "夜班<值守>&A")
        self.login("test12")
        self.assertEqual(window.display_name, "test12")

    def test_both_themes_rail_width_and_monitor_lifecycle(self):
        window = self.window
        self.login()
        for dark in (False, True):
            if window.dark != dark:
                window.change_theme()
            for expanded in (False, True):
                if window.expanded != expanded:
                    window.change_rail()
                for key, name, _ in PAGES:
                    window.navigation[key].click()
                    self.qt.processEvents()
                    self.assertEqual(window.rail.width(), 208 if expanded else 68)
                    self.assertEqual(window.title.text(), name)
                    self.assertEqual(window.contents.currentWidget(), window.pages[key])
                    self.assertEqual(window.monitor.timer.isActive(), key == "monitor")
                    self.assertEqual(window.overview_timer.isActive(), key == "overview")
                    self.assertLessEqual(abs(window.root_pages.width() * 9 - window.root_pages.height() * 16), 8)
        self.assertEqual(Settings(self.root).values["appearance"], {"dark": True, "expanded": True})

    def test_room_editor_retains_ids_and_keeps_private_fields_off_relay(self):
        self.login()
        window = self.window
        original = self.service.settings.identity
        window.edit_room()
        fields = window.room_editor.fields
        fields["name"].setText("房间 A<1> & 值守")
        fields["person"].setText("住户甲")
        fields["caregiver"].setText("值班人员")
        fields["note"].setPlainText("多行\n本地备注")
        window.room_editor.commit()
        window.edit_room()
        fields["caregiver"].clear()
        window.room_editor.commit()
        window.edit_room()
        fields["name"].setText("未保存的名称")
        window.return_to_page()
        restored = Settings(self.root)
        self.assertEqual(restored.identity, original)
        self.assertEqual(restored.room["name"], "房间 A<1> & 值守")
        self.assertEqual(restored.room["caregiver"], "")
        self.assertEqual(restored.room["note"], "多行\n本地备注")
        heartbeat = self.service.relay_heartbeat()
        self.assertEqual(heartbeat["room_name"], restored.room["name"])
        self.assertNotIn("住户甲", str(heartbeat))
        self.assertNotIn("本地备注", str(heartbeat))
        another = self.root / "instances" / "cam-2"
        restored.create_instance(another)
        self.assertEqual(Settings(another).room, {})

    def test_broken_model_releases_waiting_file_source(self):
        clip = self.root / "never-opened.mp4"
        clip.touch()
        with patch("edge.app.InferenceWorker") as worker, self.assertLogs("edge", level="ERROR"):
            worker.return_value.start.side_effect = RuntimeError("model missing")
            self.service.change_source(SourceConfig("file", str(clip)))
            self.assertTrue(self.service.idle.wait(8))
            self.assertEqual(worker.return_value.start.call_count, 3)
        self.assertEqual(self.service.get_state()["inference"], "error")
        self.assertTrue(self.service.capture_done.is_set())
