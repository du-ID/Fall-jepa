"""Validate the revised notification and analytics workflows with Mock Cloud."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from pc_manager.ui.notifications import NotificationsDialog
from pc_manager.ui.theme import STYLE
from pc_manager.ui.window import Window
from pc_manager.ui.workspace import SearchDialog
from pc_manager.ui.workspace_store import WorkspaceStore


class WorkspaceUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-manager-test", "-platform", "offscreen"])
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
        storage = TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(storage.cleanup)
        self.window.pages.workspaces.store = WorkspaceStore(Path(storage.name))
        self.window.open_connection(None, "admin", "demo123", demo=True)
        self.wait_for(lambda: self.window.state.get("diagnostics", {}).get("websocket") == "ONLINE")

    def tearDown(self):
        self.window.close()
        self.wait_for(lambda: self.window.closing)

    def test_new_alarm_notification_and_sign_out(self):
        window = self.window
        window.show_notifications()
        dialog = window.findChild(NotificationsDialog)
        self.assertIsNotNone(dialog)
        dialog.mark_all()
        self.assertEqual(window.notifications.unread, 0)
        self.assertNotIn("未读", window.notification_button.text())
        window.mock.set_scenario("new_alarm")
        self.wait_for(lambda: window.notifications.unread == 1)
        self.assertIn("1 未读", window.notification_button.text())
        dialog.items.setCurrentRow(0)
        dialog.open_alarm()
        self.assertEqual(window.page, "alarms")
        self.assertIsNotNone(window.pages.tables["alarms"].current_id())
        self.assertEqual(window.notifications.unread, 0)
        window.sign_out()
        self.assertFalse(window.state)
        self.assertFalse(window.notification_button.isEnabled())
        self.assertFalse(window.isVisible())
        self.assertTrue(window.login_dialog.isVisible())

    def test_analytics_range_and_aggregate_export(self):
        window = self.window
        window.navigate("analytics")
        analysis = window.pages.analytics
        self.assertTrue(analysis.trend.buckets)
        analysis.room.setCurrentIndex(analysis.room.findData("Room103"))
        self.assertTrue(analysis.table_data)
        self.assertEqual({record[0] for record in analysis.table_data}, {"Room103"})
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            target = Path(directory) / "summary.csv"
            with patch("pc_manager.ui.analytics.QFileDialog.getSaveFileName", return_value=(str(target), "CSV")):
                analysis.export()
            with target.open(encoding="utf-8-sig", newline="") as source:
                _, *rows = csv.reader(source)
            self.assertEqual({row[2] for row in rows}, {"Room103"})
            self.assertTrue(all(row[3].isdigit() for row in rows))
        analysis.period.setCurrentIndex(analysis.period.findData("custom"))
        analysis.start.setDate(QDate.currentDate().addDays(2))
        self.assertIn("开始日期", analysis.headline.text())
        self.assertFalse(analysis.export_button.isEnabled())

    def test_onboarding_board_search_reports_and_preferences(self):
        window = self.window
        workspaces = window.pages.workspaces
        self.assertTrue(workspaces.onboarding.isVisible())
        workspaces.dismiss_onboarding()
        self.assertFalse(workspaces.onboarding.isVisible())
        self.assertTrue(workspaces.store.load(workspaces.owner)["onboarding_seen"])

        window.navigate("board")
        self.assertIn("1", workspaces.board["NEW"][0].text())
        window.navigate("activity")
        self.assertGreater(workspaces.activity_table.rowCount(), 0)
        window.show_search()
        search = window.findChild(SearchDialog)
        search.types.setCurrentIndex(search.types.findData("alarms"))
        search.field.setText("Room103")
        self.assertGreater(search.results.rowCount(), 0)
        search.results.selectRow(0)
        search.open_current()
        self.assertEqual(window.page, "alarms")

        window.navigate("analytics")
        workspaces.archive_report()
        self.assertEqual(window.page, "reports")
        self.assertIsNotNone(workspaces.selected_report())
        report = workspaces.store.load(workspaces.owner)["reports"][0]
        self.assertTrue(report["rows"])
        self.assertIn("事件", report["summary"])
        window.navigate("diagnostics")
        workspaces.warning_alerts.setChecked(False)
        workspaces.update_preferences()
        self.assertFalse(workspaces.notification_allowed({"risk_level": "WARNING"}))
        self.assertTrue(workspaces.notification_allowed({"risk_level": "CRITICAL"}))

        window.navigate("help")
        workspaces.help_search.setText("录像")
        self.assertGreater(workspaces.help_articles.count(), 0)
