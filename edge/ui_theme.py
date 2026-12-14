"""Native Qt controls shared by the Edge console."""

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

from .ui_glyphs import GLYPHS


LIGHT = {
    "bg": "#f3f6f9", "rail": "#fbfcfe", "surface": "#ffffff", "hover": "#f5faf9",
    "border": "#dce4ec", "faint": "#e8eef3", "text": "#243242", "muted": "#5f7183",
    "green": "#147f70", "red": "#b74759", "amber": "#94630e", "blue": "#3f7198",
    "tint": "#e4f3ed", "primary": "#147f70", "on_primary": "#ffffff", "pressed": "#10695e",
}
DARK = {
    "bg": "#101720", "rail": "#0c121a", "surface": "#17212d", "hover": "#1d2a38",
    "border": "#2b3948", "faint": "#23303e", "text": "#edf3f8", "muted": "#a9bacb",
    "green": "#8bdbc3", "red": "#eda0aa", "amber": "#e4c084", "blue": "#8ab9dc",
    "tint": "#193a35", "primary": "#8bdbc3", "on_primary": "#10241e", "pressed": "#66cbb1",
}


def stylesheet(dark):
    colors = DARK if dark else LIGHT
    return """
    QWidget {{color:{text}; font-family:'Microsoft YaHei UI'; font-size:13px;}}
    QMainWindow, QDialog, QWidget#canvas, QStackedWidget, QScrollArea, QWizardPage {{background:{bg};}}
    QScrollArea {{border:0;}}
    QLabel, QCheckBox {{background:transparent;}}
    QLabel[role="muted"], QLabel[role="caption"] {{color:{muted};}}
    QLabel[role="caption"] {{font-size:11px;}}
    QLabel[role="title"] {{font-size:20px; font-weight:700;}}
    QLabel[role="section"] {{font-size:15px; font-weight:700;}}
    QLabel[role="brand"] {{font:700 16px 'Microsoft YaHei UI';}}
    QLabel[role="score"] {{font:600 38px 'Segoe UI';}}
    QLabel[role="metric"] {{font:600 26px 'Segoe UI';}}
    QLabel[role="error"], QLabel[tone="CRITICAL"] {{color:{red}; font-weight:600;}}
    QLabel[role="hint"], QLabel[tone="SAFE"] {{color:{green}; font-weight:600;}}
    QLabel[tone="WARNING"] {{color:{amber}; font-weight:600;}}
    QFrame#navigation {{background:{rail}; border-right:1px solid {border};}}
    QFrame#topbar {{background:{surface}; border-bottom:1px solid {border};}}
    QFrame#footer {{background:{rail}; border-top:1px solid {border};}}
    QFrame#panel {{background:{surface}; border:1px solid {border}; border-radius:9px;}}
    QFrame#separator {{background:{border}; border:none;}}
    QPushButton, QComboBox, QLineEdit, QDateEdit, QDoubleSpinBox, QSpinBox {{
        background:{surface}; border:1px solid {border}; border-radius:6px;
        min-height:30px; padding:0 9px; selection-background-color:{primary}; selection-color:{on_primary};
    }}
    QLineEdit, QComboBox, QDateEdit, QDoubleSpinBox, QSpinBox {{border-color:{muted};}}
    QPlainTextEdit {{background:{surface}; border:1px solid {muted}; border-radius:6px; padding:6px;}}
    QPlainTextEdit:focus {{border-color:{green};}}
    QPushButton:hover {{background:{hover}; border-color:{green};}}
    QPushButton:pressed {{background:{tint};}}
    QPushButton[primary="true"] {{background:{primary}; color:{on_primary}; font-weight:600; border-color:{primary};}}
    QPushButton[primary="true"]:hover, QPushButton[primary="true"]:pressed {{background:{pressed};}}
    QPushButton#nav, QPushButton#flat {{background:transparent; border:1px solid transparent; color:{muted};}}
    QPushButton#nav {{text-align:left; padding:0 10px;}}
    QPushButton#nav[compact="true"] {{text-align:center; padding:0;}}
    QPushButton#nav:hover, QPushButton#flat:hover {{background:{hover}; color:{text}; border-color:{border};}}
    QPushButton#nav:checked, QPushButton#accent {{background:{tint}; color:{green}; border-color:{border};}}
    QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled {{background:{faint}; color:{muted}; border-color:{border};}}
    QPushButton:focus, QPushButton#nav:focus, QPushButton#flat:focus, QComboBox:focus,
    QLineEdit:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTableWidget:focus {{border:1px solid {green};}}
    QPushButton[primary="true"]:focus {{border:2px solid {text};}}
    QLineEdit[invalid="true"] {{border:2px solid {red};}}
    QTableWidget, QComboBox QAbstractItemView, QMenu {{
        background:{surface}; alternate-background-color:{rail}; border:1px solid {border};
        gridline-color:{faint}; selection-background-color:{tint}; selection-color:{text}; border-radius:6px;
    }}
    QTableWidget::item {{padding:0 7px;}}
    QHeaderView::section {{background:{rail}; color:{muted}; border:0; border-bottom:1px solid {border};
        padding:7px 4px; font-weight:600;}}
    QHeaderView::section:hover, QMenu::item:selected {{background:{tint}; color:{green};}}
    QMenu::item {{padding:8px 20px;}}
    QProgressBar {{text-align:center; border:1px solid {border}; background:{rail}; color:{text};}}
    QProgressBar::chunk {{background:{tint};}}
    QSplitter::handle {{background:transparent;}}
    QToolTip {{background:{surface}; color:{text}; border:1px solid {muted}; padding:3px;}}
    QScrollBar:vertical {{background:{bg}; width:10px;}}
    QScrollBar::handle:vertical {{background:{muted}; min-height:20px; border-radius:4px;}}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
    """.format(**colors)


@lru_cache(maxsize=128)
def icon(name, color, size=18):
    xml = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
           f'{GLYPHS[name]}</svg>')
    image = QPixmap(size * 2, size * 2)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(xml.encode()).render(painter)
    painter.end()
    image.setDevicePixelRatio(2)
    result = QIcon(image)
    result.addPixmap(image, QIcon.Mode.Active)
    result.addPixmap(image, QIcon.Mode.Selected)
    return result


def set_tone(widget, tone):
    if widget.property("tone") != tone:
        widget.setProperty("tone", tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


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
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    return widget, layout


def primary(text):
    button = QPushButton(text)
    button.setProperty("primary", True)
    return button


def keep_short(widget, text, width):
    widget.setToolTip(text)
    widget.setText(widget.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width))
