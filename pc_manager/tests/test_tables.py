"""Exercise record identity during refresh and discoverable empty results."""

from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pc_manager.ui.theme import STYLE
from pc_manager.ui.widgets import DataTable, TableCell


class DataTableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["pc-manager-tables", "-platform", "offscreen"])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def wait_for(self, condition, timeout=7):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            sleep(0.03)
        self.fail("等待列表加载超时")

    def test_sort_and_refresh_preserve_only_valid_selected_record(self):
        table = DataTable(["房间", "发生时间"], "告警列表")
        table.show()
        try:
            before = [
                ("room-1", ("Room101", TableCell("11-14 08:30:00", 20))),
                ("room-2", ("Room102", TableCell("11-13 17:00:00", 10))),
            ]
            table.set_records(before)
            table.select_id("room-2")
            self.assertEqual(table.current_id(), "room-2")

            header = table.horizontalHeader()
            at = QPoint(header.sectionViewportPosition(1) + 15, header.height() // 2)
            QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=at)
            self.assertEqual(table.item(0, 0).text(), "Room102")
            self.assertEqual(table.current_id(), "room-2")
            QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=at)
            self.assertEqual(table.item(0, 0).text(), "Room101")
            QTest.keyClick(table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.app.clipboard().text(), "Room102")

            replacement = ("room-3", ("Room103", TableCell("11-12 09:00:00", 5)))
            table.set_records([before[0], replacement])
            self.assertIsNone(table.current_id())
            self.assertFalse(table.selectionModel().hasSelection())
        finally:
            table.close()

    def test_pagination_and_column_controls_keep_record_identity(self):
        table = DataTable(["房间", "时间", "状态"], "告警列表")
        table.resize(185, 260)
        table.show()
        try:
            table.set_records([(i, (f"Room{i}", i, "待分派")) for i in range(60)])
            self.assertEqual(table.page_count(), 3)
            self.assertEqual(table.rowCount(), 25)
            table.select_id(55)
            self.assertEqual(table.current_id(), 55)
            self.assertEqual(table.rowCount(), 10)
            table.change_page(-1)
            self.assertIsNone(table.current_id())
            self.assertEqual(table.item(0, 0).text(), "Room25")
            table.horizontalHeader().moveSection(0, 1)
            self.assertEqual(table.horizontalHeader().visualIndex(0), 0)
            table.setColumnHidden(1, True)
            table.restore_columns()
            self.assertFalse(table.isColumnHidden(1))
            self.app.processEvents()
            scroll = table.horizontalScrollBar()
            self.assertGreater(scroll.maximum(), 0)
            scroll.setValue(scroll.maximum())
            self.assertTrue(table._frozen.isVisible())
            self.assertEqual(table._frozen.x(), table.viewport().x())
            self.assertEqual(table._frozen.columnWidth(0), table.columnWidth(0))
        finally:
            table.close()

    def test_search_discloses_no_match_and_can_reset(self):
        from pc_manager.ui.window import Window

        with patch("pc_manager.ui.window.load_config", return_value=None):
            window = Window()
        try:
            window.show()
            window.open_connection(None, "admin", "demo123", demo=True)
            self.wait_for(lambda: bool(window.controller))
            window.navigate("history")
            table = window.pages.tables["history"]
            status = window.pages.table_status["history"]
            search, _, risk, _ = window.pages.filters["history"]
            reset = window.pages.filter_reset["history"]
            total = table.rowCount()
            self.assertGreater(total, 0)
            self.assertEqual(status.text(), f"共 {total} 条")
            self.assertTrue(search.isClearButtonEnabled())
            self.assertFalse(window.pages.history_details.isEnabled())

            table.selectRow(0)
            self.assertTrue(window.pages.history_details.isEnabled())
            search.setText("不存在的房间")
            self.assertEqual(table.rowCount(), 0)
            self.assertIn("没有匹配的记录", status.text())
            self.assertIn(f"0 / {total}", status.text())
            self.assertIsNone(table.current_id())
            self.assertFalse(window.pages.history_details.isEnabled())
            self.assertTrue(reset.isEnabled())

            risk.setCurrentIndex(1)
            reset.click()
            self.assertEqual(search.text(), "")
            self.assertEqual(risk.currentIndex(), 0)
            self.assertEqual(table.rowCount(), total)
            self.assertFalse(reset.isEnabled())
        finally:
            window.close()
            self.wait_for(lambda: not window.isVisible())


if __name__ == "__main__":
    unittest.main()
