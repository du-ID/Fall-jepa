"""Date-bounded operator analytics over the account's Cloud snapshot."""

import csv
from datetime import date, timedelta
from math import ceil
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDateEdit, QFileDialog, QHBoxLayout, QWidget

from . import theme
from .widgets import button, combo, label, lead_time, local_time, panel, parse_time


def event_date(record):
    timestamp = parse_time(record.get("created_at"))
    return timestamp.date() if timestamp else None


def segment(record):
    return record.get("room_name") or record.get("device_id") or "未知房间"


def in_range(record, start, end):
    day = event_date(record)
    return day is not None and start <= day <= end


def save_summary(window, start, end, rows):
    path, _ = QFileDialog.getSaveFileName(window, "导出处置统计", f"Fall-JEPA-{start}-{end}.csv", "CSV (*.csv)")
    if not path:
        return
    try:
        with Path(path).open("w", newline="", encoding="utf-8-sig") as output:
            writer = csv.writer(output)
            writer.writerow(("统计开始日期", "统计结束日期", "房间", "事件数", "预警", "高危", "活跃告警"))
            for room, *counts in rows:
                if room.lstrip().startswith(("=", "+", "-", "@")):
                    room = "'" + room
                writer.writerow((start, end, room, *counts))
    except OSError:
        window.inform("无法写入 CSV。请确认位置可写且文件已关闭。", "error")
    else:
        window.inform("已导出当前日期与房间范围的统计。")


class EventTrend(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.buckets = []

    def draw(self, start, end, events):
        self.buckets = []
        if events:
            days = (end - start).days + 1
            interval = ceil(days / 7)
            counts = [0] * ceil(days / interval)
            for event in events:
                counts[(event_date(event) - start).days // interval] += 1
            for index, count in enumerate(counts):
                left = start + timedelta(days=index * interval)
                right = min(left + timedelta(days=interval - 1), end)
                text = left.strftime("%m-%d") if left == right else f"{left:%m-%d}–{right:%m-%d}"
                self.buckets.append((text, count))
        self.setAccessibleName("事件数计数图，" + "，".join(f"{day} {count} 起" for day, count in self.buckets))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(theme.MUTED))
        if not self.buckets:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "此范围暂无事件。可调整日期或房间。")
            return
        plot = QRectF(44, 12, self.width() - 56, self.height() - 42)
        maximum = max(count for _, count in self.buckets)
        for tick in sorted({0, maximum // 2, maximum}):
            y = plot.bottom() - tick * plot.height() / maximum
            p.setPen(QColor(theme.BORDER))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QPointF(6, y + 4), str(tick))
        width = plot.width() / len(self.buckets)
        for index, (caption, count) in enumerate(self.buckets):
            left = plot.left() + index * width
            height = count * plot.height() / maximum
            p.fillRect(QRectF(left + width * .23, plot.bottom() - height, width * .54, height), QColor(theme.ACCENT))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(left, plot.bottom() + 8, width, 21), Qt.AlignmentFlag.AlignCenter, caption)


class Analytics:
    def __init__(self, window, layout):
        self.window = window
        self.table_data = []
        today = QDate.currentDate()
        controls = QHBoxLayout()
        controls.addWidget(label("日期", "muted"))
        self.period = combo([("today", "今天"), ("week", "最近 7 天"), ("month30", "最近 30 天"),
                             ("month", "本月"), ("custom", "自定义")])
        self.period.setAccessibleName("统计日期范围")
        controls.addWidget(self.period)
        self.start_label = label("起", "muted")
        self.end_label = label("止", "muted")
        self.start = self.date_field(today.addDays(-6), "开始日期")
        self.end = self.date_field(today, "结束日期")
        for widget in (self.start_label, self.start, self.end_label, self.end):
            controls.addWidget(widget)
        controls.addWidget(label("房间", "muted"))
        self.room = combo([])
        self.room.setAccessibleName("统计房间")
        controls.addWidget(self.room, 1)
        self.export_button = button("导出汇总 CSV", self.export)
        controls.addWidget(self.export_button)
        layout.addLayout(controls)
        self.metadata = label("", "muted")
        self.metadata.setWordWrap(True)
        layout.addWidget(self.metadata)
        self.archive_button = button("生成本机报告", self.window.pages.workspaces.archive_report)
        layout.addWidget(self.archive_button, 0, Qt.AlignmentFlag.AlignLeft)
        card, body = panel(margin=12, spacing=5)
        self.headline = label("", "section")
        self.headline.setWordWrap(True)
        body.addWidget(self.headline)
        body.addWidget(label("按日期统计事件数", "muted"))
        self.trend = EventTrend()
        body.addWidget(self.trend)
        layout.addWidget(card)
        self.period.setCurrentIndex(1)
        for field in (self.period, self.room):
            field.currentIndexChanged.connect(window.pages.render)
        for field in (self.start, self.end):
            field.dateChanged.connect(window.pages.render)

    @staticmethod
    def date_field(day, name):
        field = QDateEdit(day)
        field.setCalendarPopup(True)
        field.setDisplayFormat("yyyy-MM-dd")
        field.setAccessibleName(name)
        return field

    def date_range(self):
        value = self.period.currentData()
        today = date.today()
        if value == "custom":
            return self.start.date().toPython(), self.end.date().toPython()
        start = {
            "today": today,
            "week": today - timedelta(days=6),
            "month30": today - timedelta(days=29),
            "month": today.replace(day=1),
        }[value]
        return start, today

    def update(self, state):
        events, alarms = state.get("events", []), state.get("alarms", [])
        start, end = self.date_range()
        custom = self.period.currentData() == "custom"
        for widget in (self.start_label, self.start, self.end_label, self.end):
            widget.setVisible(custom)
        segments = sorted({segment(record) for record in (*events, *alarms)})
        if segments != getattr(self, "segments", None):
            self.segments = segments
            selection = self.room.currentData()
            with QSignalBlocker(self.room):
                self.room.clear()
                self.room.addItem("全部房间", None)
                for room in segments:
                    self.room.addItem(room, room)
                index = self.room.findData(selection)
                self.room.setCurrentIndex(max(index, 0))
        self.table_data = []
        self.export_button.setEnabled(False)
        self.archive_button.setEnabled(False)
        self.trend.setVisible(False)
        sync = state.get("diagnostics", {}).get("last_sync_at")
        self.metadata.setText(f"{start:%Y-%m-%d} 至 {end:%Y-%m-%d}（本地时间）  ·  最近同步 {local_time(sync)}")
        if start > end:
            self.headline.setText("开始日期应早于或等于结束日期。")
            return self.table_data
        if not sync:
            self.headline.setText("同步事件和告警后可查看统计。")
            return self.table_data
        room = self.room.currentData()
        scoped = [e for e in events if room is None or segment(e) == room]
        current = [e for e in scoped if in_range(e, start, end)]
        prior_end = start - timedelta(days=1)
        prior_start = prior_end - (end - start)
        previous = [e for e in scoped if in_range(e, prior_start, prior_end)]
        related = [a for a in alarms if (room is None or segment(a) == room) and in_range(a, start, end)]
        delta = len(current) - len(previous)
        comparison = f"较前一等长时段 {delta:+d} 起" if delta else "与前一等长时段持平"
        closed = sum(record.get("status") == "RESOLVED" for record in related)
        self.headline.setText(f"{len(current)} 起事件（{comparison}）  ·  {closed} 起告警已关闭  ·  平均提前量 {lead_time(current)}")
        self.trend.setVisible(True)
        self.trend.draw(start, end, current)
        groups = {}
        for e in current:
            counts = groups.setdefault(segment(e), [0, 0, 0, 0])
            counts[0] += 1
            counts[1] += e.get("risk_level") == "WARNING"
            counts[2] += e.get("risk_level") == "CRITICAL"
        for a in related:
            if a.get("status") != "RESOLVED":
                groups.setdefault(segment(a), [0, 0, 0, 0])[3] += 1
        self.table_data = [(room, (room, *values)) for room, values in sorted(groups.items())]
        self.export_button.setEnabled(bool(self.table_data))
        self.archive_button.setEnabled(bool(self.table_data))
        return self.table_data

    def export(self):
        if not self.table_data:
            return
        start, end = self.date_range()
        save_summary(self.window, start.isoformat(), end.isoformat(), [values for _, values in self.table_data])
