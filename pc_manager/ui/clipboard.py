"""Native copy feedback tied to a successful clipboard write."""

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QPushButton, QStyle


def copy_text(text):
    try:
        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        return clipboard.text() == text
    except (RuntimeError, TypeError):
        return False


class CopyButton(QPushButton):
    copied = Signal()
    failed = Signal()

    def __init__(self, text, value, parent=None):
        super().__init__(text, parent)
        self.idle_text = text
        self.value = value
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.setMinimumWidth(max(self.sizeHint().width(), self.fontMetrics().horizontalAdvance("已复制") + 52))
        self.reset_timer = QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.setInterval(1600)
        self.reset_timer.timeout.connect(self.reset_feedback)
        self.clicked.connect(self.copy)

    def copy(self):
        try:
            successful = copy_text(self.value())
        except (RuntimeError, TypeError):
            successful = False
        if not successful:
            self.reset_feedback()
            self.failed.emit()
            return
        self.setText("已复制")
        self.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
        self.setAccessibleName(f"{self.idle_text}，已复制到剪贴板")
        self.reset_timer.start()
        self.copied.emit()

    def reset_feedback(self):
        self.reset_timer.stop()
        self.setText(self.idle_text)
        self.setIcon(QIcon())
        self.setAccessibleName(self.idle_text)
