from __future__ import annotations

from datetime import datetime
from hmac import compare_digest
import sqlite3

import cv2
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QWizard, QWizardPage,
)

from . import VERSION
from .config import SourceConfig
from .ui_records import EventPage, ReportPage, csv_save, date_range_controls, dates, fill, table, time_label

BG, PANEL, INSET = "#101922", "#182632", "#13212C"
LINE, TEXT, MUTED, ACCENT = "#324651", "#F0F6F6", "#ACBDC4", "#87DBD1"
GREEN, AMBER, RED = "#77E3BE", "#F6C574", "#FFA5A1"
COLORS = {"SAFE": GREEN, "WARNING": AMBER, "CRITICAL": RED}
STYLE = f"""
QWidget {{ color:{TEXT}; font-family:'Microsoft YaHei UI'; font-size:13px; }}
QMainWindow, QDialog, QWidget#workspace, QStackedWidget {{ background:{BG}; }}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color:{MUTED}; }}
QLabel[role="title"] {{ font-size:25px; font-weight:700; }}
QLabel[role="section"] {{ font-size:16px; font-weight:700; }}
QLabel[role="brand"] {{ font-family:'Segoe UI'; font-size:20px; font-weight:700; color:{ACCENT}; }}
QLabel[role="score"] {{ font-family:'Segoe UI'; font-size:36px; font-weight:700; }}
QFrame#topbar {{ background:#12202A; border-bottom:1px solid {LINE}; }}
QFrame#navigation {{ background:#12202A; border-right:1px solid {LINE}; }}
QPushButton#nav {{ text-align:left; background:transparent; border:2px solid transparent; }}
QPushButton#nav:checked {{ background:#203D43; color:{ACCENT}; }}
QPushButton#nav:hover {{ background:#253943; }}
QPushButton#nav:focus {{ border-color:{ACCENT}; }}
QLabel[role="error"] {{ color:{RED}; }}
QLabel[role="hint"] {{ color:{ACCENT}; }}
QFrame#panel {{ background:{PANEL}; border:1px solid {LINE}; border-radius:10px; }}
QPushButton, QComboBox, QLineEdit, QDateEdit, QDoubleSpinBox, QSpinBox {{ background:{INSET}; border:1px solid #41556C; border-radius:7px;
    padding:0px 12px; min-height:36px; }}
QPushButton {{ background:#233144; font-weight:600; min-width:52px; }}
QPushButton:hover {{ background:#2D4055; }}
QPushButton:pressed {{ background:#344E65; }}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QTableWidget:focus, QDateEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus {{ border:2px solid {ACCENT}; }}
QLineEdit[invalid="true"] {{ border:2px solid {RED}; }}
QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled {{ color:#8999AA; border-color:{LINE}; }}
QPushButton[primary="true"] {{ background:{ACCENT}; color:#102231; border-color:{ACCENT}; }}
QPushButton[primary="true"]:hover {{ background:#A4E8F6; }}
QPushButton[primary="true"]:focus {{ border:2px solid white; }}
QPushButton[primary="true"]:disabled {{ background:#264653; color:#C0CCD6; border-color:#375867; }}
QComboBox QAbstractItemView, QTableWidget {{ background:{INSET}; border:1px solid {LINE};
    selection-background-color:#264A62; border-radius:6px; }}
QHeaderView::section {{ background:#202D3D; color:{TEXT}; border:0; padding:8px; }}
QTableWidget {{ gridline-color:{LINE}; alternate-background-color:#172232; }}
QTableWidget::item {{ padding:0 8px; }}
QSplitter::handle {{ background:transparent; }}
QToolTip {{ color:{TEXT}; background:{PANEL}; border:1px solid {LINE}; }}
QProgressBar {{ text-align:center; border:1px solid {LINE}; background:{INSET}; color:{TEXT}; }}
QProgressBar::chunk {{ background:#36716C; }}
QScrollArea {{ border:0; background:{BG}; }}
"""

SOURCES = {"file": "本地视频回放", "rtsp": "RTSP 摄像头", "webcam": "USB 摄像头"}
SOURCE_STATE = dict(idle="未启动", connecting="正在连接", streaming="采集中", eof="回放结束",
                    source_error="视频源不可用", reconnecting="断流重连中", stopping="正在停止",
                    invalid_source="视频源参数无效")
CLOUD_STATE = dict(disabled="未配置", connecting="连接中", connected="已连接", disconnected="离线",
                   restart_required="待重开")
RELAY_STATE = dict(disabled="未配置", connecting="连接中", connected="已连接", unreachable="无法连接",
                   unauthorized="密钥被拒绝", rejected="服务未接受上报", restart_required="待重开")
INFER_STATE = dict(idle="待机", warming="累积时序窗口", loading="加载模型", ready="运行中",
                   retrying="恢复中", error="异常", waiting="等待视频")
CLIP_LABEL = dict(recording="录像中", saved="已保存", partial="已保存（片段不完整）",
                  failed="保存失败", interrupted="录像中断")
RISK_LABEL = {"SAFE": "低风险", "WARNING": "警戒", "CRITICAL": "严重风险"}


def label(text="", role=None, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    return widget


def panel():
    widget = QFrame(objectName="panel")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    return widget, layout


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(200)
        self.setAccessibleName("本地视频预览")
        self.image = None
        self.caption = "选择本地视频、RTSP 或 USB 摄像头"
        self.message = "等待视频源"
        self.item = None
        self.observation = None

    def show_frame(self, item, observation):
        if item is not self.item:
            self.item = item
            if item is None:
                self.image = None
            else:
                frame = item.frame
                height, width = frame.shape[:2]
                if width > 1024:
                    frame = cv2.resize(frame, (1024, round(height * 1024 / width)), interpolation=cv2.INTER_AREA)
                height, width = frame.shape[:2]
                self.image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()
            self.update()
        if observation is not self.observation:
            self.observation = observation
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0B1119"))
        if self.image:
            rect = self.rect()
            size = self.image.size().scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x, y = (rect.width() - size.width()) // 2, (rect.height() - size.height()) // 2
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(x, y, self.image.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation))
            self.paint_tracks(painter, x, y, size.width(), size.height())
            return
        painter.setPen(QColor("#223141"))
        for x in range(20, self.width(), 44):
            painter.drawLine(x, 0, x, self.height())
        for y in range(20, self.height(), 44):
            painter.drawLine(0, y, self.width(), y)
        size = self.font()
        size.setPointSize(15)
        size.setBold(True)
        painter.setFont(size)
        painter.setPen(QColor(TEXT))
        rect = self.rect().adjusted(10, 0, -10, -30)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.message)
        painter.setFont(self.font())
        painter.setPen(QColor(MUTED))
        painter.drawText(rect.translated(0, 34), Qt.AlignmentFlag.AlignCenter, self.caption)

    def paint_tracks(self, painter, x, y, width, height):
        if not self.observation or self.item is None:
            return
        when, tracks = self.observation
        if not 0 <= self.item.source_seconds - when < 1.6:
            return
        painter.setPen(QColor(GREEN))
        for number, left, top, right, bottom in tracks:
            px, py = x + round(left * width), y + round(top * height)
            painter.drawRect(px, py, round((right - left) * width), round((bottom - top) * height))
            painter.drawText(px + 3, max(py - 4, 14), f"#{number}")


class MonitorPage(QWidget):
    def __init__(self, service, open_event):
        super().__init__()
        self.service = service
        self.open_event = open_event
        self.preview_paused = False
        body = QVBoxLayout(self)
        body.setContentsMargins(8, 8, 8, 8)
        body.setSpacing(12)

        titlebar = QHBoxLayout()
        titlebar.addWidget(label("边缘监测工作台", "title"))
        titlebar.addStretch()
        self.device = label(f"节点 {service.device[:8]}   ·   Edge {VERSION}", "muted")
        self.device.setToolTip(service.device)
        titlebar.addWidget(self.device)
        body.addLayout(titlebar)

        source_panel, source_layout = panel()
        source_layout.setContentsMargins(16, 9, 16, 9)
        source_bar = QHBoxLayout()
        self.kind = QComboBox()
        for key, title in SOURCES.items():
            self.kind.addItem(title, key)
        source_caption = label("视频源")
        source_caption.setBuddy(self.kind)
        self.kind.setAccessibleName("视频源类型")
        self.source = QLineEdit()
        self.source.setAccessibleName("视频文件、RTSP 地址或 USB 摄像头编号")
        self.source.setClearButtonEnabled(True)
        self.browse = QPushButton("浏览…")
        self.browse.clicked.connect(self.browse_file)
        self.start_button = QPushButton("启动监测")
        self.start_button.setProperty("primary", True)
        self.start_button.clicked.connect(self.start_source)
        self.stop_button = QPushButton("停止")
        self.stop_button.clicked.connect(self.service.stop_source)
        self.kind.currentIndexChanged.connect(self.change_kind)
        self.source.returnPressed.connect(self.start_source)
        for widget in (source_caption, self.kind, self.source, self.browse, self.start_button, self.stop_button):
            source_bar.addWidget(widget, 1 if widget is self.source else 0)
        source_layout.addLayout(source_bar)
        body.addWidget(source_panel)

        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        horizontal.setChildrenCollapsible(False)
        preview_card, preview_layout = panel()
        preview_head = QHBoxLayout()
        preview_head.addWidget(label("本地视频", "section"))
        preview_head.addStretch()
        self.source_status = label("", "muted")
        preview_head.addWidget(self.source_status)
        self.pause = QPushButton("暂停画面")
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self.toggle_preview)
        preview_head.addWidget(self.pause)
        preview_layout.addLayout(preview_head)
        self.preview = Preview()
        preview_layout.addWidget(self.preview, 1)
        self.preview_info = label("", "muted")
        preview_layout.addWidget(self.preview_info)
        horizontal.addWidget(preview_card)

        right, side = panel()
        right.setMinimumWidth(230)
        side.addWidget(label("跌倒风险", "section"))
        self.risk_level = label("尚无推理数据")
        self.score = label("—", "score")
        self.values = label("", "muted", True)
        for widget in (self.risk_level, self.score, self.values):
            side.addWidget(widget)
        side.addStretch()
        side.addWidget(label("节点健康", "section"))
        self.health = label("", "muted", True)
        side.addWidget(self.health)
        horizontal.addWidget(right)
        horizontal.setStretchFactor(0, 4)
        horizontal.setStretchFactor(1, 1)
        horizontal.setSizes([850, 290])
        vertical.addWidget(horizontal)

        events, events_layout = panel()
        events_header = QHBoxLayout()
        events_header.addWidget(label("本地事件", "section"))
        events_header.addStretch()
        self.event_status = label("", "muted")
        self.open_clip = QPushButton("查看详情")
        self.open_clip.setEnabled(False)
        self.open_clip.clicked.connect(self.show_selected)
        events_header.addWidget(self.event_status)
        events_header.addWidget(self.open_clip)
        events_layout.addLayout(events_header)
        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("本地事件记录")
        self.table.setHorizontalHeaderLabels(["发生时间", "风险评分", "录像状态", "云端录像"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self.refresh_selection)
        self.table.cellDoubleClicked.connect(lambda *_: self.show_selected())
        events_layout.addWidget(self.table)
        vertical.addWidget(events)
        vertical.setChildrenCollapsible(False)
        vertical.setStretchFactor(0, 3)
        vertical.setStretchFactor(1, 1)
        vertical.setSizes([460, 200])
        body.addWidget(vertical, 1)
        self.feedback = label("", "muted", True)
        body.addWidget(self.feedback)
        self.rows = []
        self.form_error = ""
        settings = service.settings.source
        self.kind.setCurrentIndex(self.kind.findData(settings.type))
        self.change_kind()
        self.source.setText(settings.value)
        shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        shortcut.activated.connect(self.browse_file)
        self.timer = QTimer(self, interval=140)
        self.timer.timeout.connect(self.update_display)
        self.event_timer = QTimer(self, interval=1200)
        self.event_timer.timeout.connect(self.refresh_events)
        self.pause.setToolTip("暂停本机画面刷新，监测和录像继续运行")

    def set_active(self, active):
        if active:
            self.timer.start()
            self.event_timer.start()
            self.refresh_events()
            self.update_display()
        else:
            self.timer.stop()
            self.event_timer.stop()

    def toggle_preview(self, paused):
        self.preview_paused = paused
        self.pause.setText("继续画面" if paused else "暂停画面")
        self.update_display()

    def change_kind(self):
        key = self.kind.currentData()
        self.source.setPlaceholderText({"file": "MP4 文件路径", "rtsp": "rtsp://摄像头地址/stream",
                                        "webcam": "摄像头编号，默认 0"}[key])
        self.source.setEchoMode(QLineEdit.EchoMode.Password if key == "rtsp" else QLineEdit.EchoMode.Normal)
        self.source.clear()
        self.browse.setVisible(key == "file")

    def browse_file(self):
        if not self.start_button.isEnabled():
            return
        name, _ = QFileDialog.getOpenFileName(self, "选择本地视频", "", "视频文件 (*.mp4 *.avi *.mov *.mkv);;所有文件 (*)")
        if name:
            self.kind.setCurrentIndex(self.kind.findData("file"))
            self.source.setText(name)

    def start_source(self):
        if not self.start_button.isEnabled():
            return
        try:
            self.service.change_source(SourceConfig(self.kind.currentData(), self.source.text().strip()))
        except (OSError, ValueError) as error:
            self.form_error = str(error)
        else:
            self.form_error = ""
        self.update_display()

    def update_display(self):
        state = self.service.get_state()
        running = not self.service.idle.is_set()
        self.source_status.setText(SOURCE_STATE.get(state["source"], state["source"]))
        self.start_button.setEnabled(not running and not getattr(self.service, "enrollment_restart_required", False))
        self.stop_button.setEnabled(running and state["source"] != "stopping")
        self.kind.setEnabled(not running)
        self.source.setEnabled(not running)
        self.browse.setEnabled(not running)
        shown_frame = state["frame"] if state["source"] in {"streaming", "eof"} else None
        self.preview.message = SOURCE_STATE.get(state["source"], "等待视频源")
        if not self.preview_paused:
            self.preview.show_frame(shown_frame, state.get("vision"))
        description = SOURCES[self.kind.currentData()]
        if self.preview_paused:
            description += "   ·   画面已暂停，监测继续"
        elif shown_frame:
            description += f"   ·   {shown_frame.fps:.1f} FPS   ·   {datetime.fromtimestamp(shown_frame.captured_at / 1000):%H:%M:%S}"
        self.preview_info.setText(description)
        risk, prediction = state["risk"], state["prediction"]
        if risk:
            self.risk_level.setText(RISK_LABEL[risk.level] + " · " + risk.level)
            self.risk_level.setStyleSheet(f"color:{COLORS[risk.level]};font-weight:700")
            self.score.setText(f"{risk.score:.1%}")
            if state["source"] == "eof":
                self.risk_level.setText(self.risk_level.text() + "（回放末次）")
        else:
            self.risk_level.setStyleSheet("")
            self.risk_level.setText("正在等待有效推理")
            self.score.setText("—")
        self.values.setText((f"当前 {prediction.current_probability:.1%}  ·  未来 {prediction.future_probability:.1%}"
                             f"\n推理 {prediction.inference_ms:.0f} ms") if prediction else "当前 —  ·  未来 —")
        self.health.setText(f"推理  {INFER_STATE[state['inference']]}\n模型  {state['model']}\n"
                            f"CPU  {state['cpu']:.0%}    内存  {state['memory']:.0%}\n待发消息  {state['pending']}")
        event = state["event"]
        critical = risk and risk.level == "CRITICAL" and state["source"] == "streaming"
        alert = ("严重风险 · 本地事件已触发" if critical and event else "")
        message = self.form_error or state["error"] or alert
        self.feedback.setText(message)
        self.feedback.setVisible(bool(message))
        self.feedback.setStyleSheet(f"color:{RED}" if message else "")

    def refresh_events(self):
        try:
            rows = self.service.store.recent(5)
        except Exception:
            self.event_status.setText("暂时无法读取事件")
            return
        self.event_status.setText(f"最近 {len(rows)} 条" if rows else "暂无事件")
        if rows == self.rows:
            return
        selected = self.table.currentRow()
        event = self.rows[selected]["event_id"] if 0 <= selected < len(self.rows) else None
        self.rows = rows
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            at = datetime.fromtimestamp(row["created_at"] / 1000).strftime("%m-%d %H:%M:%S")
            data = (at, f"{row['risk']:.1%}", CLIP_LABEL.get(row["clip_status"], row["clip_status"]),
                    "已上传" if row["object_key"] else "—")
            for column, value in enumerate(data):
                item = QTableWidgetItem(value)
                item.setToolTip(row["event_id"] if column == 0 else value)
                self.table.setItem(index, column, item)
            if row["event_id"] == event:
                self.table.selectRow(index)
        self.refresh_selection()

    def refresh_selection(self):
        self.open_clip.setEnabled(bool(self.table.selectedItems()))

    def show_selected(self):
        row = self.table.currentRow()
        if self.table.selectedItems() and 0 <= row < len(self.rows):
            self.open_event(self.rows[row]["event_id"])


def field(form, title, control):
    caption = label(title)
    caption.setBuddy(control)
    control.setAccessibleName(title)
    form.addRow(caption, control)


def primary(text):
    button = QPushButton(text)
    button.setProperty("primary", True)
    return button


def local_url(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def within_scroll(content):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll


class LoginPage(QWidget):
    def __init__(self, sign_in, guide):
        super().__init__()
        self.sign_in = sign_in
        base = QHBoxLayout(self)
        base.setContentsMargins(50, 40, 50, 40)
        base.setSpacing(38)
        context = QVBoxLayout()
        context.addStretch()
        context.addWidget(label("FALL-JEPA  /  EDGE", "brand"))
        context.addWidget(label("边缘监测工作台", "title"))
        context.addWidget(label("查看摄像头输入、跌倒风险和本地事件。", "muted", True))
        context.addStretch()
        base.addLayout(context, 1)
        login, items = panel()
        login.setFixedWidth(370)
        items.setContentsMargins(28, 28, 28, 28)
        items.setSpacing(14)
        items.addWidget(label("登录", "title"))
        items.addWidget(label("使用本机测试账户登录当前节点", "muted", True))
        user_title = label("用户名")
        self.username = QLineEdit()
        self.username.setAccessibleName("用户名")
        self.username.setClearButtonEnabled(True)
        user_title.setBuddy(self.username)
        items.addWidget(user_title)
        items.addWidget(self.username)
        password_title = label("密码")
        self.password = QLineEdit()
        self.password.setAccessibleName("密码")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        password_title.setBuddy(self.password)
        items.addWidget(password_title)
        line = QHBoxLayout()
        line.addWidget(self.password, 1)
        self.reveal = QPushButton("显示")
        self.reveal.setCheckable(True)
        self.reveal.setAccessibleName("显示密码")
        self.reveal.toggled.connect(self.show_password)
        line.addWidget(self.reveal)
        items.addLayout(line)
        self.error = label("", "error", True)
        self.error.hide()
        items.addWidget(self.error)
        self.submit = primary("登录")
        self.submit.clicked.connect(self.validate)
        items.addWidget(self.submit)
        self.password.returnPressed.connect(self.validate)
        self.username.returnPressed.connect(self.password.setFocus)
        for item in (self.username, self.password):
            item.textEdited.connect(self.clear_error)
        help_button = QPushButton("登录帮助")
        help_button.clicked.connect(guide)
        items.addWidget(help_button)
        base.addWidget(login, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_password(self, allow):
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if allow else QLineEdit.EchoMode.Password)
        text = "隐藏" if allow else "显示"
        self.reveal.setText(text)
        self.reveal.setAccessibleName(text + "密码")

    def clear_error(self):
        self.error.hide()
        for control in (self.username, self.password):
            control.setProperty("invalid", False)
            control.style().polish(control)

    def validate(self):
        user = self.username.text().strip()
        password = self.password.text()
        if user not in ("test11", "test12") or not compare_digest(password.encode("utf-8"), b"123456"):
            target = self.username if not user else self.password
            target.setProperty("invalid", True)
            target.style().polish(target)
            self.error.setText("请输入用户名和密码。" if not user or not password else "用户名或密码有误，请重试。")
            self.error.show()
            target.setFocus()
            target.selectAll()
            return
        self.password.clear()
        self.reveal.setChecked(False)
        self.clear_error()
        self.sign_in(user)


class BackgroundSignals(QObject):
    finished = Signal(object, object)


class BackgroundWork(QRunnable):
    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = BackgroundSignals()

    def run(self):
        try:
            result = self.action()
        except Exception as error:
            self.signals.finished.emit(None, error)
        else:
            self.signals.finished.emit(result, None)


HELP = (
    ("启动监测", "在监测页选择本地视频回放、USB 摄像头或 RTSP。PC 会显示 Edge 当前使用的视频源类型。"),
    ("连接多个摄像头", "点击「新开实例」并输入不同名称。每个实例单独登录、选择输入和保存数据。USB 设备要求不同的摄像头索引。"),
    ("连接 PC 中继", "在节点接入页保存运行中的中继地址和 Edge 接入密钥。看到已连接后，在 PC 的真实模式查看节点状态和视频。"),
    ("通过 Cloud 注册", "使用 PC Manager 管理员账户签发 Edge 接入码。在节点接入页填写 Cloud 地址和一次性接入码。绑定后重新打开该节点。"),
    ("连接 MQTT", "在节点接入页保存 Cloud 分配的 Broker 地址和端口，重新打开节点以应用。真实部署的客户端身份和证书由 Cloud 配置。"),
    ("录像与断网", "严重风险会生成事件并写入待发队列。断网时继续本地监测，恢复连接后补传。录像最长覆盖触发前 5 秒至触发后 10 秒。"),
    ("键盘操作", "使用 Tab 切换控件，Enter 登录或提交。事件表用方向键选择记录，可用「查看详情」打开。可用 Ctrl+O 浏览本地视频。"),
    ("账户与退出", "test11 和 test12 为本机测试账户。退出登录回到锁定界面，后台运行中的监测继续；关闭窗口将停止当前节点。"),
)


class HelpPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(label("帮助中心", "title"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索视频源、注册、断网或键盘操作")
        self.search.setAccessibleName("搜索帮助")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        entries = QWidget()
        content = QVBoxLayout(entries)
        self.articles = []
        for title, description in HELP:
            card, block = panel()
            block.addWidget(label(title, "section"))
            block.addWidget(label(description, "muted", True))
            content.addWidget(card)
            self.articles.append((card, title + description))
        self.empty = label("没有匹配的主题，请清除关键词查看全部。", "muted", True)
        self.empty.hide()
        content.addWidget(self.empty)
        content.addStretch()
        layout.addWidget(within_scroll(entries))
        self.search.textChanged.connect(self.filter)

    def filter(self, term):
        matches = 0
        term = term.strip().casefold()
        for card, content in self.articles:
            visible = term in content.casefold()
            card.setVisible(visible)
            matches += visible
        self.empty.setVisible(not matches)


class SettingsPage(QWidget):
    options = (("warning", "警戒阈值"), ("critical", "严重警戒阈值"), ("smoothing", "平滑系数"),
               ("hold_seconds", "风险确认时长"), ("recovery_seconds", "恢复确认时长"))

    def __init__(self, settings, audit):
        super().__init__()
        self.settings, self.audit = settings, audit
        self.setLayout(QVBoxLayout())
        layout = self.layout()
        layout.addWidget(label("监测设置", "title"))
        card, body = panel()
        body.addWidget(label("风险判定", "section"))
        body.addWidget(label("警戒阈值应低于严重警戒阈值。保存后从下一次有效预测起应用。", "muted", True))
        form = QFormLayout()
        self.inputs = {}
        for key, title in self.options:
            control = QDoubleSpinBox()
            in_seconds = key.endswith("seconds")
            control.setRange(0 if in_seconds else .01, 60 if in_seconds else 1)
            control.setSingleStep(.1 if in_seconds else .01)
            control.setDecimals(2)
            if in_seconds:
                control.setSuffix(" 秒")
            self.inputs[key] = control
            field(form, title, control)
        self.sound = QCheckBox("达到严重风险时播放本机提示音")
        body.addLayout(form)
        body.addWidget(label("本地通知", "section"))
        body.addWidget(self.sound)
        actions = QHBoxLayout()
        self.revert = QPushButton("放弃修改")
        self.revert.clicked.connect(self.reset)
        self.save = primary("保存设置")
        self.save.clicked.connect(self.commit)
        actions.addWidget(self.revert)
        actions.addWidget(self.save)
        actions.addStretch()
        body.addLayout(actions)
        self.message = label("", "muted", True)
        body.addWidget(self.message)
        layout.addWidget(card)
        layout.addStretch()
        for control in self.inputs.values():
            control.valueChanged.connect(self.changed)
        self.sound.toggled.connect(self.changed)
        self.reset()

    def reset(self):
        values = vars(self.settings.risk)
        for key, control in self.inputs.items():
            control.setValue(values[key])
        self.sound.setChecked(self.settings.values["sound_alert"])
        self.message.clear()
        self.changed()

    def changes(self):
        return {key: control.value() for key, control in self.inputs.items()}, self.sound.isChecked()

    def changed(self):
        values, sound = self.changes()
        dirty = values != vars(self.settings.risk) or sound != self.settings.values["sound_alert"]
        self.save.setEnabled(dirty)
        self.revert.setEnabled(dirty)

    def commit(self):
        try:
            self.settings.set_preferences(*self.changes())
        except (OSError, ValueError) as error:
            self.message.setText(str(error))
            return
        self.audit("保存设置", "更新风险和通知偏好")
        self.message.setText("已保存监测设置。")
        self.changed()


class NodePage(QWidget):
    def __init__(self, service, audit):
        super().__init__()
        self.service, self.audit = service, audit
        self.jobs = QThreadPool(self)
        self.enrolling = False
        shell = QVBoxLayout(self)
        shell.addWidget(label("节点接入", "title"))
        contents = QWidget()
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(0, 0, 6, 0)
        node, status = panel()
        status.addWidget(label("设备身份与运行状态", "section"))
        self.identity = label("", "muted", True)
        self.identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status.addWidget(self.identity)
        details = QHBoxLayout()
        copy = QPushButton("复制节点诊断")
        copy.clicked.connect(self.copy)
        data = QPushButton("打开数据目录")
        data.clicked.connect(lambda: local_url(service.root))
        log = QPushButton("打开运行日志")
        log.clicked.connect(lambda: local_url(service.root / "edge.log"))
        versions = QPushButton("模型版本")
        versions.clicked.connect(self.models)
        for widget in (copy, data, log, versions):
            details.addWidget(widget)
        details.addStretch()
        status.addLayout(details)
        self.node_feedback = label("", "hint", True)
        status.addWidget(self.node_feedback)
        layout.addWidget(node)

        relay_card, relay_body = panel()
        relay_body.addWidget(label("PC 中继", "section"))
        relay_body.addWidget(label("填写运行中的中继地址和 Edge 接入密钥。清空地址并保存可断开连接。", "muted", True))
        relay_form = QFormLayout()
        relay = service.settings.relay
        self.relay_url = QLineEdit(relay.url)
        self.relay_url.setPlaceholderText("http://127.0.0.1:8766")
        self.relay_token = QLineEdit(relay.token)
        self.relay_token.setEchoMode(QLineEdit.EchoMode.Password)
        field(relay_form, "中继地址", self.relay_url)
        field(relay_form, "Edge 接入密钥", self.relay_token)
        relay_body.addLayout(relay_form)
        relay_save = primary("保存中继设置")
        relay_save.clicked.connect(self.save_relay)
        relay_body.addWidget(relay_save, 0, Qt.AlignmentFlag.AlignLeft)
        self.relay_message = label("", "muted", True)
        relay_body.addWidget(self.relay_message)
        layout.addWidget(relay_card)

        registration, reg = panel()
        reg.addWidget(label("使用 PC Manager 接入码注册", "section"))
        reg.addWidget(label("管理员签发 Edge 接入码后，在尚未写入事件的新节点上使用。", "muted", True))
        form = QFormLayout()
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("https://cloud.example.com")
        self.endpoint.setText((service.settings.enrollment or {}).get("cloud_base_url", ""))
        self.enrollment_code = QLineEdit()
        self.enrollment_code.setEchoMode(QLineEdit.EchoMode.Password)
        field(form, "Cloud 地址", self.endpoint)
        field(form, "一次性接入码", self.enrollment_code)
        reg.addLayout(form)
        self.join = primary("注册节点")
        self.join.clicked.connect(self.enroll)
        reg.addWidget(self.join, 0, Qt.AlignmentFlag.AlignLeft)
        self.join_message = label("", "muted", True)
        reg.addWidget(self.join_message)
        layout.addWidget(registration)

        mqtt_card, mqtt_body = panel()
        mqtt_body.addWidget(label("MQTT 连接", "section"))
        mqtt_body.addWidget(label("填写管理员分配的 Broker。保存后重新打开节点应用连接设置。", "muted", True))
        broker = QFormLayout()
        settings = service.settings.values["mqtt"]
        self.host = QLineEdit(settings["host"])
        self.host.setPlaceholderText("broker.example.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(settings["port"])
        self.tls = QCheckBox("使用 TLS")
        self.tls.setChecked(settings["tls"])
        field(broker, "Broker 主机", self.host)
        field(broker, "Broker 端口", self.port)
        mqtt_body.addLayout(broker)
        mqtt_body.addWidget(self.tls)
        save = primary("保存连接配置")
        save.clicked.connect(self.save_connection)
        self.connection_message = label("", "muted", True)
        mqtt_body.addWidget(save, 0, Qt.AlignmentFlag.AlignLeft)
        mqtt_body.addWidget(self.connection_message)
        layout.addWidget(mqtt_card)
        layout.addStretch()
        shell.addWidget(within_scroll(contents))

    def refresh(self):
        state = self.service.get_state()
        settings = self.service.settings
        saved = settings.values.get("enrollment") or {}
        name = getattr(settings, "instance_name", "default") or "default"
        self.identity.setText(
            f"实例  {name}\n设备 ID  {settings.values['device_id']}\n"
            f"摄像头 ID  {settings.values['camera_id']}\n住户 ID  {settings.values['resident_id']}\n"
            f"Cloud 注册  {'已登记' if saved else '待注册'}    MQTT  {CLOUD_STATE.get(state['cloud'], state['cloud'])}"
            f"\nPC 中继  {RELAY_STATE[state['relay']]}"
            f"\n运行版本  {VERSION}    当前模型  {state['model']}    MQTT 待发  {state['pending']}"
            + (f"\n登记名称  {saved['name']}" if saved else "")
        )
        allowed = not saved and not self.enrolling
        self.join.setEnabled(allowed)
        self.endpoint.setEnabled(allowed)
        self.enrollment_code.setEnabled(allowed)
        if saved and not self.join_message.text():
            self.join_message.setText("此节点已登记。如需绑定另一设备，可新开一个 Edge 实例。")

    def copy(self):
        QApplication.clipboard().setText(self.identity.text())
        self.node_feedback.setText("已复制设备身份和运行状态。")

    def models(self):
        current = self.service.get_state()["model"]
        root = self.service.root / "models"
        available = [path.name for path in root.glob("*") if path.is_dir()
                     and (path / "B41_clip.onnx").is_file() and (path / "B41_head.onnx").is_file()]
        available = sorted(set([current, self.service.model_updates.base[1], *available]))
        dialog = QDialog(self)
        dialog.setWindowTitle("节点模型版本")
        dialog.resize(560, 340)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("节点模型版本", "section"))
        listing = table(["版本", "状态"])
        listing.setAccessibleName("模型版本与当前模型")
        fill(listing, [(version, "使用中" if version == current else "本地留存") for version in available])
        layout.addWidget(listing)
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def save_connection(self):
        try:
            self.service.settings.set_mqtt(dict(host=self.host.text().strip(), port=self.port.value(),
                                                tls=self.tls.isChecked()))
        except (OSError, ValueError) as error:
            self.connection_message.setText(str(error))
            return
        self.audit("保存连接", "更新 MQTT 地址、端口与 TLS 设置")
        self.connection_message.setText("连接配置已保存。关闭后重新打开此节点以应用。")

    def save_relay(self):
        previous = self.service.settings.relay
        try:
            relay = self.service.settings.set_relay(self.relay_url.text(), self.relay_token.text())
        except (OSError, ValueError) as error:
            self.relay_message.setText(str(error))
            return
        self.relay_url.setText(relay.url)
        self.relay_token.setText(relay.token)
        if relay != previous and not self.service.enrollment_restart_required:
            self.service.update_state(relay="connecting" if relay.url else "disabled")
        self.audit("保存中继设置", "已设置 PC 中继" if relay.url else "已停用 PC 中继")
        self.service.relay.wake()
        self.relay_message.setText("已保存。连接结果显示在上方运行状态。")
        self.refresh()

    def enroll(self):
        endpoint, code = self.endpoint.text().strip(), self.enrollment_code.text().strip()
        if not endpoint or not code:
            self.join_message.setText("请填写 Cloud 地址及一次性接入码。")
            (self.endpoint if not endpoint else self.enrollment_code).setFocus()
            return
        self.enrolling = True
        self.join.setEnabled(False)
        self.join.setText("正在注册…")
        self.join_message.clear()
        self.enrollment_code.clear()
        job = BackgroundWork(lambda: self.service.enroll(endpoint, code))
        job.signals.finished.connect(self.enroll_complete)
        self.jobs.start(job)

    def enroll_complete(self, result, error):
        self.enrolling = False
        self.join.setText("注册节点")
        self.join.setEnabled(error is not None)
        if error:
            self.join_message.setText(f"注册失败。{error}")
            self.refresh()
            return
        self.audit("注册节点", "保存 Cloud 返回的设备身份")
        self.join_message.setText("节点已注册。关闭并重新打开当前实例后，使用新身份连接。")
        self.refresh()


class ActivityPage(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        layout = QVBoxLayout(self)
        layout.addWidget(label("操作记录", "title"))
        self.start, self.end = date_range_controls(layout, 29)
        self.rows = []
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setAccessibleName("搜索操作记录")
        self.search.setPlaceholderText("搜索操作、账户或详情")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.operation = QComboBox()
        self.operation.setAccessibleName("操作类型")
        for title in ("全部类型", "登录", "退出", "打开实例", "注册节点", "保存设置", "保存连接"):
            self.operation.addItem(title)
        filters.addWidget(self.operation)
        reload_button = QPushButton("刷新")
        reload_button.clicked.connect(self.refresh)
        filters.addWidget(reload_button)
        export = QPushButton("导出记录")
        export.clicked.connect(self.export)
        filters.addWidget(export)
        layout.addLayout(filters)
        self.status = label("", "muted", True)
        layout.addWidget(self.status)
        self.table = table(["时间", "本机账户", "操作", "详情"])
        self.table.setAccessibleName("本机操作记录")
        layout.addWidget(self.table)
        self.search.textChanged.connect(self.refresh)
        self.operation.currentIndexChanged.connect(self.refresh)
        self.start.dateChanged.connect(self.refresh)
        self.end.dateChanged.connect(self.refresh)

    def refresh(self):
        try:
            begin, end = dates(self.start, self.end)
            operation = self.operation.currentText() if self.operation.currentIndex() else ""
            rows = self.store.activities(self.search.text().strip(), start=begin, end=end, operation=operation)
        except (sqlite3.Error, ValueError) as error:
            self.rows = []
            fill(self.table, [])
            self.status.setText(str(error) if isinstance(error, ValueError) else "无法读取记录，请点击「刷新」重试。")
            return
        self.rows = [[time_label(row["created_at"]), row["operator"], row["operation"], row["message"]] for row in rows]
        fill(self.table, self.rows)
        self.status.setText(f"显示 {len(rows)} 条记录，最多 500 条" if rows else "暂无符合条件的操作。")

    def export(self):
        try:
            if csv_save(self, "fall-jepa-activity.csv", ("时间", "本机账户", "操作", "详情"), self.rows):
                self.status.setText("已导出当前操作记录。")
        except OSError:
            self.status.setText("无法保存，请选择可写入的位置。")


class EdgeWindow(QMainWindow):
    def __init__(self, service, *, open_instance=None, autostart=False):
        super().__init__()
        self.service = service
        self.operator = None
        self.autostart = autostart
        self.open_instance_callback = open_instance
        self.setStyleSheet(STYLE)
        self.setMinimumSize(960, 680)
        self.resize(1280, 820)
        instance = getattr(service.settings, "instance_name", None)
        self.setWindowTitle(f"Fall-JEPA Edge · {instance or '默认节点'}")
        self.root_pages = QStackedWidget()
        self.setCentralWidget(self.root_pages)
        self.login = LoginPage(self.sign_in, self.login_help)
        self.root_pages.addWidget(self.login)
        self.shell = self.make_workspace(instance)
        self.root_pages.addWidget(self.shell)
        self.root_pages.setCurrentWidget(self.login)
        self.login.username.setFocus()
        self.live_timer = QTimer(self, interval=1000)
        self.live_timer.timeout.connect(self.refresh_shell)
        self.content_timer = QTimer(self, interval=3000)
        self.content_timer.timeout.connect(self.refresh_page)

    def make_workspace(self, instance):
        workspace = QWidget(objectName="workspace")
        base = QVBoxLayout(workspace)
        base.setContentsMargins(0, 0, 0, 0)
        base.setSpacing(0)
        header = QFrame(objectName="topbar")
        head = QHBoxLayout(header)
        head.setContentsMargins(20, 9, 20, 9)
        head.addWidget(label("FALL-JEPA  /  EDGE", "brand"))
        head.addWidget(label(instance or "默认节点", "muted"))
        head.addStretch()
        self.cloud_status = label("云端 · 未配置", "muted")
        self.account_label = label("", "muted")
        self.notifications = QPushButton("通知")
        self.notifications.clicked.connect(lambda: self.navigate("notifications"))
        new = QPushButton("新开实例")
        new.setEnabled(self.open_instance_callback is not None)
        new.clicked.connect(self.open_instance)
        logout = QPushButton("退出登录")
        logout.clicked.connect(self.sign_out)
        for widget in (self.cloud_status, self.notifications, new, self.account_label, logout):
            head.addWidget(widget)
        base.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(16)
        base.addLayout(body, 1)
        rail = QFrame(objectName="navigation")
        rail.setFixedWidth(136)
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(12, 16, 12, 16)
        nav.setSpacing(6)
        body.addWidget(rail)
        self.contents = QStackedWidget()
        body.addWidget(self.contents, 1)
        operator = lambda: self.operator
        self.event_page = EventPage(self.service, "事件记录", label, operator)
        self.monitor = MonitorPage(self.service, self.event_page.open_event)
        self.pages = {
            "monitor": self.monitor,
            "events": self.event_page,
            "reports": ReportPage(self.service, label),
            "node": NodePage(self.service, self.audit),
            "settings": SettingsPage(self.service.settings, self.audit),
            "activity": ActivityPage(self.service.store),
            "help": HelpPage(),
            "notifications": EventPage(self.service, "风险通知", label, operator, notifications=True),
        }
        self.navigation = {}
        buttons = QButtonGroup(self)
        for key, title in (("monitor", "监测总览"), ("events", "事件记录"), ("reports", "报表"),
                           ("node", "节点接入"), ("settings", "监测设置"), ("activity", "操作记录"), ("help", "帮助")):
            button = QPushButton(title, objectName="nav")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, page=key: self.navigate(page))
            buttons.addButton(button)
            self.navigation[key] = button
            nav.addWidget(button)
        nav.addStretch()
        guide = QPushButton("使用导览", objectName="nav")
        guide.clicked.connect(self.onboarding)
        nav.addWidget(guide)
        for page in self.pages.values():
            self.contents.addWidget(page)
        return workspace

    def navigate(self, page):
        if not self.operator:
            return
        self.contents.setCurrentWidget(self.pages[page])
        if page in self.navigation:
            self.navigation[page].setChecked(True)
        else:
            for button in self.navigation.values():
                if button.isChecked():
                    group = button.group()
                    group.setExclusive(False)
                    button.setChecked(False)
                    group.setExclusive(True)
        self.monitor.set_active(page == "monitor")
        self.refresh_page()

    def refresh_page(self):
        page = self.contents.currentWidget()
        if hasattr(page, "refresh"):
            page.refresh()

    def refresh_shell(self):
        state = self.service.get_state()
        if self.service.settings.relay.url:
            self.cloud_status.setText("PC 中继 · " + RELAY_STATE[state["relay"]])
        else:
            self.cloud_status.setText("MQTT · " + CLOUD_STATE.get(state["cloud"], state["cloud"]))
        try:
            unread = self.service.store.unread(self.operator)
        except Exception:
            unread = 0
        self.notifications.setText(f"通知（{unread}）" if unread else "通知")

    def login_help(self):
        QMessageBox.information(self, "登录帮助", "本机测试账户为 test11 或 test12，初始演示密码为 123456。"
                                                    "\nCloud 接入码请由 PC Manager 管理员签发。")

    def sign_in(self, username):
        if self.operator:
            return
        try:
            self.service.start()
        except (OSError, ValueError) as error:
            self.login.error.setText(f"节点启动失败。{error}")
            self.login.error.show()
            return
        self.operator = username
        self.account_label.setText(username)
        self.account_label.setToolTip("本机测试账户")
        self.audit("登录", "进入本机工作台")
        self.root_pages.setCurrentWidget(self.shell)
        self.navigate("monitor")
        self.live_timer.start()
        self.content_timer.start()
        self.refresh_shell()
        if self.autostart:
            self.autostart = False
            QTimer.singleShot(0, self.monitor.start_source)
        elif not (self.service.root / ".guide-seen").exists():
            QTimer.singleShot(0, self.onboarding)

    def sign_out(self):
        self.audit("退出", "锁定本机工作台")
        self.operator = None
        self.live_timer.stop()
        self.content_timer.stop()
        self.monitor.set_active(False)
        self.pages["node"].enrollment_code.clear()
        self.root_pages.setCurrentWidget(self.login)
        self.login.password.setFocus()

    def audit(self, operation, message):
        try:
            self.service.store.record_activity(self.operator or "system", operation, message)
        except (OSError, sqlite3.Error):
            pass

    def open_instance(self):
        name, accepted = QInputDialog.getText(self, "打开独立实例", "实例名称（英文、数字、短横线）")
        if not accepted:
            return
        try:
            self.open_instance_callback(name.strip())
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "无法打开实例", str(error))
            return
        self.audit("打开实例", name.strip())

    def onboarding(self):
        wizard = QWizard(self)
        wizard.setWindowTitle("Edge 使用导览")
        wizard.setButtonText(QWizard.WizardButton.BackButton, "上一步")
        wizard.setButtonText(QWizard.WizardButton.NextButton, "下一步")
        wizard.setButtonText(QWizard.WizardButton.FinishButton, "开始使用")
        wizard.setButtonText(QWizard.WizardButton.CancelButton, "跳过")
        for index, (title, description) in enumerate(HELP[:3], 1):
            page = QWizardPage()
            page.setTitle(f"{index} / 3  {title}")
            content = QVBoxLayout(page)
            content.addWidget(label(description, "muted", True))
            content.addStretch()
            wizard.addPage(page)
        wizard.resize(520, 260)
        wizard.exec()
        try:
            (self.service.root / ".guide-seen").touch()
        except OSError:
            pass
