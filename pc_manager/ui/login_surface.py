"""Native 16:9 login composition matching the supplied EquiGuard reference."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from pc_manager import __version__

from . import theme
from .login_controls import ThemeButton


def line_icon(name, color, size=24):
    """Render the shipped Lucide-style line geometry using native Qt."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 12, size / 12)
    painter.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if name == "shield":
        path = QPainterPath(QPointF(12, 3))
        path.lineTo(20, 6)
        path.lineTo(20, 12)
        path.cubicTo(20, 16, 16, 20, 12, 22)
        path.cubicTo(8, 20, 4, 16, 4, 12)
        path.lineTo(4, 6)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(8.5, 12), QPointF(11, 14.5))
        painter.drawLine(QPointF(11, 14.5), QPointF(15.5, 10))
    elif name == "enter":
        painter.drawLine(QPointF(9, 3), QPointF(4, 3))
        painter.drawLine(QPointF(4, 3), QPointF(4, 21))
        painter.drawLine(QPointF(4, 21), QPointF(9, 21))
        painter.drawLine(QPointF(10, 12), QPointF(22, 12))
        painter.drawLine(QPointF(17, 7), QPointF(22, 12))
        painter.drawLine(QPointF(22, 12), QPointF(17, 17))
    elif name == "moon":
        path = QPainterPath(QPointF(19, 15))
        path.cubicTo(11, 18, 6, 10, 10, 4)
        path.cubicTo(3, 5, 1, 13, 6, 18)
        path.cubicTo(11, 23, 18, 21, 19, 15)
        painter.drawPath(path)
    elif name == "sun":
        painter.drawEllipse(QRectF(8, 8, 8, 8))
        for start, end in (
            ((12, 2), (12, 5)), ((12, 19), (12, 22)), ((2, 12), (5, 12)), ((19, 12), (22, 12)),
            ((5, 5), (7, 7)), ((17, 17), (19, 19)), ((5, 19), (7, 17)), ((17, 7), (19, 5)),
        ):
            painter.drawLine(QPointF(*start), QPointF(*end))
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


class LoginMark(QLabel):
    def __init__(self, name, parent):
        super().__init__(parent)
        self.name = name

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.BORDER), max(1, self.width() / 40)) if self.name == "shield" else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT_BG))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.drawRoundedRect(rect, self.width() * .25, self.height() * .25)
        icon_size = int(self.width() * .55)
        icon = line_icon(self.name, theme.ACCENT, icon_size)
        icon.paint(painter, (self.width() - icon_size) // 2, (self.height() - icon_size) // 2, icon_size, icon_size)


class LoginSurface(QDialog):
    theme_changed = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.setMinimumSize(736, 414)
        self.resize(1280, 720)
        self.canvas = QFrame(self)
        self.canvas.setObjectName("loginCanvas")
        self.brand_icon = LoginMark("shield", self.canvas)
        self.brand = QLabel("守衡 · EquiGuard", self.canvas)
        self.brand.setObjectName("loginBrand")
        self.subtitle = QLabel("跌倒预警值班台", self.canvas)
        self.subtitle.setObjectName("loginSubtitle")
        self.card = QFrame(self.canvas)
        self.card.setObjectName("loginCard")
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(28, 28, 28, 28)
        self.card_layout.setSpacing(10)
        self.card_icon = LoginMark("enter", self.card)
        self.card_layout.addWidget(self.card_icon)
        self.heading = QLabel("连接值班台", self.card)
        self.heading.setObjectName("loginHeading")
        self.card_layout.addWidget(self.heading)
        self.description = QLabel("连接后继续查看监控与告警。", self.card)
        self.description.setObjectName("loginDescription")
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setWordWrap(True)
        self.card_layout.addWidget(self.description)
        self.theme_button = ThemeButton(self.canvas)
        self.theme_button.setObjectName("loginTheme")
        self.theme_button.clicked.connect(lambda: self.set_theme("dark" if theme.current_theme() == "light" else "light"))
        self.version = QLabel(f"EquiGuard {__version__}", self.canvas)
        self.version.setObjectName("loginVersion")
        self.cancel = QPushButton(self.canvas)
        self.cancel.setObjectName("loginCancel")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.card_width = 360
        self._scale = 1
        theme.theme_state.changed.connect(self.refresh_appearance)

    def set_theme(self, mode):
        previous = theme.current_theme()
        position = self.theme_button.nightProgress
        animate = self.theme_button.last_input == "pointer"
        theme.apply_theme(QApplication.instance(), mode)
        if previous == mode:
            self.refresh_appearance(mode)
        self.theme_button.nightProgress = position
        self.theme_button.set_mode(mode, animate=animate)
        self.theme_changed.emit(mode)

    def refresh_appearance(self, _=None):
        scale = self._scale
        colors = theme.PALETTES[theme.current_theme()]
        px = lambda value: max(1, round(value * scale))
        self.canvas.setStyleSheet(f"""
QFrame#loginCanvas {{ background: {colors['BG']}; border: 1px solid {colors['BORDER']}; border-radius: {px(12)}px; }}
#loginCanvas * {{ font-family: 'Segoe UI', 'Microsoft YaHei UI'; font-size: {px(12)}px; }}
QFrame#loginCard {{ background: {colors['PANEL']}; border: 1px solid {colors['BORDER']}; border-radius: {px(13)}px; }}
QFrame#loginCard QLabel {{ border: none; background: transparent; }}
QLabel#loginBrand {{ font-size: {px(19)}px; font-weight: 600; color: {colors['TEXT']}; }}
QLabel#loginSubtitle, QLabel#loginVersion {{ color: {colors['QUIET']}; font-size: {px(11)}px; border: none; }}
QLabel#loginHeading {{ font-size: {px(25)}px; font-weight: 600; color: {colors['TEXT']}; }}
QLabel#loginDescription {{ color: {colors['MUTED']}; font-size: {px(12)}px; }}
QFrame#loginAccount {{ background: {colors['BG']}; border: 1px solid {colors['BORDER']}; border-radius: {px(8)}px; }}
QLabel#loginAccountName {{ font-weight: 500; font-size: {px(13)}px; }}
QLabel#loginAccountHint {{ color: {colors['QUIET']}; font-size: {px(11)}px; }}
QLabel#loginNote {{ color: {colors['QUIET']}; font-size: {px(11)}px; }}
QPushButton#loginTheme, QPushButton#loginCancel {{ background: transparent; border: none; color: {colors['MUTED']}; font-size: {px(12)}px; font-weight: 400; padding: 0; min-height: 0; }}
QPushButton#loginTheme:hover, QPushButton#loginCancel:hover {{ color: {colors['ACCENT']}; }}
QPushButton#loginTheme:focus, QPushButton#loginCancel:focus {{ border: 1px solid {colors['ACCENT']}; }}
QComboBox#loginEnvironment {{ background: {colors['PANEL']}; border: 1px solid {colors['BORDER']}; border-radius: {px(14)}px; color: {colors['MUTED']}; font-size: {px(11)}px; padding: {px(2)}px {px(20)}px {px(2)}px {px(12)}px; min-height: {px(23)}px; }}
QComboBox#loginEnvironment:hover {{ border-color: {colors['MUTED']}; }}
QComboBox#loginEnvironment:focus {{ border: 1px solid {colors['ACCENT']}; color: {colors['TEXT']}; }}
QComboBox#loginEnvironment:disabled {{ color: {colors['DISABLED']}; background: {colors['INSET']}; }}
QComboBox#loginEnvironment::drop-down {{ width: {px(18)}px; border: none; }}
QFrame#loginCard QLineEdit {{ min-height: {px(22)}px; padding: {px(5)}px {px(8)}px; font-size: {px(12)}px; }}
QFrame#loginCard QPushButton {{ padding: {px(5)}px {px(9)}px; min-height: {px(23)}px; font-size: {px(12)}px; }}
QFrame#loginCard QPushButton#loginPrimary {{ min-height: {px(28)}px; font-size: {px(14)}px; border-radius: {px(7)}px; }}
QFrame#loginCard QPushButton#loginPrimary:hover {{ border-color: {colors['TEXT']}; }}
QFrame#loginCard QPushButton#loginPrimary:focus {{ border: 2px solid {colors['TEXT']}; }}
QFrame#loginCard QPushButton#loginPrimary:disabled {{ background: {colors['ACCENT_BG']}; border-color: {colors['BORDER']}; color: {colors['MUTED']}; }}
QFrame#loginCanvas QLabel[kind="muted"] {{ color: {colors['MUTED']}; }}
QFrame#loginCanvas QLabel[kind="error"] {{ color: {colors['RED']}; }}
""")
        dark = theme.current_theme() == "dark"
        self.theme_button.set_mode("dark" if dark else "light")
        self.brand_icon.update()
        self.card_icon.update()

    def arrange(self):
        scale = min(self.width() / 1024, self.height() / 576)
        self._scale = scale
        px = lambda value: round(value * scale)
        width, height = px(1024), px(576)
        self.canvas.setGeometry((self.width() - width) // 2, (self.height() - height) // 2, width, height)
        self.brand_icon.setGeometry(px(32), px(34), px(32), px(34))
        self.brand.setGeometry(px(76), px(28), px(300), px(28))
        self.subtitle.setGeometry(px(76), px(58), px(240), px(16))
        self.theme_button.setGeometry(px(28), px(524), px(185), px(32))
        self.cancel.setGeometry(px(442), px(528), px(140), px(28))
        self.version.setGeometry(px(780), px(533), px(210), px(18))
        self.version.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.card_icon.setFixedSize(px(40), px(40))
        inset, spacing = (22, 7) if self.card_width > 360 else (28, 10)
        self.card_layout.setContentsMargins(px(inset), px(inset), px(inset), px(inset))
        self.card_layout.setSpacing(px(spacing))
        self.refresh_appearance()
        self.card.setFixedWidth(px(self.card_width))
        self.card_layout.activate()
        card_height = self.card.sizeHint().height()
        self.card.resize(self.card.width(), card_height)
        self.card.move((width - self.card.width()) // 2, max(px(82), (height - card_height) // 2))
        if hasattr(self, "environment"):
            self.environment.setGeometry(px(788), px(32), px(204), px(30))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()
