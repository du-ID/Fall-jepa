from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDateEdit, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLineEdit, QMenu, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

CLIPS = {"recording": "录像中", "saved": "已保存", "partial": "片段不完整",
         "failed": "保存失败", "interrupted": "录像中断"}


def time_label(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S")


def csv_save(parent, filename, headings, rows):
    path, _ = QFileDialog.getSaveFileName(parent, "导出 CSV", filename, "CSV 文件 (*.csv)")
    if not path:
        return False
    with Path(path).open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(headings)
        writer.writerows(rows)
    return True


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().hide()
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def fill(widget, values):
    widget.setRowCount(len(values))
    for row, fields in enumerate(values):
        for column, value in enumerate(fields):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(str(value))
            widget.setItem(row, column, cell)


def date_range_controls(layout, initial_days):
    today = QDate.currentDate()
    controls = QHBoxLayout()
    from PySide6.QtWidgets import QLabel
    start, end = QDateEdit(today.addDays(-initial_days)), QDateEdit(today)
    for title, widget in (("开始日期", start), ("结束日期", end)):
        caption = QLabel(title)
        caption.setBuddy(widget)
        controls.addWidget(caption)
        widget.setAccessibleName(title)
        widget.setCalendarPopup(True)
        widget.setDisplayFormat("yyyy-MM-dd")
        controls.addWidget(widget)
    controls.addStretch()
    layout.addLayout(controls)
    return start, end


def dates(start, end):
    first = start.date().toPython()
    last = end.date().toPython()
    if first > last:
        raise ValueError("开始日期应早于或等于结束日期")
    return tuple(round(datetime.combine(value, datetime.min.time()).timestamp() * 1000)
                 for value in (first, last + timedelta(days=1)))


class EventPage(QWidget):
    def __init__(self, service, heading, make_label, operator, *, notifications=False):
        super().__init__()
        self.service = service
        self.make_label = make_label
        self.operator = operator
        self.notifications = notifications
        self.page = 0
        self.records = []
        self.total = 0
        self.filters = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("搜索事件、摄像头 ID 或模型")
        self.find.setAccessibleName("搜索事件")
        self.find.setClearButtonEnabled(True)
        top.addWidget(self.find, 2)
        self.status = QComboBox()
        self.status.setAccessibleName("按录像状态筛选")
        self.status.addItem("全部录像状态", "")
        for key, name in CLIPS.items():
            self.status.addItem(name, key)
        top.addWidget(self.status)
        self.order = QComboBox()
        self.order.setAccessibleName("排序")
        for title, key in (("最近发生", "recent"), ("最早发生", "oldest"), ("风险从高到低", "risk")):
            self.order.addItem(title, key)
        top.addWidget(self.order)
        layout.addLayout(top)
        filters = QHBoxLayout()
        clear = QPushButton("重置筛选")
        clear.clicked.connect(self.clear)
        filters.addWidget(clear)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        filters.addWidget(refresh)
        columns = QPushButton("显示列")
        menu = QMenu(columns)
        columns.setMenu(menu)
        filters.addWidget(columns)
        filters.addStretch()
        if notifications:
            read = QPushButton("全部标为已读")
            read.clicked.connect(self.read_all)
            filters.addWidget(read)
        else:
            export = QPushButton("导出本页")
            export.clicked.connect(self.export)
            filters.addWidget(export)
        layout.addLayout(filters)
        self.banner = make_label("", "muted", True)
        layout.addWidget(self.banner)
        self.summary = self.banner
        self.table = table(["时间", "严重风险", "录像", "云端关联", "阅读状态"])
        self.table.setAccessibleName(heading)
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setFirstSectionMovable(False)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self.sort_header)
        for index in range(1, self.table.columnCount()):
            action = menu.addAction(self.table.horizontalHeaderItem(index).text())
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(lambda visible, column=index: self.table.setColumnHidden(column, not visible))
        self.table.cellDoubleClicked.connect(lambda *_: self.open_current())
        self.table.itemSelectionChanged.connect(self.selection)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.detail = QPushButton("查看详情")
        self.detail.clicked.connect(self.open_current)
        bottom.addWidget(self.detail)
        if notifications:
            self.toggle_read = QPushButton("切换已读状态")
            self.toggle_read.clicked.connect(self.toggle_selected)
            bottom.addWidget(self.toggle_read)
        bottom.addStretch()
        self.size = QComboBox()
        self.size.setAccessibleName("每页条数")
        for count in (15, 25, 50):
            self.size.addItem(f"{count} 条 / 页", count)
        self.size.setCurrentIndex(1)
        self.previous = QPushButton("上一页")
        self.next = QPushButton("下一页")
        self.previous.clicked.connect(lambda: self.move(-1))
        self.next.clicked.connect(lambda: self.move(1))
        for widget in (self.size, self.previous, self.next):
            bottom.addWidget(widget)
        layout.addLayout(bottom)
        self.search_timer = QTimer(self, interval=200, singleShot=True)
        self.search_timer.timeout.connect(self.filtered)
        self.find.textChanged.connect(lambda: self.search_timer.start())
        for selector in (self.status, self.order, self.size):
            selector.currentIndexChanged.connect(self.filtered)
        self.selection()

    def clear(self):
        self.find.clear()
        self.status.setCurrentIndex(0)
        self.order.setCurrentIndex(0)
        self.filtered()

    def sort_header(self, column):
        if column == 0:
            self.order.setCurrentIndex(1 if self.order.currentData() == "recent" else 0)
        elif column == 1:
            self.order.setCurrentIndex(2)

    def filtered(self):
        self.page = 0
        self.refresh()

    def move(self, direction):
        self.page += direction
        self.refresh()

    def refresh(self):
        if not self.operator():
            return
        size = self.size.currentData()
        self.filters = dict(search=self.find.text().strip(), clip=self.status.currentData(), order=self.order.currentData())
        old = self.table.currentRow()
        selected = self.records[old]["event_id"] if self.table.selectedItems() and 0 <= old < len(self.records) else None
        try:
            records, total = self.service.store.query(**self.filters, limit=size, offset=self.page * size,
                                                      operator=self.operator())
            if self.page and not records:
                self.page = max(0, (total - 1) // size)
                records, total = self.service.store.query(**self.filters, limit=size, offset=self.page * size,
                                                           operator=self.operator())
        except Exception:
            self.records = []
            self.total = 0
            self.table.setRowCount(0)
            self.previous.setEnabled(False)
            self.next.setEnabled(False)
            self.banner.setText("无法读取本地事件。请检查数据目录或点击「刷新」重试。")
            self.selection()
            return
        self.records, self.total = records, total
        if records:
            self.banner.setText(f"显示 {self.page * size + 1}–{self.page * size + len(records)}，共 {total} 条")
        elif self.filters["search"] or self.filters["clip"]:
            self.banner.setText("没有匹配的记录。可重置筛选或尝试其他关键字。")
        else:
            self.banner.setText("暂无风险通知。" if self.notifications else "暂无事件。启动监测后，严重风险记录会显示在这里。")
        self.table.clearSelection()
        fill(self.table, [[time_label(x["created_at"]), f'{x["risk"]:.1%}', CLIPS.get(x["clip_status"], x["clip_status"]),
                           "已关联" if x["media_synced"] else ("已上传" if x["object_key"] else "—"),
                           "已读" if x["seen"] else "未读"] for x in records])
        for index, record in enumerate(records):
            if record["event_id"] == selected:
                self.table.selectRow(index)
        self.previous.setEnabled(self.page > 0)
        self.next.setEnabled((self.page + 1) * size < total)
        self.selection()

    def selection(self):
        self.detail.setEnabled(bool(self.table.selectedItems()))
        if self.notifications:
            self.toggle_read.setEnabled(bool(self.table.selectedItems()))
            index = self.table.currentRow()
            if 0 <= index < len(self.records):
                self.toggle_read.setText("标为未读" if self.records[index]["seen"] else "标为已读")

    def toggle_selected(self):
        index = self.table.currentRow()
        if not self.table.selectedItems() or not 0 <= index < len(self.records):
            return
        record = self.records[index]
        update = self.service.store.mark_unread if record["seen"] else self.service.store.mark_seen
        try:
            update(self.operator(), record["event_id"])
            self.refresh()
        except Exception:
            self.banner.setText("无法保存已读状态，请检查数据目录。")

    def open_current(self):
        if self.table.selectedItems() and 0 <= self.table.currentRow() < len(self.records):
            self.show_detail(self.records[self.table.currentRow()])

    def open_event(self, event_id):
        rows, _ = self.service.store.query(search=event_id, limit=1, operator=self.operator())
        if rows:
            self.show_detail(rows[0])

    def show_detail(self, entry):
        self.service.store.mark_seen(self.operator(), entry["event_id"])
        dialog = QDialog(self)
        dialog.setWindowTitle("严重风险事件详情")
        dialog.setMinimumWidth(550)
        layout = QVBoxLayout(dialog)
        layout.addWidget(self.make_label("严重风险事件", "title"))
        form = QFormLayout()
        room = self.service.settings.room
        if room and room["camera_id"] == entry["camera_id"] and room["resident_id"] == entry.get("resident_id"):
            form.addRow("关联房间", self.make_label(room["name"], wrap=True))
            form.addRow("住户姓名", self.make_label(room["person"], wrap=True))
            form.addRow("责任护理员", self.make_label(room.get("caregiver") or "未设置", wrap=True))
        for title, value in (("发生时间", time_label(entry["created_at"])), ("风险评分", f'{entry["risk"]:.1%}'),
                             ("事件 ID", entry["event_id"]), ("摄像头 ID", entry["camera_id"]),
                             ("模型", entry["model_version"]), ("录像", CLIPS.get(entry["clip_status"], entry["clip_status"])),
                             ("云端录像", entry["object_key"] or "尚无对象键")):
            field = self.make_label(value, wrap=True)
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(title, field)
        layout.addLayout(form)
        feedback = self.make_label("", "muted", True)
        layout.addWidget(feedback)
        actions = QHBoxLayout()
        video = entry["clip_path"]
        play = QPushButton("打开录像")
        play.setEnabled(bool(video and Path(video).is_file()))
        if not play.isEnabled():
            feedback.setText("事件录像尚不可用。")

        def open_clip():
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(video)):
                feedback.setText("无法打开系统播放器，可从节点数据目录查看录像。")

        play.clicked.connect(open_clip)
        copy = QPushButton("复制事件 ID")
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(entry["event_id"]), feedback.setText("已复制事件 ID。")))
        close = QPushButton("返回列表")
        close.clicked.connect(dialog.accept)
        for item in (play, copy, close):
            actions.addWidget(item)
        layout.addLayout(actions)
        dialog.exec()
        self.refresh()

    def read_all(self):
        try:
            self.service.store.mark_seen(self.operator())
            self.refresh()
        except Exception:
            self.banner.setText("无法保存已读状态，请检查数据目录。")

    def export(self):
        try:
            if csv_save(self, "fall-jepa-events.csv", ("时间", "事件 ID", "摄像头 ID", "风险", "录像状态", "模型"),
                        [(time_label(x["created_at"]), x["event_id"], x["camera_id"], x["risk"],
                          CLIPS.get(x["clip_status"], x["clip_status"]), x["model_version"]) for x in self.records]):
                self.banner.setText("已导出当前页的筛选结果。")
        except OSError:
            self.banner.setText("导出失败。请选择可写入的位置。")


class ReportPage(QWidget):
    def __init__(self, service, make_label):
        super().__init__()
        self.service = service
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.start, self.end = date_range_controls(layout, 6)
        self.summary = make_label("", "muted", True)
        layout.addWidget(self.summary)
        self.table = table(["日期", "严重风险事件", "已保存录像", "已同步录像"])
        self.table.setAccessibleName("按日聚合的事件报表")
        layout.addWidget(self.table, 1)
        export = QPushButton("导出当前报表")
        export.clicked.connect(self.export)
        layout.addWidget(export, 0, Qt.AlignmentFlag.AlignLeft)
        self.start.dateChanged.connect(self.refresh)
        self.end.dateChanged.connect(self.refresh)

    def refresh(self):
        try:
            self.rows = self.service.store.daily_summary(*dates(self.start, self.end))
        except ValueError as error:
            self.rows = []
            self.summary.setText(str(error))
        except Exception:
            self.rows = []
            self.summary.setText("无法加载报表，请检查本地数据后调整日期重试。")
        else:
            total = sum(row["events"] for row in self.rows)
            self.summary.setText(f"共 {total} 条事件，{len(self.rows)} 天有记录。" if total else "所选日期内暂无事件。")
        fill(self.table, [tuple(row.values()) for row in self.rows])
        maximum = max((row["events"] for row in self.rows), default=1)
        for index, row in enumerate(self.rows):
            bar = QProgressBar()
            bar.setRange(0, maximum)
            bar.setValue(row["events"])
            bar.setFormat(str(row["events"]))
            bar.setAccessibleName(f"{row['day']} 严重风险事件数量")
            self.table.setCellWidget(index, 1, bar)

    def export(self):
        try:
            if csv_save(self, "fall-jepa-report.csv", ("日期", "严重风险事件", "已保存录像", "已同步录像"),
                        [tuple(row.values()) for row in self.rows]):
                self.summary.setText("已导出所选日期范围。")
        except OSError:
            self.summary.setText("导出失败。请选择可写入的位置。")
