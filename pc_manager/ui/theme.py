"""Visual tokens and Qt stylesheet for the operator console."""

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
