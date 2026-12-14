"""Native feedback for login controls, with state driven by actual actions."""

import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QEvent, QEasingCurve, QPointF, Property, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QStyle, QStyleOptionButton

from . import theme


def reduced_motion():
    app = QApplication.instance()
    if app and app.property("workstationReducedMotion"):
        return True
    return system_reduced_motion()


def system_reduced_motion():
    app = QApplication.instance()
    preference = app.property("reduceMotion") if app else None
    if preference is not None:
        return bool(preference)
    if sys.platform == "win32":
        enabled = wintypes.BOOL(True)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return not enabled.value
    return False


def ease_out():
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(.23, 1), QPointF(.32, 1), QPointF(1, 1))
    return curve


def retarget(animation, value, target, *, animate=True):
    animation.stop()
    if not animate or reduced_motion():
        animation.targetObject().setProperty(animation.propertyName().data().decode(), target)
        return
    animation.setStartValue(value)
    animation.setEndValue(target)
    animation.start()


class FeedbackButton(QPushButton):
    """Small pointer feedback and a request indicator without changing layout."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.last_input = None
        self._press = 0.
        self._busy = False
        self._phase = 0.
        self.press_animation = QPropertyAnimation(self, b"pressProgress", self)
        self.press_animation.setDuration(120)
        self.press_animation.setEasingCurve(ease_out())
        self.busy_timer = QTimer(self)
        self.busy_timer.setInterval(30)
        self.busy_timer.timeout.connect(self.tick_busy)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @Property(float)
    def pressProgress(self):
        return self._press

    @pressProgress.setter
    def pressProgress(self, value):
        self._press = value
        self.update()

    def mousePressEvent(self, event):
        self.last_input = "pointer"
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            retarget(self.press_animation, self._press, 1.)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        retarget(self.press_animation, self._press, 0.)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        self.last_input = "keyboard"
        retarget(self.press_animation, self._press, 0., animate=False)
        super().keyPressEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            retarget(self.press_animation, self._press, 0., animate=False)
        super().changeEvent(event)

    def set_busy(self, value):
        self._busy = value
        if value and self.isVisible() and not reduced_motion():
            self.busy_timer.start()
        else:
            self.busy_timer.stop()
        self.update()

    def tick_busy(self):
        if reduced_motion():
            self.busy_timer.stop()
        else:
            self._phase = (self._phase + 12) % 360
        self.update()

    def hideEvent(self, event):
        self.busy_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._busy:
            self.set_busy(True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        factor = 1 - .015 * self._press
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(factor, factor)
        painter.translate(-self.width() / 2, -self.height() / 2)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        if self._busy:
            size = min(17., self.height() * .4)
            rect = QRectF(self.height() * .4, (self.height() - size) / 2, size, size)
            painter.setPen(QPen(QColor(theme.MUTED), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(rect, int(self._phase * 16), 250 * 16)


class RevealButton(FeedbackButton):
    def __init__(self, password):
        super().__init__("显示")
        self.password = password
        self._reveal = 0.
        self._restore_focus = False
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.animation = QPropertyAnimation(self, b"revealProgress", self)
        self.animation.setDuration(160)
        self.animation.setEasingCurve(ease_out())
        theme.theme_state.changed.connect(self.refresh_icon)
        self.refresh_icon()

    @Property(float)
    def revealProgress(self):
        return self._reveal

    @revealProgress.setter
    def revealProgress(self, value):
        self._reveal = value
        self.refresh_icon()

    def mousePressEvent(self, event):
        self._restore_focus = self.password.hasFocus()
        super().mousePressEvent(event)

    def reveal(self, shown, *, user=False):
        cursor = self.password.cursorPosition()
        start, end = self.password.selectionStart(), self.password.selectionEnd()
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)
        if start >= 0:
            if cursor == start:
                self.password.setSelection(end, start - end)
            else:
                self.password.setSelection(start, end - start)
        else:
            self.password.setCursorPosition(cursor)
        if user and self.last_input == "pointer" and self._restore_focus:
            self.password.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setText("隐藏" if shown else "显示")
        self.setAccessibleName("隐藏密码" if shown else "显示密码")
        retarget(self.animation, self._reveal, float(shown), animate=user and self.last_input == "pointer")

    def refresh_icon(self, *_):
        image = QPixmap(40, 40)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(40 / 24, 40 / 24)
        painter.setPen(QPen(QColor(theme.MUTED), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        eye = QPainterPath(QPointF(3, 12))
        eye.cubicTo(7, 5, 17, 5, 21, 12)
        eye.cubicTo(17, 19, 7, 19, 3, 12)
        painter.drawPath(eye)
        painter.drawEllipse(QRectF(9.5, 9.5, 5, 5))
        line = 1 - self._reveal
        if line > .001:
            painter.drawLine(QPointF(5, 4), QPointF(5 + 14 * line, 4 + 16 * line))
        painter.end()
        image.setDevicePixelRatio(2)
        self.setIcon(QIcon(image))


class ThemeButton(FeedbackButton):
    """Sun and moon state marker that can reverse during a pointer toggle."""

    def __init__(self, parent):
        super().__init__("", parent)
        self._night = float(theme.current_theme() == "dark")
        self.animation = QPropertyAnimation(self, b"nightProgress", self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(ease_out())

    @Property(float)
    def nightProgress(self):
        return self._night

    @nightProgress.setter
    def nightProgress(self, value):
        self._night = value
        self.update()

    def set_mode(self, mode, *, animate=False):
        retarget(self.animation, self._night, float(mode == "dark"), animate=animate)
        self.setText("切换到浅色模式" if mode == "dark" else "切换到深色模式")
        self.setAccessibleName(self.text())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        factor = 1 - .015 * self._press
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(factor, factor)
        painter.translate(-self.width() / 2, -self.height() / 2)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = QIcon()
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        unit = self.fontMetrics().height() / 15
        painter.setPen(QColor(theme.MUTED))
        painter.drawText(QRectF(28 * unit, 0, self.width() - 28 * unit, self.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        size = 16 * unit
        center = QPointF(10 * unit, self.height() / 2)
        painter.setPen(QPen(QColor(theme.MUTED), 1.35 * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(center.x() - size / 4, center.y() - size / 4, size / 2, size / 2))
        if self._night < .99:
            painter.save()
            painter.setOpacity(1 - self._night)
            for angle in range(0, 360, 45):
                painter.save()
                painter.translate(center)
                painter.rotate(angle)
                painter.drawLine(QPointF(0, -size * .4), QPointF(0, -size * .55))
                painter.restore()
            painter.restore()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BG))
        painter.drawEllipse(QRectF(center.x() + size * (.3 - .25 * self._night), center.y() - size * (.7 - .3 * self._night), size * .55, size * .55))
