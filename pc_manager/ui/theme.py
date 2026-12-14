"""EquiGuard reference palette and native Qt appearance."""

import re

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette

BG = "#101922"
PANEL = "#182632"
INSET = "#13212C"
BORDER = "#324651"
TEXT = "#F0F6F6"
MUTED = "#ACBDC4"
ACCENT = "#87DBD1"
GREEN = "#77E3BE"
AMBER = "#F6C574"
RED = "#FFA5A1"

STYLE = f"""
QWidget {{ color: {TEXT}; font-family: 'Microsoft YaHei UI'; font-size: 13px; }}
QMainWindow, QDialog, QWidget#workspace {{ background: {BG}; }}
QFrame#sidebar {{ background: #12202A; border-right: 1px solid {BORDER}; }}
QFrame#topbar {{ background: #12202A; border-bottom: 1px solid {BORDER}; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#room {{ background: {INSET}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#queueRow {{ background: {INSET}; border: 1px solid {BORDER}; border-left: 3px solid #5B7280; border-radius: 7px; }}
QFrame#queueRow[level="CRITICAL"] {{ border-left-color: {RED}; }}
QFrame#queueRow[level="WARNING"] {{ border-left-color: {AMBER}; }}
QFrame#connectionBar {{ background: #302921; border-bottom: 1px solid #64503A; }}
QFrame#noticeBar {{ background: #15232F; border-top: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel[kind="muted"] {{ color: {MUTED}; }}
QLabel[kind="tableState"] {{ color: {MUTED}; padding-bottom: 2px; }}
QLabel[kind="error"], QLabel[kind="connection"][state="bad"] {{ color: {RED}; }}
QLabel[kind="success"], QLabel[kind="connection"][state="good"] {{ color: {GREEN}; }}
QLabel[kind="warning"], QLabel[kind="connection"][state="waiting"] {{ color: {AMBER}; }}
QLabel[kind="eyebrow"] {{ color: {ACCENT}; font-size: 11px; font-weight: 700; }}
QLabel[kind="title"] {{ font-size: 28px; font-weight: 700; }}
QLabel[kind="section"] {{ font-size: 16px; font-weight: 700; }}
QLabel[kind="brand"] {{ font-family: 'Segoe UI'; font-size: 22px; font-weight: 750; }}
QLabel[kind="metric"] {{ font-family: 'Segoe UI'; font-size: 32px; font-weight: 750; }}
QLabel[kind="status"], QLabel[kind="connection"] {{ font-weight: 700; font-size: 12px; }}
QPushButton {{
    background: #253944; border: 2px solid #38525E; border-radius: 6px;
    padding: 6px 12px; font-weight: 600; min-height: 22px;
}}
QPushButton:hover {{ background: #304955; }}
QPushButton:pressed {{ background: #395762; }}
QPushButton:disabled {{ background: #202B38; border-color: #2B3949; color: #8190A3; }}
QPushButton#demoToggle:checked:enabled {{ background: #493B28; border-color: #937543; color: {AMBER}; }}
QPushButton#demoToggle:checked:focus {{ border-color: #EEF9FF; }}
QPushButton[primary="true"] {{ background: {ACCENT}; border-color: {ACCENT}; color: #102231; }}
QPushButton[primary="true"]:hover {{ background: #ACEEE6; }}
QPushButton[primary="true"]:pressed {{ background: #67C9BD; }}
QPushButton[primary="true"]:disabled {{ background: #264653; color: #A1B4BB; border-color: #375867; }}
QPushButton#nav {{ text-align: left; border-color: transparent; background: transparent; color: {MUTED}; }}
QPushButton#nav:hover {{ background: #253943; color: {TEXT}; }}
QPushButton#nav {{ padding: 4px 10px; }}
QPushButton#nav:checked {{ background: #203D43; border-color: #3C676D; color: {ACCENT}; }}
QPushButton:focus, QPushButton#nav:focus, QPushButton#nav:checked:focus {{ border-color: #EEF9FF; }}
QPushButton[primary="true"]:focus {{ border-color: #102231; }}
QLineEdit, QComboBox, QPlainTextEdit, QDateEdit {{
    background: {INSET}; border: 1px solid #4A606D; border-radius: 6px;
    min-height: 25px; padding: 5px 8px; selection-background-color: #2B5661;
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QDateEdit:focus, QTableWidget:focus, QListWidget:focus {{
    border: 1px solid #EEF9FF;
}}
QLineEdit[invalid="true"], QPlainTextEdit[invalid="true"] {{ border: 1px solid {RED}; }}
QLineEdit[invalid="true"]:focus, QPlainTextEdit[invalid="true"]:focus {{ border: 1px solid #FFF0EB; }}
QComboBox QAbstractItemView {{ background: {INSET}; selection-background-color: #275679; }}
QTableWidget {{
    background: {PANEL}; alternate-background-color: {INSET}; border: 1px solid {BORDER};
    border-radius: 8px; gridline-color: {BORDER}; selection-background-color: #26465B;
    selection-color: {TEXT};
}}
QHeaderView::section {{
    background: #233843; color: #D5E5E8; border: 0; padding: 9px 10px; font-weight: 700;
}}
QHeaderView::section:hover {{ background: #324F5A; }}
QTableWidget::item {{ padding: 4px 10px; }}
QTableWidget::item:selected {{ color: {TEXT}; }}
QTableView#frozenTable {{
    background: {PANEL}; alternate-background-color: {INSET}; border: 0;
    selection-background-color: #26465B; selection-color: {TEXT};
}}
QTableView#frozenTable::item {{ padding: 4px 10px; }}
QListWidget {{ background: {INSET}; border: 1px solid {BORDER}; border-radius: 7px; }}
QListWidget::item {{ padding: 5px 9px; }}
QListWidget::item:selected {{ color: {TEXT}; background: #26465B; }}
QScrollArea {{ border: 0; background: {BG}; }}
QScrollArea#sideScroll, QScrollArea#sideScroll QWidget {{ background-color: #12202A; }}
QScrollBar:vertical {{ border: none; background: {INSET}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #41536A; min-height: 28px; border-radius: 4px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QProgressBar {{ border: none; border-radius: 2px; background: #2C3A4B; max-height: 5px; text-align: center; }}
QProgressBar::chunk {{ border-radius: 2px; background: {ACCENT}; }}
QToolTip {{ color: {TEXT}; background: {INSET}; border: 1px solid {BORDER}; }}
"""


PALETTES = {
    "light": {
        "BG": "#F3F6F9", "SIDEBAR": "#FBFCFE", "PANEL": "#FFFFFF",
        "INSET": "#F3F6F9", "HOVER": "#F5FAF9", "BORDER": "#DCE4EC",
        "FAINT": "#E8EEF3", "TEXT": "#243242", "MUTED": "#5F7183", "QUIET": "#687C8F",
        "ACCENT": "#147F70", "ACCENT_BG": "#E5F3EE", "GREEN": "#147F70",
        "AMBER": "#94630E", "RED": "#B74759", "BLUE": "#3F7198",
        "SELECTED": "#E5F3EE", "DISABLED": "#A0ADB9", "ON_ACCENT": "#FFFFFF",
    },
    "dark": {
        "BG": "#101720", "SIDEBAR": "#0C121A", "PANEL": "#17212D",
        "INSET": "#111B26", "HOVER": "#1D2A38", "BORDER": "#2B3948",
        "FAINT": "#23303E", "TEXT": "#EDF3F8", "MUTED": "#A9BACB", "QUIET": "#8DA1B5",
        "ACCENT": "#8BDBC3", "ACCENT_BG": "#193A35", "GREEN": "#8BDBC3",
        "AMBER": "#E4C084", "RED": "#EDA0AA", "BLUE": "#8AB9DC",
        "SELECTED": "#193A35", "DISABLED": "#607487", "ON_ACCENT": "#10241D",
    },
}
_BASE_STYLE = STYLE
_BASE_TOKENS = {
    key: globals()[key]
    for key in ("BG", "PANEL", "INSET", "BORDER", "TEXT", "MUTED", "ACCENT", "GREEN", "AMBER", "RED")
}
_CURRENT = "light"


class _ThemeState(QObject):
    changed = Signal(str)


theme_state = _ThemeState()


def current_theme():
    return _CURRENT


def style_sheet(mode="light"):
    """Recolor the existing desktop widgets with the reference semantic tokens."""
    colors = PALETTES[mode]
    mapping = {_BASE_TOKENS[key].upper(): colors[key] for key in _BASE_TOKENS}
    mapping.update({
        "#12202A": colors["SIDEBAR"], "#253944": colors["PANEL"],
        "#304955": colors["HOVER"], "#395762": colors["SELECTED"],
        "#38525E": colors["BORDER"], "#202B38": colors["INSET"],
        "#2B3949": colors["BORDER"], "#8190A3": colors["DISABLED"],
        "#493B28": colors["ACCENT_BG"], "#937543": colors["AMBER"],
        "#102231": colors["ON_ACCENT"], "#ACEEE6": colors["ACCENT"],
        "#67C9BD": colors["GREEN"], "#264653": colors["BORDER"],
        "#A1B4BB": colors["MUTED"], "#375867": colors["BORDER"],
        "#253943": colors["HOVER"], "#203D43": colors["ACCENT_BG"],
        "#3C676D": colors["ACCENT_BG"], "#EEF9FF": colors["ACCENT"],
        "#4A606D": colors["BORDER"], "#2B5661": colors["SELECTED"],
        "#FFF0EB": colors["RED"], "#275679": colors["SELECTED"],
        "#26465B": colors["SELECTED"], "#233843": colors["INSET"],
        "#D5E5E8": colors["MUTED"], "#324F5A": colors["HOVER"],
        "#41536A": colors["BORDER"], "#2C3A4B": colors["BORDER"],
    })
    result = re.sub(r"#[a-fA-F0-9]{6}", lambda match: mapping.get(match[0].upper(), match[0]), _BASE_STYLE)
    result = result.replace("font-family: 'Microsoft YaHei UI'", "font-family: 'Segoe UI', 'Microsoft YaHei UI'")
    result += """
QLineEdit, QComboBox, QPlainTextEdit, QDateEdit { selection-color: %(TEXT)s; }
QLabel[riskLevel="SAFE"] { color: %(GREEN)s; }
QLabel[riskLevel="WARNING"] { color: %(AMBER)s; }
QLabel[riskLevel="CRITICAL"] { color: %(RED)s; }
QLabel[riskLevel="OFFLINE"], QLabel[riskLevel="UNKNOWN"] { color: %(MUTED)s; }
QLineEdit:disabled, QComboBox:disabled, QPlainTextEdit:disabled { color: %(DISABLED)s; background: %(INSET)s; }
QComboBox[invalid="true"] { border-color: %(RED)s; }
QComboBox QAbstractItemView { background: %(PANEL)s; color: %(TEXT)s; border: 1px solid %(BORDER)s; selection-color: %(TEXT)s; }
QComboBox QAbstractItemView::item { min-height: 26px; padding: 5px 8px; }
QMenu { color: %(TEXT)s; background: %(PANEL)s; border: 1px solid %(BORDER)s; padding: 5px; }
QMenu::item { padding: 7px 16px; border-radius: 4px; }
QMenu::item:selected { background: %(SELECTED)s; }
QCheckBox, QRadioButton { color: %(TEXT)s; spacing: 7px; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid %(MUTED)s; border-radius: 3px; background: %(PANEL)s; }
QCheckBox::indicator:checked { background: %(ACCENT)s; border-color: %(ACCENT)s; }
QMessageBox { background: %(BG)s; }
""" % colors
    return result


def apply_theme(target, mode):
    """Apply the reference appearance to an app or native top-level widget."""
    global _CURRENT
    if mode not in PALETTES:
        raise ValueError("Unknown appearance")
    previous = _CURRENT
    _CURRENT = mode
    colors = PALETTES[mode]
    globals().update(colors)
    palette = target.palette()
    for role, key in (
        (QPalette.ColorRole.Window, "BG"), (QPalette.ColorRole.WindowText, "TEXT"),
        (QPalette.ColorRole.Base, "PANEL"), (QPalette.ColorRole.AlternateBase, "INSET"),
        (QPalette.ColorRole.Text, "TEXT"), (QPalette.ColorRole.Button, "PANEL"),
        (QPalette.ColorRole.ButtonText, "TEXT"), (QPalette.ColorRole.Highlight, "SELECTED"),
        (QPalette.ColorRole.HighlightedText, "TEXT"), (QPalette.ColorRole.PlaceholderText, "QUIET"),
        (QPalette.ColorRole.ToolTipBase, "PANEL"), (QPalette.ColorRole.ToolTipText, "TEXT"),
    ):
        palette.setColor(role, QColor(colors[key]))
    target.setPalette(palette)
    target.setStyleSheet(style_sheet(mode))
    if previous != mode:
        theme_state.changed.emit(mode)


globals().update(PALETTES[_CURRENT])
STYLE = style_sheet("light")
