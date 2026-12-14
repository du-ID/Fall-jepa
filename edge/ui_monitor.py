"""Real-time F42 preview. Only the service produces scores and forecasts."""

from datetime import datetime

import cv2
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QPushButton,
    QSplitter, QVBoxLayout, QWidget,
)

from .config import SourceConfig
from .ui_theme import label, panel, set_tone
from .vision import PreviewOverlay
from fall_jepa.overlay import reason_text, status_text


SOURCES = {"file": "本地视频回放", "rtsp": "RTSP 摄像头", "webcam": "USB 摄像头"}
SOURCE_STATE = dict(idle="Idle", connecting="Connecting", streaming="Streaming", eof="Playback finished",
                    source_error="Video source unavailable", reconnecting="Reconnecting", stopping="Stopping",
                    invalid_source="Invalid video source")
INFER_STATE = dict(idle="Idle", warming="Waiting for a track or history", loading="Loading model",
                   ready="Running", retrying="Recovering", error="Error", waiting="Waiting for video")


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(260, 155)
        self.setAccessibleName("本地视频预览")
        self.image = None
        self.caption = "Select a video, an RTSP stream or a USB camera"
        self.message = "Waiting for video"
        self.item = None
        self.overlay_enabled = None
        self.overlay = PreviewOverlay()

    def show_frame(self, item, prediction=None, *, source='streaming', inference='waiting', generation=None, now=None,
                   overlay_enabled=True, display_state=None):
        previous_item = self.item
        previous_state = self.overlay.state
        self.item = item
        self.overlay.update(item, prediction, source=source, inference=inference, generation=generation, now=now,
                            policy_state=display_state, authoritative=True)
        same_frame = item is previous_item and self.image is not None and self.overlay_enabled == overlay_enabled
        static = source in {"paused", "eof"} and self.overlay.state == previous_state
        if same_frame and (self.overlay.state is previous_state or static or not overlay_enabled):
            return
        self.overlay_enabled = overlay_enabled
        if item is None:
            self.image = None
        else:
            frame = item.frame
            height, width = frame.shape[:2]
            if width > 1024:
                frame = cv2.resize(frame, (1024, round(height * 1024 / width)), interpolation=cv2.INTER_AREA)
            if overlay_enabled:
                frame = self.overlay.draw(frame, now=now)
            else:
                self.overlay.reset(generation)
            height, width = frame.shape[:2]
            self.image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()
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
        painter.setPen(QColor("#edf3f8"))
        rect = self.rect().adjusted(10, 0, -10, -30)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.message)
        painter.setFont(self.font())
        painter.setPen(QColor("#a9bacb"))
        painter.drawText(rect.translated(0, 34), Qt.AlignmentFlag.AlignCenter, self.caption)

class MonitorPage(QWidget):
    def __init__(self, service, open_event=None):
        super().__init__()
        self.service = service
        self.preview_paused = False
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        source_panel, source_layout = panel()
        source_layout.setContentsMargins(12, 8, 12, 8)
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

        horizontal = QSplitter(Qt.Orientation.Horizontal)
        horizontal.setChildrenCollapsible(False)
        preview_card, preview_layout = panel()
        preview_head = QHBoxLayout()
        preview_head.addWidget(label("Live preview", "section"))
        preview_head.addStretch()
        self.source_status = label("", "muted")
        preview_head.addWidget(self.source_status)
        self.pause = QPushButton("Pause preview")
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self.toggle_preview)
        preview_head.addWidget(self.pause)
        preview_layout.addLayout(preview_head)
        self.preview = Preview()
        preview_layout.addWidget(self.preview, 1)
        self.preview_info = label("", "muted")
        preview_foot = QHBoxLayout()
        preview_foot.addWidget(self.preview_info, 1)
        self.show_overlay = QCheckBox("F42 overlay")
        self.show_overlay.setAccessibleName("显示 F42 检测与预测轨迹")
        self.show_overlay.setChecked(service.settings.values["vision_enabled"])
        self.show_overlay.toggled.connect(self.update_display)
        preview_foot.addWidget(self.show_overlay)
        preview_layout.addLayout(preview_foot)
        horizontal.addWidget(preview_card)

        right, side = panel()
        right.setMinimumWidth(228)
        right.setMaximumWidth(318)
        side.addWidget(label("Event risk", "section"))
        self.risk_level = label("Awaiting prediction")
        self.reason = label("Used for event confirmation and recording", "muted", True)
        self.score = label("—", "score")
        self.values = label("", "muted", True)
        for widget in (self.risk_level, self.score, self.reason, self.values):
            side.addWidget(widget)
        side.addStretch()
        side.addWidget(label("Node health", "section"))
        self.health = label("", "muted", True)
        side.addWidget(self.health)
        horizontal.addWidget(right)
        horizontal.setStretchFactor(0, 4)
        horizontal.setStretchFactor(1, 1)
        horizontal.setSizes([850, 290])
        body.addWidget(horizontal, 1)
        self.feedback = label("", "muted", True)
        body.addWidget(self.feedback)
        self.form_error = ""
        settings = service.settings.source
        self.kind.setCurrentIndex(self.kind.findData(settings.type))
        self.change_kind()
        self.source.setText(settings.value)
        shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        shortcut.activated.connect(self.browse_file)
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.update_display)
        self.pause.setToolTip("Pause the preview while monitoring and recording continue")

    def set_active(self, active):
        if active:
            self.timer.start()
            self.update_display()
        else:
            self.timer.stop()

    def toggle_preview(self, paused):
        self.preview_paused = paused
        self.pause.setText("Resume preview" if paused else "Pause preview")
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
        self.pause.setEnabled(running and state["source"] == "streaming")
        if self.preview_paused and not self.pause.isEnabled():
            self.pause.blockSignals(True)
            self.pause.setChecked(False)
            self.pause.blockSignals(False)
            self.preview_paused = False
            self.pause.setText("Pause preview")
        self.stop_button.setEnabled(running and state["source"] != "stopping")
        self.kind.setEnabled(not running)
        self.source.setEnabled(not running)
        self.browse.setEnabled(not running)
        shown_frame = state["frame"] if state["source"] in {"streaming", "eof"} else None
        self.preview.message = SOURCE_STATE.get(state["source"], "Waiting for video")
        generation = state.get("source_generation")
        if self.preview_paused:
            paused_frame = self.preview.item if self.preview.overlay.generation == generation else None
            self.preview.show_frame(paused_frame, source='paused', generation=generation,
                                    overlay_enabled=self.show_overlay.isChecked())
        else:
            self.preview.show_frame(shown_frame, state["prediction"], source=state["source"],
                                    inference=state["inference"], generation=generation, now=state.get("source_now"),
                                    overlay_enabled=self.show_overlay.isChecked(),
                                    display_state=state.get('display_state'))
        description = {"file": "File playback", "rtsp": "RTSP stream", "webcam": "USB camera"}[self.kind.currentData()]
        if self.preview_paused:
            description += "   ·   Preview paused, monitoring continues"
        elif shown_frame:
            description += f"   ·   {shown_frame.fps:.1f} FPS   ·   {datetime.fromtimestamp(shown_frame.captured_at / 1000):%H:%M:%S}"
        self.preview_info.setToolTip(description)
        self.preview_info.setText(self.preview_info.fontMetrics().elidedText(
            description, Qt.TextElideMode.ElideRight, max(120, self.preview_info.width())))
        risk, prediction = state["risk"], state["prediction"]
        warning = state.get("warning")
        warning_title = status_text(warning.level) if warning and warning.level else ''
        if risk is not None:
            self.risk_level.setText(risk.level)
            set_tone(self.risk_level, risk.level)
            self.score.setText(f'{risk.score:.1%}')
            self.reason.setText('Used for event confirmation and recording' + (' (last result)' if state['source'] == 'eof' else ''))
        else:
            set_tone(self.risk_level, "")
            self.risk_level.setText("Awaiting prediction")
            self.reason.setText("Waiting for a valid event risk score")
            self.score.setText("—")
        valid_prediction = prediction is not None and state["inference"] == "ready" and risk is not None
        self.values.setText((f"Model  Now {prediction.current_probability:.1%}  ·  Next 1 s {prediction.future_probability:.1%}"
                             f"\nInference {prediction.inference_ms:.0f} ms   ·   Result age "
                             f"{max(0, state['source_now'] - prediction.timestamp_seconds) * 1000:.0f} ms")
                            if valid_prediction else "Model  Now —  ·  Next 1 s —")
        self.health.setText(f"Inference  {INFER_STATE[state['inference']]}\nModel  {state['model']}\n"
                            f"CPU  {state['cpu']:.0%}    Memory  {state['memory']:.0%}\nPending messages  {state['pending']}")
        event = state["event"]
        critical = risk and risk.level == "CRITICAL" and state["source"] == "streaming"
        alert = ("Critical risk · Event recorded locally" if critical and event else "")
        local_notice = warning_title
        display_state = state.get('display_state')
        if local_notice and display_state is not None and display_state.status == warning.level:
            local_notice += ' · ' + reason_text(display_state)
        message = self.form_error or state["error"] or alert or local_notice
        self.feedback.setText(message)
        self.feedback.setVisible(bool(message))
        serious = self.form_error or state["error"] or alert or (warning and warning.level == "FALL DETECTED")
        set_tone(self.feedback, "CRITICAL" if serious else "WARNING")
