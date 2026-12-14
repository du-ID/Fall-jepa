"""EquiGuard Edge sign-in, navigation, account and service lifecycle."""

from datetime import datetime
from hmac import compare_digest
import sqlite3

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget, QWizard, QWizardPage,
)

from . import VERSION
from .ui_monitor import MonitorPage
from .ui_overview import ModelPage, OverviewPage
from .ui_records import EventPage, ReportPage
from .ui_theme import DARK, LIGHT, icon, keep_short, label, panel, primary, set_tone, stylesheet
from .ui_tools import ActivityPage, CLOUD_STATE, HELP, HelpPage, NodePage, RELAY_STATE, RoomEditor, SettingsPage


BRAND = "守衡 · EquiGuard"
PAGES = (
    ("overview", "监测总览", "LayoutDashboard"),
    ("monitor", "实时监控", "ScanLine"),
    ("events", "事件记录", "History"),
    ("notifications", "风险通知", "BellRing"),
    ("reports", "事件统计", "ChartNoAxesColumn"),
    ("node", "节点接入", "Webcam"),
    ("models", "模型信息", "Cpu"),
    ("settings", "监测设置", "SlidersHorizontal"),
    ("activity", "操作记录", "ScrollText"),
    ("help", "帮助与诊断", "CircleQuestionMark"),
)


class ConsoleCanvas(QWidget):
    """Center the native 16:9 workspace inside resizable Windows client areas."""

    def __init__(self, pages):
        super().__init__(objectName="canvas")
        self.pages = pages
        self.pages.setParent(self)

    def resizeEvent(self, event):
        width = min(self.width(), round(self.height() * 16 / 9))
        height = round(width * 9 / 16)
        self.pages.setGeometry((self.width() - width) // 2, (self.height() - height) // 2, width, height)
        super().resizeEvent(event)


class LoginPage(QWidget):
    def __init__(self, sign_in, guide):
        super().__init__()
        self.sign_in = sign_in
        base = QVBoxLayout(self)
        base.setContentsMargins(32, 18, 32, 14)
        header = QHBoxLayout()
        self.logo = label()
        self.logo.setFixedSize(36, 38)
        header.addWidget(self.logo)
        branding = QVBoxLayout()
        branding.setSpacing(2)
        branding.addWidget(label(BRAND, "brand"))
        branding.addWidget(label("边缘监测工作台", "caption"))
        header.addLayout(branding)
        header.addStretch()
        self.identity = label("", "muted")
        header.addWidget(self.identity)
        base.addLayout(header)
        base.addStretch()
        login, items = panel()
        login.setFixedWidth(364)
        items.setContentsMargins(26, 21, 26, 21)
        items.setSpacing(10)
        self.login_mark = label()
        self.login_mark.setFixedSize(34, 34)
        items.addWidget(self.login_mark)
        self.heading = label("登录工作台", "title")
        items.addWidget(self.heading)
        self.explanation = label("使用本机测试账户登录当前节点", "muted", True)
        items.addWidget(self.explanation)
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
        help_button.setObjectName("flat")
        base.addWidget(login, 0, Qt.AlignmentFlag.AlignHCenter)
        base.addStretch()
        footer = QHBoxLayout()
        self.theme_switch = QPushButton(objectName="flat")
        footer.addWidget(self.theme_switch)
        footer.addStretch()
        footer.addWidget(label(f"{BRAND}  ·  Edge {VERSION}", "caption"))
        base.addLayout(footer)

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


class EdgeWindow(QMainWindow):
    def __init__(self, service, *, open_instance=None, autostart=False):
        super().__init__()
        self.service = service
        self.operator = None
        self.autostart = autostart
        self.open_instance_callback = open_instance
        appearance = service.settings.values.get("appearance", {})
        self.dark = bool(appearance.get("dark"))
        self.expanded = bool(appearance.get("expanded"))
        self.active_page = None
        self.setMinimumSize(960, 540)
        self.resize(1280, 720)
        instance = service.settings.instance_name or "默认节点"
        self.setWindowTitle(f"{BRAND} · Edge · {instance}")
        self.root_pages = QStackedWidget()
        self.setCentralWidget(ConsoleCanvas(self.root_pages))
        self.login = LoginPage(self.sign_in, self.login_help)
        self.login.theme_switch.clicked.connect(self.change_theme)
        keep_short(self.login.identity, instance, 250)
        self.root_pages.addWidget(self.login)
        self.shell = self.make_workspace(instance)
        self.root_pages.addWidget(self.shell)
        self.root_pages.setCurrentWidget(self.login)
        self.live_timer = QTimer(self, interval=1000)
        self.live_timer.timeout.connect(self.refresh_shell)
        self.content_timer = QTimer(self, interval=3000)
        self.content_timer.timeout.connect(self.refresh_page)
        self.overview_timer = QTimer(self, interval=125)
        self.overview_timer.timeout.connect(self.refresh_preview)
        self.apply_theme()
        self.login.username.setFocus()

    def make_workspace(self, instance):
        workspace = QWidget(objectName="workspace")
        layout = QHBoxLayout(workspace)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.rail = QFrame(objectName="navigation")
        nav = QVBoxLayout(self.rail)
        nav.setContentsMargins(11, 10, 11, 9)
        nav.setSpacing(3)
        brand = QHBoxLayout()
        brand.setContentsMargins(5, 0, 0, 5)
        brand.setSpacing(8)
        self.logo = label()
        self.logo.setFixedSize(34, 36)
        self.logo.setToolTip(BRAND)
        brand.addWidget(self.logo)
        self.brand_text = label(BRAND, "brand")
        brand.addWidget(self.brand_text, 1)
        nav.addLayout(brand)
        self.navigation = {}
        self.nav_group = QButtonGroup(self)
        self.group_names = []
        for index, (key, title, glyph) in enumerate(PAGES):
            if index in (0, 5):
                group_name = label("  工作台" if index == 0 else "  系统管理", "caption")
                self.group_names.append(group_name)
                nav.addWidget(group_name)
            button = QPushButton(objectName="nav")
            button.setCheckable(True)
            button.setAccessibleName(title)
            button.setToolTip(title)
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _checked=False, page=key: self.navigate(page))
            self.nav_group.addButton(button)
            self.navigation[key] = button
            nav.addWidget(button)
        nav.addStretch()
        self.theme_switch = QPushButton(objectName="nav")
        self.theme_switch.clicked.connect(self.change_theme)
        self.account = QPushButton(objectName="nav")
        self.account.setAccessibleName("账户菜单")
        self.account.clicked.connect(self.show_account)
        self.account_menu = QMenu(self)
        self.edit_action = self.account_menu.addAction("编辑账户", self.edit_account)
        self.logout_action = self.account_menu.addAction("退出登录", self.sign_out)
        nav.addWidget(self.theme_switch)
        nav.addWidget(self.account)
        layout.addWidget(self.rail)

        right = QVBoxLayout()
        right.setSpacing(0)
        header = QFrame(objectName="topbar")
        header.setFixedHeight(56)
        head = QHBoxLayout(header)
        head.setContentsMargins(16, 6, 16, 6)
        head.setSpacing(10)
        self.rail_toggle = QPushButton()
        self.rail_toggle.setFixedSize(34, 32)
        self.rail_toggle.clicked.connect(self.change_rail)
        head.addWidget(self.rail_toggle)
        self.title = label("", "title")
        head.addWidget(self.title)
        self.instance_text = label("", "muted")
        self.instance_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        keep_short(self.instance_text, instance, 140)
        head.addWidget(self.instance_text, 1)
        self.cloud_status = QPushButton(objectName="flat")
        self.cloud_status.setToolTip("查看节点接入与连接状态")
        self.cloud_status.clicked.connect(lambda: self.navigate("node"))
        self.notifications = QPushButton(objectName="flat")
        self.notifications.setAccessibleName("风险通知")
        self.notifications.clicked.connect(lambda: self.navigate("notifications"))
        new = QPushButton("新开实例")
        self.instance_button = new
        new.setEnabled(self.open_instance_callback is not None)
        new.clicked.connect(self.open_instance)
        for button in (self.cloud_status, self.notifications, new):
            head.addWidget(button)
        right.addWidget(header)
        self.contents = QStackedWidget()
        self.contents.setContentsMargins(18, 14, 18, 12)
        right.addWidget(self.contents, 1)
        footer = QFrame(objectName="footer")
        footer.setFixedHeight(27)
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(18, 0, 18, 0)
        self.clock = label("", "caption")
        self.notice = label("", "hint")
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot.addWidget(self.clock)
        foot.addWidget(self.notice, 1)
        foot.addWidget(label(f"{BRAND}  ·  Edge {VERSION}", "caption"))
        right.addWidget(footer)
        layout.addLayout(right, 1)

        self.event_page = EventPage(self.service, "事件记录", label, self.current_operator)
        self.monitor = MonitorPage(self.service, self.event_page.open_event)
        self.pages = {
            "overview": OverviewPage(self.service, self.navigate, self.event_page.open_event,
                                     self.onboarding, self.edit_room),
            "monitor": self.monitor,
            "events": self.event_page,
            "notifications": EventPage(self.service, "风险通知", label, self.current_operator, notifications=True),
            "reports": ReportPage(self.service, label),
            "node": NodePage(self.service, self.audit, lambda: self.navigate("models")),
            "models": ModelPage(self.service),
            "settings": SettingsPage(self.service.settings, self.audit),
            "activity": ActivityPage(self.service.store),
            "help": HelpPage(self.onboarding, lambda: self.navigate("node")),
        }
        for page in self.pages.values():
            self.contents.addWidget(page)
        self.editor = self.make_account_editor()
        self.contents.addWidget(self.editor)
        self.room_editor = RoomEditor(self.service.settings, self.room_saved, self.return_to_page)
        self.contents.addWidget(self.room_editor)
        return workspace

    def current_operator(self):
        return self.operator

    def apply_theme(self):
        self.setStyleSheet(stylesheet(self.dark))
        colors = DARK if self.dark else LIGHT
        logo = icon("ShieldCheck", colors["green"], 26)
        self.setWindowIcon(logo)
        for mark in (self.logo, self.login.logo):
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mark.setPixmap(logo.pixmap(23, 23))
            mark.setStyleSheet(f"background:{colors['tint']};border:1px solid {colors['border']};border-radius:8px;")
        self.login.login_mark.setPixmap(icon("LogIn", colors["green"], 26).pixmap(26, 26))
        self.cloud_status.setIcon(icon("Plug", colors["green"]))
        self.notifications.setIcon(icon("Bell", colors["muted"]))
        self.instance_button.setIcon(icon("SquarePlus", colors["green"]))
        self.account.setIcon(icon("CircleUserRound", colors["muted"]))
        self.edit_action.setIcon(icon("Pencil", colors["muted"]))
        self.logout_action.setIcon(icon("LogOut", colors["muted"]))
        self.render_navigation()

    def render_navigation(self):
        colors = DARK if self.dark else LIGHT
        self.rail.setFixedWidth(208 if self.expanded else 68)
        self.brand_text.setVisible(self.expanded)
        for group in self.group_names:
            group.setVisible(self.expanded)
        title = "收起侧边栏" if self.expanded else "展开侧边栏"
        self.rail_toggle.setAccessibleName(title)
        self.rail_toggle.setToolTip(title)
        self.rail_toggle.setIcon(icon("PanelLeftClose" if self.expanded else "PanelLeftOpen", colors["muted"]))
        for key, title, glyph in PAGES:
            button = self.navigation[key]
            button.setText("  " + title if self.expanded else "")
            color = colors["green" if key == self.active_page else "muted"]
            button.setIcon(icon(glyph, color))
        for button in (*self.navigation.values(), self.theme_switch, self.account):
            button.setProperty("compact", not self.expanded)
            button.style().polish(button)
        toggle_name = "浅色模式" if self.dark else "深色模式"
        glyph = icon("Sun" if self.dark else "Moon", colors["muted"])
        for button in (self.theme_switch, self.login.theme_switch):
            button.setIcon(glyph)
            button.setToolTip("切换到" + toggle_name)
            button.setAccessibleName("切换到" + toggle_name)
        self.login.theme_switch.setText("切换到" + toggle_name)
        self.theme_switch.setText("  " + toggle_name if self.expanded else "")
        self.update_account()

    def change_theme(self):
        self.dark = not self.dark
        self.apply_theme()
        self.save_appearance()

    def change_rail(self):
        self.expanded = not self.expanded
        self.render_navigation()
        self.save_appearance()

    def save_appearance(self):
        try:
            self.service.settings.set_appearance(dark=self.dark, expanded=self.expanded)
        except OSError:
            QMessageBox.warning(self, "保存外观失败", "当前外观已应用，重启后将恢复先前设置。")

    def update_account(self):
        self.display_name = self.service.settings.display_name(self.operator) if self.operator else ""
        self.account.setToolTip(f"{self.display_name} · {self.operator}" if self.operator else "账户")
        self.account.setAccessibleName("账户菜单 " + self.display_name)
        escaped = self.account.fontMetrics().elidedText(self.display_name, Qt.TextElideMode.ElideRight, 128)
        self.account.setText("  " + escaped.replace("&", "&&") if self.expanded else "")

    def show_account(self):
        if self.operator:
            self.account_menu.popup(self.account.mapToGlobal(QPoint(0, -self.account_menu.sizeHint().height() - 4)))

    def edit_room(self):
        if not self.operator:
            return
        self.overview_timer.stop()
        self.room_editor.begin()
        self.contents.setCurrentWidget(self.room_editor)
        self.title.setText("编辑监护资料")
        self.room_editor.fields["name"].setFocus()

    def room_saved(self):
        self.audit("编辑监护资料", "更新当前摄像头关联的房间与住户显示资料")
        self.return_to_page()
        self.notice.setText("已保存监护资料。")

    def make_account_editor(self):
        editor = QWidget()
        layout = QVBoxLayout(editor)
        layout.setContentsMargins(0, 0, 0, 0)
        card, form = panel()
        form.addWidget(label("账户信息", "section"))
        self.account_id = label("", "muted")
        form.addWidget(self.account_id)
        self.name_field = QLineEdit()
        self.name_field.setClearButtonEnabled(True)
        self.name_field.setAccessibleName("显示名称")
        self.name_field.returnPressed.connect(self.save_account)
        caption = label("显示名称")
        caption.setBuddy(self.name_field)
        form.addWidget(caption)
        form.addWidget(self.name_field)
        self.name_error = label("", "error", True)
        form.addWidget(self.name_error)
        actions = QHBoxLayout()
        save = primary("保存修改")
        save.clicked.connect(self.save_account)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.return_to_page)
        actions.addStretch()
        actions.addWidget(cancel)
        actions.addWidget(save)
        form.addLayout(actions)
        layout.addWidget(card)
        layout.addStretch()
        return editor

    def edit_account(self):
        if not self.operator:
            return
        self.monitor.set_active(False)
        self.overview_timer.stop()
        self.contents.setCurrentWidget(self.editor)
        self.title.setText("编辑账户")
        self.account_id.setText(f"登录用户名  {self.operator}    ·    本机测试账户")
        self.name_field.setText(self.display_name)
        self.name_error.clear()
        self.name_field.setFocus()
        self.name_field.selectAll()

    def save_account(self):
        if not self.operator:
            return
        try:
            self.service.settings.rename_operator(self.operator, self.name_field.text())
        except (ValueError, OSError) as error:
            self.name_error.setText(str(error))
            self.name_field.setFocus()
            return
        self.audit("编辑账户", "更新本机显示名称")
        self.update_account()
        self.return_to_page()
        self.notice.setText("已保存账户显示名称。")

    def return_to_page(self):
        self.navigate(self.active_page or "overview")

    def discard_edits(self):
        self.name_field.clear()
        self.name_error.clear()
        self.room_editor.clear()

    def navigate(self, page):
        if not self.operator:
            return
        self.account_menu.close()
        self.discard_edits()
        self.notice.clear()
        self.active_page = page
        self.contents.setCurrentWidget(self.pages[page])
        button = self.navigation[page]
        button.setChecked(True)
        self.title.setText(button.accessibleName())
        room = self.service.settings.room
        local_name = self.service.settings.instance_name or "默认节点"
        keep_short(self.instance_text, room.get("name") or local_name, 150)
        self.render_navigation()
        self.monitor.set_active(page == "monitor")
        if page == "overview":
            self.overview_timer.start()
            self.refresh_preview()
        else:
            self.overview_timer.stop()
        if page == "settings":
            self.pages[page].reset()
        self.refresh_page()

    def refresh_preview(self):
        if self.operator and self.contents.currentWidget() is self.pages["overview"]:
            self.pages["overview"].display(self.service.get_state())

    def refresh_page(self):
        page = self.contents.currentWidget()
        if self.operator and hasattr(page, "refresh"):
            page.refresh()

    def refresh_shell(self):
        state = self.service.get_state()
        self.clock.setText(datetime.now().strftime("本机时间  %m-%d %H:%M:%S"))
        if self.service.settings.relay.url:
            link = state["relay"]
            self.cloud_status.setText("PC 中继 · " + RELAY_STATE.get(link, link))
        else:
            link = state["cloud"]
            self.cloud_status.setText("MQTT · " + CLOUD_STATE.get(link, link))
        try:
            unread = self.service.store.unread(self.operator)
            self.notifications.setText(f"通知  {unread}" if unread else "通知")
        except sqlite3.Error:
            self.notifications.setText("通知 · 读取失败")
        if self.active_page not in {"overview", "monitor"}:
            if state["error"]:
                self.notice.setText(state["error"])
                set_tone(self.notice, "CRITICAL")
            elif state.get("warning") and state["warning"].level:
                self.notice.setText(state["warning"].level + "  " + state.get("reason_zh", ""))
                set_tone(self.notice, state["business_level"])
            elif self.notice.property("tone"):
                self.notice.clear()
                set_tone(self.notice, "")

    def autostart_source(self):
        if self.operator:
            self.monitor.start_source()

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
        self.update_account()
        self.audit("登录", "进入本机工作台")
        self.root_pages.setCurrentWidget(self.shell)
        self.navigate("monitor" if self.autostart else "overview")
        self.live_timer.start()
        self.content_timer.start()
        self.refresh_shell()
        if self.autostart:
            self.autostart = False
            QTimer.singleShot(0, self.autostart_source)
        elif not (self.service.root / ".guide-seen").exists():
            self.pages["overview"].show_guide()

    def sign_out(self):
        self.audit("退出", "锁定本机工作台")
        self.login.heading.setText("已退出登录")
        keep_short(self.login.explanation, f"{self.display_name} · 登录后继续查看监测与通知", 304)
        self.discard_edits()
        self.operator = None
        self.live_timer.stop()
        self.content_timer.stop()
        self.overview_timer.stop()
        self.monitor.set_active(False)
        self.account_menu.close()
        self.pages["node"].enrollment_code.clear()
        self.login.password.clear()
        self.root_pages.setCurrentWidget(self.login)
        self.login.password.setFocus()

    def audit(self, operation, message):
        try:
            self.service.store.record_activity(self.operator or "system", operation, message)
        except (OSError, sqlite3.Error):
            pass

    def open_instance(self):
        name, accepted = QInputDialog.getText(self, "打开独立实例", "实例名称（1–40 个字母、数字、汉字、连字符或下划线）")
        if not accepted:
            return
        try:
            self.open_instance_callback(name.strip())
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "无法打开实例", str(error))
            return
        self.audit("打开实例", name.strip())

    def onboarding(self):
        if not self.operator:
            return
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
        self.pages["overview"].guide.hide()
        try:
            (self.service.root / ".guide-seen").touch()
        except OSError:
            pass

