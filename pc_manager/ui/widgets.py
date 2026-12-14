"""Reusable Qt widgets and presentation formatting."""

from datetime import datetime, timezone
from dataclasses import dataclass
from html import escape
from statistics import mean

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import theme


RISK = {
    "SAFE": ("安全", theme.GREEN),
    "WARNING": ("预警", theme.AMBER),
    "CRITICAL": ("高危", theme.RED),
    "OFFLINE": ("离线", theme.MUTED),
    "UNKNOWN": ("未知", theme.MUTED),
}
STATUS = {
    "NEW": "待分派", "ASSIGNED": "已分派", "ACKNOWLEDGED": "已确认",
    "IN_PROGRESS": "处理中", "RESOLVED": "已关闭",
}
DEVICE = {
    "ONLINE": "在线", "OFFLINE": "离线", "DEGRADED": "运行降级",
    "ERROR": "设备故障", "UNKNOWN": "未知",
}
RESULT = {
    "CONFIRMED_FALL": "确认跌倒", "NEAR_FALL": "接近跌倒",
    "FALSE_ALARM": "误报", "NO_PERSON": "无人员",
    "DEVICE_ERROR": "设备错误", "UNKNOWN": "待确认",
}
ROLE = {
    "SYSTEM_ADMIN": "系统管理员", "ORGANIZATION_ADMIN": "机构管理员",
    "CARE_STAFF": "护理人员", "VIEWER": "观察员", "FAMILY": "家属",
}
ADMINS = {"SYSTEM_ADMIN", "ORGANIZATION_ADMIN"}
OPERATORS = ADMINS | {"CARE_STAFF"}


def label(text="", kind=""):
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setProperty("kind", kind)
    return widget


def button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(callback)
    return widget


def panel(name="panel", margin=16, spacing=12):
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return frame, layout


def combo(options):
    field = QComboBox()
    for value, text in options:
        field.addItem(text, value)
    return field


def parse_time(value):
    if type(value) is not int or value < 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).astimezone()
    except (OverflowError, OSError, ValueError):
        return None


def local_time(value, pattern="%m-%d %H:%M:%S"):
    timestamp = parse_time(value)
    return timestamp.strftime(pattern) if timestamp else "—"


def pct(value):
    return f"{value:.0%}" if isinstance(value, (int, float)) and 0 <= value <= 1 else "—"


def lead_time(events):
    values = [event.get("lead_time_ms") for event in events if event.get("result") == "CONFIRMED_FALL"]
    valid = [value for value in values if isinstance(value, (float, int)) and value >= 0]
    return f"{mean(valid) / 1000:.2f} s" if valid else "—"


def risk_badge(level):
    name, _ = RISK.get(level, RISK["UNKNOWN"])
    widget = label(f"●  {name}", "status")
    widget.setProperty("riskLevel", level if level in RISK else "UNKNOWN")
    return widget


@dataclass(frozen=True)
class TableCell:
    """Display a localized value while keeping its native sort key."""

    value: object
    sort_key: object


def _sort_value(cell):
    value = cell.sort_key if isinstance(cell, TableCell) else cell
    if isinstance(value, (int, float)):
        return 0, value
    return 1, str(value).casefold()


class DataTable(QTableWidget):
    rendered = Signal()

    def __init__(self, headings, name):
        super().__init__(0, len(headings))
        self.setAccessibleName(name)
        self.setAccessibleDescription("方向键浏览，Ctrl+C 复制当前单元格。")
        self._records = ()
        self._sort_column = None
        self._sort_descending = False
        self._page = 0
        self._page_size = 25
        self._frozen = None
        self.setHorizontalHeaderLabels(headings)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(72)
        header.setDefaultSectionSize(116)
        header.setStretchLastSection(True)
        header.setSectionsClickable(True)
        header.setSectionsMovable(True)
        header.sectionClicked.connect(self.sort_column)
        header.sectionMoved.connect(self.keep_first_column)
        header.sectionResized.connect(self.update_frozen)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(38)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setSelectionMode(self.SelectionMode.SingleSelection)
        self.setSelectionBehavior(self.SelectionBehavior.SelectRows)
        self.setEditTriggers(self.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.horizontalScrollBar().valueChanged.connect(self.update_frozen)

    def controls(self):
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        previous = button("上一页", lambda: self.change_page(-1))
        following = button("下一页", lambda: self.change_page(1))
        current = label("", "muted")
        columns = QPushButton("显示列")
        menu = QMenu(columns)
        columns.setMenu(menu)
        page_size = combo([(25, "每页 25 条"), (50, "每页 50 条"), (100, "每页 100 条")])
        page_size.setAccessibleName("表格每页条数")
        page_size.currentIndexChanged.connect(lambda _: self.change_page_size(page_size.currentData()))

        def menu_items():
            menu.clear()
            for i in range(1, self.columnCount()):
                action = menu.addAction(self.horizontalHeaderItem(i).text())
                action.setCheckable(True)
                action.setChecked(not self.isColumnHidden(i))
                action.toggled.connect(lambda checked, col=i: self.setColumnHidden(col, not checked))
            menu.addSeparator()
            menu.addAction("恢复列布局", self.restore_columns)

        menu.aboutToShow.connect(menu_items)
        layout.addWidget(columns)
        layout.addStretch()
        for control in (page_size, previous, current, following):
            layout.addWidget(control)

        def refresh_controls():
            pages = self.page_count()
            current.setText(f"第 {self._page + 1} / {pages} 页")
            previous.setEnabled(self._page > 0)
            following.setEnabled(self._page + 1 < pages)

        self.rendered.connect(refresh_controls)
        refresh_controls()
        return bar

    def restore_columns(self):
        header = self.horizontalHeader()
        with QSignalBlocker(header):
            for i in range(self.columnCount()):
                self.setColumnHidden(i, False)
                header.moveSection(header.visualIndex(i), i)
        self.update_frozen()

    def keep_first_column(self, *_):
        header = self.horizontalHeader()
        if header.visualIndex(0) != 0:
            with QSignalBlocker(header):
                header.moveSection(header.visualIndex(0), 0)
        self.update_frozen()

    def page_count(self):
        return max(1, (len(self._records) + self._page_size - 1) // self._page_size)

    def change_page_size(self, size):
        if size == self._page_size:
            return
        self._page = self._page * self._page_size // size
        self._page_size = size
        self._render(keep_scroll=False)

    def change_page(self, direction):
        target = self._page + direction
        if 0 <= target < self.page_count():
            self._page = target
            self.selectionModel().clear()
            self._render(keep_scroll=False)

    def set_records(self, records):
        self._records = tuple(records)
        self._render(keep_scroll=True)

    def sort_column(self, column):
        self._sort_descending = column == self._sort_column and not self._sort_descending
        self._sort_column = column
        header = self.horizontalHeader()
        header.setSortIndicator(column, Qt.SortOrder.DescendingOrder if self._sort_descending
                                else Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorShown(True)
        self._render(keep_scroll=False)

    def ordered_records(self):
        records = self._records
        if self._sort_column is not None:
            column = self._sort_column
            present = []
            missing = []
            for entry in records:
                cell = entry[1][column]
                value = cell.sort_key if isinstance(cell, TableCell) else cell
                (missing if value is None else present).append(entry)
            present.sort(key=lambda entry: _sort_value(entry[1][column]), reverse=self._sort_descending)
            records = present + missing
        return records

    def _render(self, *, keep_scroll):
        records = self.ordered_records()
        selected = self.current_id()
        if selected is not None:
            index = next((i for i, (key, _) in enumerate(records) if key == selected), None)
            if index is not None:
                self._page = index // self._page_size
        self._page = min(self._page, self.page_count() - 1)
        start = self._page * self._page_size
        if self._page_size:
            records = records[start:start + self._page_size]
        old_column = self.currentColumn()
        if old_column < 0 or self.isColumnHidden(old_column):
            old_column = 0
        scrollbar = self.verticalScrollBar()
        top = scrollbar.value()
        self.setUpdatesEnabled(False)
        try:
            with QSignalBlocker(self):
                self.selectionModel().clear()
                self.setRowCount(len(records))
                for row, (key, cells) in enumerate(records):
                    for col, value in enumerate(cells):
                        if isinstance(value, TableCell):
                            value = value.value
                        text = str(value if value is not None else "—")
                        item = QTableWidgetItem(text)
                        if value is not None:
                            item.setToolTip(f"<span>{escape(text)}</span>")
                        if col == 0:
                            item.setData(Qt.ItemDataRole.UserRole, key)
                        self.setItem(row, col, item)
                    if selected is not None and key == selected:
                        self.setCurrentCell(row, old_column)
                if keep_scroll:
                    scrollbar.setValue(top)
                elif self.currentRow() < 0:
                    scrollbar.setValue(0)
        finally:
            self.setUpdatesEnabled(True)
        if self.current_id() != selected:
            self.itemSelectionChanged.emit()
        self.rendered.emit()
        self.update_frozen()

    def select_id(self, identifier):
        for index, (key, _) in enumerate(self.ordered_records()):
            if key != identifier:
                continue
            page, row = divmod(index, self._page_size)
            if page != self._page:
                self.selectionModel().clear()
                self._page = page
                self._render(keep_scroll=False)
            self.selectRow(row)
            break

    def update_frozen(self, *_):
        offset = self.horizontalScrollBar().value()
        visible = offset > 0 and not self.isColumnHidden(0)
        if visible and self._frozen is None:
            view = self._frozen = QTableView(self)
            view.setObjectName("frozenTable")
            view.setModel(self.model())
            view.setSelectionModel(self.selectionModel())
            view.setSelectionBehavior(self.SelectionBehavior.SelectRows)
            view.setSelectionMode(self.SelectionMode.SingleSelection)
            view.setEditTriggers(self.EditTrigger.NoEditTriggers)
            view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            view.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)
            view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            view.verticalHeader().hide()
            view.verticalHeader().setDefaultSectionSize(self.verticalHeader().defaultSectionSize())
            view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
            view.horizontalHeader().setSectionsClickable(True)
            view.horizontalHeader().sectionClicked.connect(self.sort_column)
            view.activated.connect(lambda index: self.itemActivated.emit(self.itemFromIndex(index)))
            view.setAlternatingRowColors(True)
            view.setShowGrid(False)
            for i in range(1, self.columnCount()):
                view.setColumnHidden(i, True)
            self.verticalScrollBar().valueChanged.connect(view.verticalScrollBar().setValue)
            view.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
            self.viewport().stackUnder(view)
        if self._frozen is not None:
            self._frozen.setVisible(visible)
            if visible:
                self._frozen.setColumnWidth(0, self.columnWidth(0))
                self._frozen.setGeometry(self.viewport().x(), self.horizontalHeader().y(), self.columnWidth(0),
                                         self.horizontalHeader().height() + self.viewport().height())
                self._frozen.verticalScrollBar().setValue(self.verticalScrollBar().value())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_frozen()

    def scrollTo(self, index, hint=QTableView.ScrollHint.EnsureVisible):
        scroll = self.horizontalScrollBar()
        original = scroll.value()
        super().scrollTo(index, hint)
        if index.column() == 0 and original:
            scroll.setValue(original)
        elif index.column() > 0 and scroll.value():
            left = self.visualRect(index).left()
            if left < self.columnWidth(0):
                scroll.setValue(scroll.value() + left - self.columnWidth(0))

    def current_id(self):
        if not self.selectionModel().hasSelection():
            return None
        item = self.item(self.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy) and self.currentItem():
            QApplication.clipboard().setText(self.currentItem().text())
            return
        super().keyPressEvent(event)


class RiskCurve(QWidget):
    def __init__(self, points):
        super().__init__()
        self.points = [
            point for point in points
            if isinstance(point.get("risk"), (float, int)) and 0 <= point["risk"] <= 1
        ]
        self.setMinimumHeight(156)
        self.setAccessibleName("跌倒风险曲线，纵轴 0 至 100%")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(QFont("Microsoft YaHei UI", 9))
        plot = QRectF(42, 17, self.width() - 63, self.height() - 45)
        for value in (1, .75, .5, .25, 0):
            y = plot.bottom() - value * plot.height()
            painter.setPen(QColor(theme.BORDER))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QPointF(3, y + 4), f"{value:.0%}")
        if not self.points:
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "暂无风险采样")
            return
        points = self.points
        times = [parse_time(p.get("inferred_at")) for p in points]
        seconds = [(time - times[0]).total_seconds() for time in times] if all(times) else []
        if seconds and seconds == sorted(seconds) and seconds[-1] > 0:
            ratios = [second / seconds[-1] for second in seconds]
        else:
            ratios = [i / max(1, len(points) - 1) for i in range(len(points))]
        coords = [
            QPointF(plot.left() + ratio * plot.width(), plot.bottom() - point["risk"] * plot.height())
            for ratio, point in zip(ratios, points)
        ]
        pen = QPen(QColor(theme.ACCENT), 2.5)
        painter.setPen(pen)
        for start, end in zip(coords, coords[1:]):
            painter.drawLine(start, end)
        painter.setBrush(QColor(theme.ACCENT))
        for point in coords:
            painter.drawEllipse(point, 2.5, 2.5)
        painter.setPen(QColor(theme.MUTED))
        painter.drawText(QPointF(plot.left(), plot.bottom() + 20), local_time(points[0].get("inferred_at"), "%H:%M:%S"))
        if len(points) > 1:
            painter.drawText(QPointF(plot.right() - 54, plot.bottom() + 20), local_time(points[-1].get("inferred_at"), "%H:%M:%S"))
