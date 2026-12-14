"""Event playback and live Edge frame display."""

from urllib.parse import urlsplit

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtNetwork import QNetworkRequest
from PySide6.QtWidgets import QHBoxLayout, QSlider, QStyle, QStyleOptionSlider, QWidget

from . import theme
from .widgets import button, label, panel


def playback_time(milliseconds):
    minutes, seconds = divmod(max(milliseconds, 0) // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


class SeekSlider(QSlider):
    seekRequested = Signal(int)
    previewPositionChanged = Signal(int)
    previewEnded = Signal()

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.preview_position = None
        self.setMouseTracking(True)
        self.setMinimumHeight(46)
        self.setMinimumWidth(130)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("回放进度")
        self.setAccessibleDescription("左右方向键移动五秒，上下翻页键移动十秒，Home 到开头，End 到结尾。")
        self.setSingleStep(5000)
        self.setPageStep(10000)
        self.valueChanged.connect(lambda _: self.update())
        theme.theme_state.changed.connect(self.refresh_theme)

    @Slot(str)
    def refresh_theme(self, _mode):
        self.update()

    def position_at(self, x):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), round(x) - 10,
                                              max(1, self.width() - 20), option.upsideDown)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return super().mousePressEvent(event)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setSliderDown(True)
        self.move_preview(event.position().x())
        event.accept()

    def mouseMoveEvent(self, event):
        if self.isEnabled():
            self.move_preview(event.position().x())
        event.accept()

    def move_preview(self, x):
        self.preview_position = self.position_at(x)
        if self.isSliderDown():
            self.setSliderPosition(self.preview_position)
            self.previewPositionChanged.emit(self.preview_position)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.isSliderDown():
            return super().mouseReleaseEvent(event)
        target = self.position_at(event.position().x())
        self.setSliderPosition(target)
        self.setSliderDown(False)
        self.seekRequested.emit(target)
        self.previewEnded.emit()
        self.update()
        event.accept()

    def leaveEvent(self, event):
        if not self.isSliderDown():
            self.clear_preview()
        super().leaveEvent(event)

    def clear_preview(self):
        self.preview_position = None
        self.previewEnded.emit()
        self.update()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.setSliderDown(False)
            self.clear_preview()
        super().changeEvent(event)

    def keyPressEvent(self, event):
        if not self.isEnabled():
            return super().keyPressEvent(event)
        positions = {
            Qt.Key.Key_Left: self.value() - self.singleStep(),
            Qt.Key.Key_Right: self.value() + self.singleStep(),
            Qt.Key.Key_Down: self.value() - self.singleStep(),
            Qt.Key.Key_Up: self.value() + self.singleStep(),
            Qt.Key.Key_PageDown: self.value() - self.pageStep(),
            Qt.Key.Key_PageUp: self.value() + self.pageStep(),
            Qt.Key.Key_Home: self.minimum(), Qt.Key.Key_End: self.maximum(),
        }
        target = positions.get(event.key())
        if target is None:
            return super().keyPressEvent(event)
        target = max(self.minimum(), min(self.maximum(), target))
        self.setValue(target)
        self.seekRequested.emit(target)
        self.preview_position = None
        self.update()
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        width = max(1, self.width() - 20)
        y = self.height() - 13
        value = self.sliderPosition() if self.isSliderDown() else self.value()
        offset = QStyle.sliderPositionFromValue(self.minimum(), self.maximum(), value, width, option.upsideDown)
        x = 10 + offset
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BORDER))
        painter.drawRoundedRect(QRectF(10, y - 2, width, 4), 2, 2)
        painter.setBrush(QColor(theme.ACCENT if self.isEnabled() else theme.MUTED))
        progress = QRectF(x, y - 2, width - offset, 4) if option.upsideDown else QRectF(10, y - 2, offset, 4)
        painter.drawRoundedRect(progress, 2, 2)
        if self.isEnabled():
            radius = 6 if self.isSliderDown() else 5
            painter.drawEllipse(QPointF(x, y), radius, radius)
            if self.hasFocus():
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(theme.ACCENT), 1))
                painter.drawEllipse(QPointF(x, y), 9, 9)
            if self.preview_position is not None:
                text = playback_time(self.preview_position)
                bubble_width = self.fontMetrics().horizontalAdvance(text) + 14
                hover = 10 + QStyle.sliderPositionFromValue(self.minimum(), self.maximum(), self.preview_position,
                                                           width, option.upsideDown)
                left = max(0, min(self.width() - bubble_width, hover - bubble_width / 2))
                bubble = QRectF(left, 0, bubble_width, 23)
                painter.setPen(QPen(QColor(theme.BORDER), 1))
                painter.setBrush(QColor(theme.PANEL))
                painter.drawRoundedRect(bubble, 5, 5)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(bubble, Qt.AlignmentFlag.AlignCenter, text)


class SnapshotSurface(QWidget):
    def __init__(self, height, parent=None):
        super().__init__(parent)
        self.frame = QPixmap()
        self.setMinimumHeight(height)
        self.setAccessibleName("Edge 实时画面")

    def set_frame(self, frame):
        self.frame = frame
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#080D14"))
        if not self.frame.isNull():
            image = self.frame.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - image.width()) // 2
            y = (self.height() - image.height()) // 2
            painter.drawPixmap(x, y, image)


class SnapshotFeed:
    """Poll a signed JPEG URL without blocking Qt or buffering stale frames."""

    def __init__(self, surface, message, network, renew, *, interval=220):
        self.surface = surface
        self.message = message
        self.network = network
        self.renew = renew
        self.url = QUrl()
        self.reply = None
        self.timer = QTimer(surface)
        self.timer.setInterval(interval)
        self.timer.timeout.connect(self.poll)

    def start(self, url):
        self.stop()
        self.url = QUrl(url)
        self.message.setText("等待 Edge 视频帧…")
        self.timer.start()
        self.poll()

    def stop(self):
        self.timer.stop()
        self.url = QUrl()
        if self.reply:
            reply, self.reply = self.reply, None
            reply.abort()
        self.surface.set_frame(QPixmap())

    def poll(self):
        if self.reply or self.url.isEmpty():
            return
        request = QNetworkRequest(self.url)
        request.setTransferTimeout(2500)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                             QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = self.network.get(request)
        self.reply = reply
        reply.finished.connect(lambda: self.frame_ready(reply))

    def frame_ready(self, reply):
        if reply is not self.reply:
            reply.deleteLater()
            return
        self.reply = None
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        frame = QPixmap()
        content_type = str(reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader))
        if status == 200 and content_type.lower().split(";", 1)[0] == "image/jpeg":
            frame.loadFromData(reply.readAll(), "JPEG")
        reply.deleteLater()
        self.surface.set_frame(frame)
        if not frame.isNull():
            self.message.setText("Edge 实时画面")
        elif status in {401, 403, 404, 410}:
            self.stop()
            self.message.setText("正在更新视频授权…")
            self.renew()
        elif status == 503:
            self.message.setText("Edge 暂无可用视频帧。")
        else:
            self.message.setText("视频连接中断，正在重试…")


class MjpegFeed:
    def __init__(self, surface, message, network, renew):
        self.surface, self.message, self.network, self.renew = surface, message, network, renew
        self.reply = None
        self.pending = bytearray()
        self.received_frame = False

    def start(self, url):
        self.stop()
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(8000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        reply = self.reply = self.network.get(request)
        reply.readyRead.connect(lambda: self.read_frames(reply))
        reply.finished.connect(lambda: self.finished(reply))
        self.message.setText("等待 Edge 视频帧…")

    def stop(self):
        self.pending.clear()
        self.received_frame = False
        if self.reply:
            reply, self.reply = self.reply, None
            reply.abort()
        self.surface.set_frame(QPixmap())

    def read_frames(self, reply):
        status = QNetworkRequest.Attribute.HttpStatusCodeAttribute
        content = str(reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader))
        if reply is not self.reply or reply.attribute(status) != 200:
            return
        if content.lower().split(";", 1)[0].strip() != "multipart/x-mixed-replace":
            reply.abort()
            return
        self.pending.extend(bytes(reply.readAll()))
        latest = QPixmap()
        while True:
            start = self.pending.find(b"\xff\xd8")
            if start == -1:
                self.pending[:] = self.pending[-1:]
                break
            end = self.pending.find(b"\xff\xd9", start + 2)
            if end == -1:
                del self.pending[:start]
                if len(self.pending) > 4 * 1024 * 1024:
                    reply.abort()
                    return
                break
            latest.loadFromData(bytes(self.pending[start:end + 2]), "JPEG")
            del self.pending[:end + 2]
        if not latest.isNull():
            self.received_frame = True
            self.surface.set_frame(latest)
            self.message.setText("Edge 实时画面")

    def finished(self, reply):
        if reply is self.reply:
            self.reply = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            normal_end = self.received_frame and reply.error() == reply.NetworkError.NoError
            if normal_end or status in {401, 403, 404, 410}:
                self.renew()
            else:
                self.message.setText("实时视频连接已断开，请重新打开视频。")
        reply.deleteLater()


class VideoPanel:
    def __init__(self, empty="选择事件并加载回放。", *, heading=None):
        self.widget, layout = panel()
        if heading:
            layout.addWidget(label(heading, "section"))
        self.video = QVideoWidget()
        self.video.setMinimumHeight(190)
        self.video.setStyleSheet("background: #080D14; border-radius: 6px;")
        self.video.setAccessibleName("视频预览")
        layout.addWidget(self.video, 1)
        self.snapshot = None
        self.failed = False
        self.message = label(empty, "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        controls = QHBoxLayout()
        self.controls = controls
        layout.addLayout(controls)
        self.player = QMediaPlayer(self.widget)
        self.audio = QAudioOutput(self.widget)
        self.audio.setMuted(True)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.toggle = button("播放", self.toggle_playback)
        self.toggle.setEnabled(False)
        controls.addWidget(self.toggle)
        self.slider = SeekSlider()
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)
        self.slider.seekRequested.connect(self.seek_to)
        self.slider.previewPositionChanged.connect(self.preview_position)
        self.slider.previewEnded.connect(self.update_progress)
        controls.addWidget(self.slider, 1)
        self.clock = label("00:00 / 00:00", "muted")
        controls.addWidget(self.clock)
        self.player.durationChanged.connect(self.update_progress)
        self.player.positionChanged.connect(self.update_progress)
        self.player.seekableChanged.connect(self.update_progress)
        self.player.playbackStateChanged.connect(self.update_playback)
        self.player.errorOccurred.connect(self.report_error)
        self.player.mediaStatusChanged.connect(self.update_state)
        self.update_playback(self.player.playbackState())

    def stop(self):
        if self.snapshot:
            self.snapshot.stop()
            self.snapshot.surface.hide()
            self.video.show()
            self.show_playback_controls(True)
        self.player.stop()
        self.player.setSource(QUrl())
        self.failed = False
        self.toggle.setEnabled(False)
        self.slider.clear_preview()
        self.update_progress()

    def load(self, url, *, loop=False):
        parts = urlsplit(str(url))
        if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
            self.stop()
            self.message.setText("未收到有效的 HTTP(S) 视频地址。")
            return
        if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
            self.stop()
            self.message.setText("远程录像地址必须使用 HTTPS。")
            return
        self.failed = False
        self.message.setText("正在加载视频…")
        self.player.setLoops(QMediaPlayer.Loops.Infinite if loop else QMediaPlayer.Loops.Once)
        self.player.setSource(QUrl(str(url)))
        self.player.play()

    def show_playback_controls(self, visible):
        for index in range(self.controls.count()):
            self.controls.itemAt(index).widget().setVisible(visible)

    def open_snapshots(self, url, network, renew, *, mjpeg=False):
        self.player.stop()
        self.player.setSource(QUrl())
        self.video.hide()
        self.show_playback_controls(False)
        feed_type = MjpegFeed if mjpeg else SnapshotFeed
        if self.snapshot is None or not isinstance(self.snapshot, feed_type):
            if self.snapshot:
                self.snapshot.stop()
                self.snapshot.surface.deleteLater()
            surface = SnapshotSurface(190)
            self.widget.layout().insertWidget(self.widget.layout().indexOf(self.video) + 1, surface, 1)
            self.snapshot = feed_type(surface, self.message, network, renew)
        self.snapshot.renew = renew
        self.snapshot.surface.show()
        self.snapshot.start(url)

    def report_error(self, error, message):
        if error != QMediaPlayer.Error.NoError:
            self.failed = True
            self.message.setText("视频无法播放。请刷新授权链接，或在诊断中检查视频服务。")
            self.toggle.setEnabled(False)
            self.slider.setEnabled(False)

    def update_state(self, state):
        if state in {QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia}:
            self.failed = False
            self.message.setText("视频已加载 · 静音")
            self.toggle.setEnabled(True)
        elif state == QMediaPlayer.MediaStatus.EndOfMedia:
            self.message.setText("回放已结束")
            self.toggle.setEnabled(True)
        elif state in {QMediaPlayer.MediaStatus.NoMedia, QMediaPlayer.MediaStatus.LoadingMedia,
                       QMediaPlayer.MediaStatus.InvalidMedia}:
            self.toggle.setEnabled(False)
            if state == QMediaPlayer.MediaStatus.InvalidMedia:
                self.failed = True
        elif state == QMediaPlayer.MediaStatus.StalledMedia:
            self.message.setText("正在缓冲视频…")
        self.update_playback(self.player.playbackState())
        self.update_progress()

    def update_progress(self, *_):
        duration, position = self.player.duration(), self.player.position()
        if self.slider.maximum() != duration:
            self.slider.setMaximum(duration)
        if not self.slider.isSliderDown():
            self.slider.setValue(position)
        self.slider.setEnabled(bool(duration and self.player.isSeekable() and self.toggle.isEnabled() and not self.failed))
        if not self.slider.isSliderDown():
            self.preview_position(position)

    def preview_position(self, position):
        self.clock.setText(f"{self.format_time(position)} / {self.format_time(self.player.duration())}")

    def seek_to(self, position):
        if self.slider.isEnabled():
            self.player.setPosition(max(0, min(self.player.duration(), position)))

    @staticmethod
    def format_time(milliseconds):
        return playback_time(milliseconds)

    def update_playback(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        ended = self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
        self.toggle.setText("暂停" if playing else "重新播放" if ended else "播放")
        self.toggle.setAccessibleName("暂停回放" if playing else "播放回放")
        icon = QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay
        self.toggle.setIcon(self.toggle.style().standardIcon(icon))

    def toggle_playback(self):
        if not self.toggle.isEnabled():
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.message.setText("回放已暂停")
        else:
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()
