"""Desktop application shell and orchestration."""

import json

from contextlib import suppress
from pathlib import Path
from threading import Event, Lock
from urllib.request import Request, urlopen

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtNetwork import QNetworkAccessManager
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QProgressBar, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from pc_manager import __version__
from pc_manager.client import ApiError, CloudClient, ConnectionConfig, PcController, load_config, save_config
from pc_manager.mock_cloud import start_mock
from pc_manager.mock_data import TEMPORARY_PASSWORD, TEMPORARY_USERNAME

from .dialogs import ConnectionDialog, EventDialog, alarm_rule_dialog, app_release_dialog, family_account_dialog, form_dialog, resolution
from .notifications import AlarmNotifications, NotificationsDialog
from .pages import Pages
from .widgets import ADMINS, DEVICE, OPERATORS, ROLE, button, combo, label, local_time, panel, pct
from .workspace import SearchDialog


class JobSignals(QObject):
    finished = Signal(object, object)


class Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.signals = JobSignals()

    def run(self):
        try:
            self.signals.finished.emit(self.work(), None)
        except Exception as exc:
            self.signals.finished.emit(None, exc)


class Window(QFrame):
    changed = Signal()
    session_rendered = Signal()
    shutdown_finished = Signal()

    def __init__(self, *, initial_config=None, live_receiver=None, relay=None, relay_error=None):
        super().__init__(objectName="workspace")
        self.setWindowTitle("Fall-JEPA Manager · 跌倒预警值班台")
        self.resize(1320, 790)
        self.setMinimumSize(1050, 660)
        self.resources = Path(__file__).resolve().parents[1] / "resources"
        self.relay = relay
        self.relay_error = relay_error
        self.mode = None
        self.mock = None
        self.controller = None
        self.live_receiver = live_receiver
        self.live_cleanup = None
        self.live_cancel = None
        self.live_request = 0
        self.network = QNetworkAccessManager(self)
        self.mode_name = ""
        self.state = {}
        self.notifications = AlarmNotifications()
        self.page = "dashboard"
        self.pool = QThreadPool(self)
        self.jobs = {}
        self.busy = False
        self.closing = False
        self.login_dialog = None
        self.boot_config = initial_config
        self.load_error = None
        if initial_config is None:
            try:
                self.boot_config = load_config()
            except ValueError as exc:
                self.load_error = str(exc)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self.render)
        self.changed.connect(self.schedule_render, Qt.ConnectionType.QueuedConnection)
        self.make_shell()

    def start(self, *, prefer_cloud=False, prefer_demo=False):
        if prefer_cloud:
            self.show_login(prefer_cloud=True)
        elif prefer_demo:
            self.show()
            self.open_connection(None, TEMPORARY_USERNAME, TEMPORARY_PASSWORD, demo=True)
        elif self.relay:
            self.show()
            self.open_relay(on_error=lambda message: self.show_login(notice=message))
        else:
            self.show_login()

    @property
    def role(self):
        return (self.state.get("user") or {}).get("role")

    @property
    def relay_mode(self):
        return self.mode == "edge"

    @property
    def service_name(self):
        return "Edge 中继" if self.relay_mode else "Cloud"

    def make_shell(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        rail = QFrame(objectName="sidebar")
        rail.setFixedWidth(202)
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(14, 22, 14, 16)
        nav.setSpacing(5)
        section = label("Fall-JEPA", "brand")
        section.setContentsMargins(9, 0, 0, 0)
        nav.addWidget(section)
        subhead = label("跌倒预警值班台", "muted")
        subhead.setContentsMargins(10, 0, 0, 0)
        nav.addWidget(subhead)
        nav.addSpacing(16)
        sidebar_scroll = QScrollArea()
        sidebar_scroll.setObjectName("sideScroll")
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        list_container = QWidget()
        list_layout = QVBoxLayout(list_container)
        list_layout.setContentsMargins(0, 0, 4, 0)
        list_layout.setSpacing(3)
        sidebar_scroll.setWidget(list_container)
        nav.addWidget(sidebar_scroll, 1)
        self.navigation = {}
        for group, items in (
            ("值班", (("dashboard", "值班总览"), ("live", "实时监控"), ("rooms", "多画面"), ("alarms", "告警中心"), ("board", "处置看板"), ("history", "事件历史"))),
            ("复盘", (("activity", "交接记录"), ("analytics", "处置统计"), ("device_trends", "设备趋势"), ("reports", "报告中心"))),
            ("管理", (("devices", "设备管理"), ("device_commands", "设备命令"), ("enrollment", "跨端接入"), ("people", "人员与住户"), ("models", "AI 模型管理"), ("alarm_rules", "告警规则"), ("app_releases", "App 版本"), ("install_coverage", "安装覆盖率"), ("push_center", "推送与通知"), ("audit", "审计日志"), ("diagnostics", "设置与诊断"), ("help", "帮助中心"))),
        ):
            caption = label(group, "eyebrow")
            caption.setContentsMargins(10, 6, 0, 2)
            list_layout.addWidget(caption)
            for key, title in items:
                item = button(title, lambda _, page=key: self.navigate(page))
                item.setObjectName("nav")
                item.setCheckable(True)
                item.setAutoExclusive(True)
                self.navigation[key] = item
                list_layout.addWidget(item)
            list_layout.addSpacing(7)
        list_layout.addStretch()
        nav.addWidget(label(f"Manager {__version__}", "muted"))
        root.addWidget(rail)
        center = QWidget()
        content = QVBoxLayout(center)
        content.setSpacing(0)
        content.setContentsMargins(0, 0, 0, 0)
        top = QFrame(objectName="topbar")
        header = QHBoxLayout(top)
        header.setContentsMargins(28, 9, 22, 9)
        connection_group = QVBoxLayout()
        connection_group.setSpacing(2)
        self.connection = label("正在启动…", "connection")
        connection_group.addWidget(self.connection)
        self.freshness = label("", "muted")
        connection_group.addWidget(self.freshness)
        header.addLayout(connection_group)
        header.addStretch()
        self.actor = label("", "muted")
        header.addWidget(self.actor)
        search = button("搜索工作台", self.show_search)
        search.setToolTip("Ctrl+K")
        header.addWidget(search)
        self.notification_button = button("值班通知", self.show_notifications)
        self.notification_button.setEnabled(False)
        header.addWidget(self.notification_button)
        self.demo_toggle = button("演示模式", self.switch_demo)
        self.demo_toggle.setObjectName("demoToggle")
        self.demo_toggle.setCheckable(True)
        self.demo_toggle.setToolTip("开启时使用本地演示数据，关闭时连接真实 Edge。")
        header.addWidget(self.demo_toggle)
        header.addWidget(button("切换连接", self.show_login))
        content.addWidget(top)
        self.connection_bar = QFrame(objectName="connectionBar")
        connection_layout = QHBoxLayout(self.connection_bar)
        connection_layout.setContentsMargins(25, 5, 22, 5)
        self.connection_issue = label("", "warning")
        self.connection_issue.setWordWrap(True)
        connection_layout.addWidget(self.connection_issue, 1)
        self.recover_connection = button("重新同步", self.recover)
        connection_layout.addWidget(self.recover_connection)
        self.connection_bar.hide()
        content.addWidget(self.connection_bar)
        self.stack = QStackedWidget()
        self.pages = Pages(self)
        for widget in self.pages.create().values():
            self.stack.addWidget(widget)
        content.addWidget(self.stack, 1)
        self.notice_row = QFrame(objectName="noticeBar")
        feedback = QHBoxLayout(self.notice_row)
        feedback.setContentsMargins(25, 5, 22, 5)
        self.notice = label("", "muted")
        self.notice.setWordWrap(True)
        feedback.addWidget(self.notice, 1)
        self.activity = QProgressBar()
        self.activity.setAccessibleName("正在处理请求")
        self.activity.setTextVisible(False)
        self.activity.setRange(0, 0)
        self.activity.setFixedWidth(96)
        self.activity.hide()
        feedback.addWidget(self.activity)
        self.dismiss_notice = button("关闭提示", lambda: self.inform(""))
        feedback.addWidget(self.dismiss_notice)
        self.notice_row.hide()
        content.addWidget(self.notice_row)
        root.addWidget(center, 1)
        self.help_key = QShortcut(QKeySequence("F1"), self)
        self.help_key.activated.connect(self.show_help)
        self.search_key = QShortcut(QKeySequence("Ctrl+K"), self)
        self.search_key.activated.connect(self.show_search)
        self.navigate("dashboard")

    def navigate(self, key):
        if self.page == "live" and key != "live":
            self.stop_live_media()
        if self.page == "rooms" and key != "rooms":
            self.pages.stop_room_feeds()
        self.page = key
        self.navigation[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages.views[key])
        self.pages.render()

    def schedule_render(self):
        if not self.closing and not self.timer.isActive():
            self.timer.start()

    def render(self):
        self.state = self.controller.snapshot() if self.controller else {}
        if self.controller and not self.state.get("user"):
            self.end_session("登录会话已失效，请重新登录。")
            return
        diagnostics = self.state.get("diagnostics", {})
        ws, api = diagnostics.get("websocket"), diagnostics.get("api")
        synced = diagnostics.get("last_sync_at")
        self.connection_issue.setText("")
        self.recover_connection.setText("重新同步")
        if self.controller:
            if diagnostics.get("auth") == "UNAUTHORIZED" or ws == "UNAUTHORIZED":
                state, title = "bad", "会话已失效"
                self.connection_issue.setText("登录已过期。重新登录后可继续接收告警及提交处置。")
                self.recover_connection.setText("重新登录")
            elif ws in {"OFFLINE", "ERROR"} or api in {"OFFLINE", "ERROR"}:
                state, title = "bad", "连接异常"
                self.connection_issue.setText(f"当前显示本次会话最后同步的数据。请检查{self.service_name}连接并重新同步。")
            elif ws == "ONLINE" and api == "ONLINE":
                state, title = "good", "实时连接"
                if self.relay_mode:
                    statuses = [device.get("device_status") for device in self.state.get("devices", [])]
                    if "ONLINE" in statuses:
                        title = "Edge 已上线"
                    elif any(status in {"DEGRADED", "ERROR"} for status in statuses):
                        state, title = "waiting", "Edge 已接入 · 运行异常或待启动"
                    elif statuses:
                        state, title = "bad", "Edge 已离线"
                    else:
                        state, title = "waiting", "中继已连接 · 等待 Edge"
            else:
                state, title = "waiting", "等待推送"
            self.connection.setText(f"●  {self.mode_name}  /  {title}")
        else:
            state = "waiting"
            self.connection.setText("●  正在连接" if self.busy else "○  未连接")
        if self.connection.property("state") != state:
            self.connection.setProperty("state", state)
            self.connection.style().unpolish(self.connection)
            self.connection.style().polish(self.connection)
        self.freshness.setText(f"最近同步  {local_time(synced)}" if synced else "等待数据同步")
        self.connection_bar.setVisible(bool(self.connection_issue.text()))
        self.recover_connection.setEnabled(not self.busy)
        self.demo_toggle.setChecked(self.mock is not None)
        self.demo_toggle.setText("演示模式  开" if self.mock else "演示模式  关")
        self.demo_toggle.setEnabled(not self.busy)
        user = self.state.get("user") or {}
        user_name = user.get("display_name") or user.get("username") or "未登录"
        self.actor.setText(f"{user_name}  ·  {ROLE.get(self.role, '—')}" if user else user_name)
        self.notifications.sync(self.controller, self.state.get("alarms", []))
        self.update_notification_badge()
        self.pages.render()
        self.session_rendered.emit()

    def run(self, work, success=None, failed=None, *, locked=True, task=None, quiet=False):
        if self.closing or (locked and self.busy):
            return
        if locked:
            self.busy = True
            self.inform(task or f"正在请求{self.service_name}…", "pending")
            self.render()
        job = Job(work)
        self.jobs[job.signals] = (job, success, failed, locked, quiet, self.controller)
        job.signals.finished.connect(self.on_job_finished, Qt.ConnectionType.QueuedConnection)
        self.pool.start(job)

    @Slot(object, object)
    def on_job_finished(self, value, exc):
        entry = self.jobs.pop(self.sender(), None)
        if not entry or self.closing:
            return
        _, success, failed, locked, quiet, controller = entry
        if locked:
            self.busy = False
        if controller is not self.controller:
            return
        if exc:
            message = str(exc) or type(exc).__name__
            if not quiet:
                self.inform(message, "error")
            if failed:
                failed(message)
        else:
            if locked:
                self.inform("")
            if success:
                success(value)
        if not quiet:
            self.render()

    def inform(self, text, state="info"):
        if self.busy:
            state = "pending"
        self.notice.setText(text)
        self.notice.setProperty("kind", "error" if state == "error" else "muted")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.activity.setVisible(state == "pending")
        self.dismiss_notice.setVisible(state != "pending")
        self.notice_row.setVisible(bool(text))

    def recover(self):
        diagnostic = self.state.get("diagnostics", {})
        if diagnostic.get("auth") == "UNAUTHORIZED" or diagnostic.get("websocket") == "UNAUTHORIZED":
            self.show_login()
        else:
            self.refresh()

    def update_notification_badge(self):
        workspace = self.pages.workspaces
        workspace.sync()
        unread = sum(alarm["alarm_id"] not in self.notifications.read and workspace.notification_allowed(alarm)
                     for alarm in self.notifications.items.values())
        self.notification_button.setText(f"值班通知  {unread} 未读" if unread else "值班通知")
        self.notification_button.setEnabled(bool(self.state.get("user")))

    def show_notifications(self):
        if self.state.get("user"):
            dialog = NotificationsDialog(self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.open()

    def sign_out(self):
        if self.busy or not self.controller:
            return
        self.end_session("已退出当前会话。", revoke=True)

    def end_session(self, notice, *, revoke=False):
        prefer_mode = self.mode
        controller, mock = self.controller, self.mock
        leave = self.stop_live_media(defer=True)
        self.controller = self.mock = None
        self.state = {}
        self.notifications.reset(None)
        self.mode = None
        self.mode_name = ""
        self.hide()
        for dialog in self.findChildren(QDialog, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if dialog is not self.login_dialog:
                dialog.reject()
        self.navigate("dashboard")
        self.render()
        def close():
            if leave:
                leave()
            self.close_session(controller, mock, revoke=revoke)

        self.inform("")
        if revoke and controller and controller.cloud.config.cloud_stream:
            self.run(close, lambda _: self.return_to_login(prefer_mode, notice), task="正在结束会话…")
        else:
            self.run(close, locked=False)
            self.return_to_login(prefer_mode, notice)

    def return_to_login(self, prefer_mode, notice):
        if self.closing or self.controller is not None or self.login_dialog is not None:
            return
        if self.busy:
            QTimer.singleShot(100, lambda: self.return_to_login(prefer_mode, notice))
            return
        self.show_login(prefer_mode=prefer_mode, notice=notice)

    def show_help(self):
        self.navigate("help")

    def show_search(self):
        if self.controller and self.state.get("user"):
            dialog = SearchDialog(self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.open()

    def copy_diagnostics(self):
        state = self.state.get("diagnostics", {})
        lines = [
            f"Fall-JEPA Manager {__version__}",
            f"环境：{self.mode_name or '未连接'}",
            f"REST {state.get('api', '—')} · WebSocket {state.get('websocket', '—')} · JWT {state.get('auth', '—')}",
            f"最近同步：{local_time(state.get('last_sync_at'), '%Y-%m-%d %H:%M:%S')}",
            f"最近推送：{local_time(state.get('last_message_at'), '%Y-%m-%d %H:%M:%S')}",
        ]
        QApplication.clipboard().setText("\n".join(lines))
        self.inform("已复制连接状态与时间，可供机构管理员排查。")

    def require_cloud(self):
        if not self.controller:
            self.inform("请先登录机构工作台。")
        return self.controller

    def switch_demo(self, enabled):
        if self.busy or enabled == (self.mock is not None):
            return
        self.demo_toggle.setChecked(self.mock is not None)
        if enabled:
            self.open_connection(None, TEMPORARY_USERNAME, TEMPORARY_PASSWORD, demo=True)
        elif self.relay:
            self.open_relay()
        else:
            self.show_login(prefer_mode="edge")

    def open_relay(self, *, on_error=None, on_success=None, canceled=None):
        if self.relay is None:
            message = self.relay_error or "本机 Edge 中继尚未启动。"
            (on_error or self.inform)(message)
            return
        config = ConnectionConfig(self.relay.base_url, self.relay.ws_url, timeout=3)
        self.open_connection(
            config, "operator", self.relay.operator_password, relay=True, canceled=canceled,
            on_error=on_error, on_success=on_success,
        )

    def open_connection(self, config, username, password, *, demo=False, relay=False,
                        on_error=None, on_success=None, canceled=None):
        def work():
            if canceled and canceled.is_set():
                return None
            controller, mock = None, None
            try:
                mock = start_mock() if demo else None
                selected = ConnectionConfig(mock.base_url, mock.ws_url, timeout=3) if mock else config
                controller = PcController(CloudClient(selected), on_change=self.changed.emit)
                controller.login(username, password)
                if not (canceled and canceled.is_set()):
                    controller.refresh()
                return controller, mock
            except Exception:
                self.close_session(controller, mock)
                if canceled and canceled.is_set():
                    return None
                raise

        def opened(pair):
            if pair is None:
                return
            if canceled and canceled.is_set():
                self.run(lambda: self.close_session(*pair), locked=False)
                return
            if not demo and not relay:
                try:
                    save_config(config)
                except OSError:
                    self.run(lambda: self.close_session(*pair), locked=False)
                    message = "无法保存连接地址。请检查本机用户配置目录的写入权限。"
                    if on_error:
                        on_error(message)
                    else:
                        self.inform(message)
                    return
            old_controller, old_mock = self.controller, self.mock
            self.stop_live_media()
            self.pages.stop_room_feeds()
            for dialog in self.findChildren(QDialog, options=Qt.FindChildOption.FindDirectChildrenOnly):
                if dialog is not self.login_dialog:
                    dialog.reject()
            self.controller, self.mock = pair
            self.mode = "local" if demo else "edge" if relay else "cloud"
            self.mode_name = {"local": "演示模式", "edge": "真实联通", "cloud": "真实联通 · Cloud"}[self.mode]
            self.notifications.reset(None)
            self.state = self.controller.snapshot()
            if not demo and not relay:
                self.boot_config = config
                self.load_error = None
            self.inform("")
            if old_controller or old_mock:
                self.run(lambda: self.close_session(old_controller, old_mock), locked=False)
            self.navigate("dashboard")
            self.render()
            self.controller.start_live()
            if on_success:
                on_success()

        task = "正在连接 Edge 中继…" if relay else "正在加载演示数据…" if demo else "正在登录并同步机构数据…"
        self.run(work, opened, on_error, task=task)

    @staticmethod
    def close_session(controller, mock, *, revoke=False):
        try:
            if controller:
                if revoke:
                    controller.stop_live()
                    with suppress(ApiError):
                        controller.cloud.revoke_session()
                controller.logout()
        finally:
            if mock:
                mock.close()

    def show_login(self, *, prefer_cloud=False, prefer_mode=None, notice=""):
        if self.busy or self.closing:
            return
        if self.login_dialog is not None:
            self.login_dialog.activateWindow()
            return
        if self.controller is None:
            self.hide()
        dialog = ConnectionDialog(
            self, self.boot_config, self.load_error,
            prefer_mode=prefer_mode or ("cloud" if prefer_cloud else self.mode or "edge"),
            relay=self.relay, relay_error=self.relay_error,
            required=self.controller is None, notice=notice,
        )
        self.login_dialog = dialog

        def finished(_):
            self.login_dialog = None
            dialog.deleteLater()
            if self.controller is not None and not self.closing:
                self.show()
            elif not self.closing:
                self.close()

        dialog.finished.connect(finished)
        dialog.open()

    def record(self, group, key):
        if key is None:
            return None
        index = {"devices": "device_id", "events": "event_id", "alarms": "alarm_id", "models": "model_id"}.get(group, "user_id")
        return next((item for item in self.state.get(group, []) if item.get(index) == key), None)

    def user_name(self, user_id):
        if not user_id:
            return "未接手"
        current = self.state.get("user") or {}
        user = current if current.get("user_id") == user_id else self.record("users", user_id)
        return (user or {}).get("display_name") or (user or {}).get("username") or user_id

    def cameras(self):
        return [
            (device, camera)
            for device in self.state.get("devices", [])
            for camera in device.get("cameras") or []
        ]

    def refresh(self):
        controller = self.require_cloud()
        if controller:
            self.run(controller.refresh, lambda _: self.render())

    def select_alarm(self, alarm_id):
        self.pages.selected_alarm = alarm_id
        search, status, level = self.pages.filters["alarms"]
        search.clear()
        alarm = self.record("alarms", alarm_id)
        status.setCurrentIndex(1 if alarm and alarm.get("status") == "RESOLVED" else 0)
        level.setCurrentIndex(0)
        self.navigate("alarms")

    def open_alarm_event(self):
        alarm = self.record("alarms", self.pages.tables["alarms"].current_id())
        if alarm:
            self.open_event(alarm["event_id"], alarm)
        else:
            self.inform("请选择一条告警。")

    def open_history_event(self):
        event_id = self.pages.tables["history"].current_id()
        if event_id:
            self.open_event(event_id)
        else:
            self.inform("请选择一条事件。")

    def open_event(self, event_id, alarm=None):
        controller = self.require_cloud()
        if controller:
            source = self.page
            back_label = {
                "dashboard": "返回值班总览",
                "alarms": "返回告警中心",
                "history": "返回事件列表",
            }.get(source, "返回")

            def show(event):
                if self.controller is not controller or self.page != source:
                    return
                related = next((a for a in self.state.get("alarms", []) if a.get("event_id") == event_id), alarm)
                dialog = EventDialog(self, event, related, back_label=back_label)
                dialog.exec()
                dialog.deleteLater()

            self.run(lambda: controller.cloud.event(event_id), show)

    def alarm_action(self, operation):
        alarm = self.record("alarms", self.pages.tables["alarms"].current_id())
        controller = self.require_cloud()
        if not controller or not alarm or self.role not in OPERATORS:
            return
        payload = {}
        if operation == "assign":
            choices = [
                (u["user_id"], u.get("display_name") or u.get("username") or u["user_id"])
                for u in self.state.get("users", []) if u.get("role") in OPERATORS
            ]
            user = self.state.get("user") or {}
            if not choices and user.get("user_id"):
                choices = [(user["user_id"], self.user_name(user["user_id"]))]
            if not choices:
                self.inform("当前没有可分派的值班人员。")
                return
            owner = combo(choices)
            if not form_dialog(self, "分派告警", [("接手人员", owner)], submit="确认分派"):
                return
            payload = {"handler_user_id": owner.currentData()}
        elif operation == "on_my_way":
            if not controller.cloud.config.cloud_stream:
                operation = "assign"
                payload = {"action": "ON_MY_WAY"}
        elif operation == "resolve":
            payload = resolution(self)
            if payload is None:
                return
        elif operation == "defer":
            reason_field = QLineEdit()
            reason_field.setPlaceholderText("例如：正在赶往现场，稍后处理")

            def validate_reason():
                if reason_field.text().strip():
                    return None
                return reason_field, "请填写延后原因。"

            if not form_dialog(
                self, "延后处理", [("延后原因", reason_field)],
                submit="确认延后", validate=validate_reason,
                hint="延后期间暂停自动升级，默认 30 分钟后恢复判定。",
            ):
                return
            payload = {"reason": reason_field.text().strip()}
        elif operation == "resume":
            payload = {}
        self.run(
            lambda: controller.alarm_action(alarm["alarm_id"], operation, **payload),
            lambda _: self.inform(f"{self.service_name}已确认告警更新。"),
        )

    def open_live(self, device, camera):
        self.navigate("live")
        field = self.pages.live_channels
        for index in range(field.count()):
            if field.itemData(index) == (device["device_id"], camera["camera_id"]):
                field.setCurrentIndex(index)
                self.request_live()
                return
        self.inform("当前通道没有可用的在线设备。")

    def stop_live_media(self, *_, defer=False):
        self.live_request += 1
        leave = self.live_cancel() if self.live_cancel else None
        self.live_cancel = None
        if self.live_cleanup:
            self.live_cleanup()
            self.live_cleanup = None
        self.pages.live_media.stop()
        self.pages.live_media.message.setText("选择在线通道后打开视频。")
        if leave:
            if defer:
                return leave
            self.run(leave, locked=False, quiet=True)

    def request_live(self):
        controller = self.require_cloud()
        if not controller:
            return
        channel = self.pages.live_channels.currentData()
        if channel is None:
            self.inform("目前没有在线的视频通道。")
            return
        previous_leave = self.stop_live_media(defer=True)
        serial = self.live_request
        media = self.pages.live_media
        media.message.setText("正在申请视频会话…")

        cloud = controller.cloud
        canceled = Event()
        lock = Lock()
        session_id = None

        def leave(identifier):
            with suppress(ApiError):
                cloud.leave_live_session(identifier)

        def cancel():
            with lock:
                canceled.set()
                identifier = session_id
            return (lambda: leave(identifier)) if identifier else None

        def work():
            nonlocal session_id
            if previous_leave:
                previous_leave()
            if canceled.is_set():
                return {}
            if not cloud.config.cloud_stream:
                return cloud.live_session(*channel)
            ticket = cloud.live_session(*channel, canceled=canceled)
            with lock:
                if not canceled.is_set():
                    session_id = ticket.get("session_id")
                    return ticket
            if ticket.get("session_id"):
                leave(ticket["session_id"])
            return {}

        self.live_cancel = cancel

        def opened(ticket):
            if serial != self.live_request:
                return
            if ticket.get("stream_type") == "jpeg_snapshot" and ticket.get("stream_url"):
                media.open_snapshots(ticket["stream_url"], self.network, self.request_live)
            elif ticket.get("stream_type") == "mjpeg":
                media.open_snapshots(ticket["stream_url"], self.network, self.request_live, mjpeg=True)
            elif ticket.get("stream_url"):
                media.load(ticket["stream_url"], loop=self.mock is not None)
            elif self.live_receiver and ticket.get("signaling_url"):
                try:
                    self.live_cleanup = self.live_receiver(media, ticket)
                except Exception as exc:
                    media.message.setText(f"视频接收器无法建立会话（{type(exc).__name__}）。")
            elif ticket.get("signaling_url"):
                media.message.setText("已取得 Cloud 会话授权。此版本需要团队 WebRTC 信令适配器才能建立实时视频。")
            else:
                media.message.setText("Cloud 当前未提供可用的视频会话。")

        def failed(message):
            if serial == self.live_request:
                media.message.setText(message)

        self.run(work, opened, failed, locked=False, quiet=True)

    def request_room_feed(self, channel, feed):
        controller = self.controller
        if not self.relay_mode or not controller or not self.pages.room_feed_is_current(channel, feed):
            return

        def opened(ticket):
            if self.pages.room_feed_is_current(channel, feed):
                if ticket.get("stream_type") == "jpeg_snapshot" and ticket.get("stream_url"):
                    feed.start(ticket["stream_url"])
                else:
                    feed.message.setText("Edge 当前未提供画面。")

        def failed(_):
            if self.pages.room_feed_is_current(channel, feed):
                feed.message.setText("正在等待 Edge 视频…")
                QTimer.singleShot(2500, lambda: self.request_room_feed(channel, feed))

        self.run(lambda: controller.cloud.live_session(*channel), opened, failed, locked=False, quiet=True)

    def device_details(self):
        device = self.record("devices", self.pages.tables["devices"].current_id())
        controller = self.require_cloud()
        if not controller or not device:
            return
        def show(data):
            lines = [
                data.get("name") or device["device_id"], DEVICE.get(data.get("device_status"), "未知"),
                f"Edge {data.get('edge_version') or '—'}   模型 {data.get('model_version') or '—'}",
                f"帧率 {data.get('fps', '—')} fps   CPU {pct(data.get('cpu'))}   GPU {pct(data.get('gpu'))}   内存 {pct(data.get('memory'))}",
                f"最后心跳 {local_time(data.get('last_seen'))}",
            ]
            QMessageBox.information(self, "设备详情", "\n".join(lines))
        self.run(lambda: controller.cloud.device(device["device_id"]), show)

    def load_device_live_sessions(self):
        device = self.record("devices", self.pages.tables["devices"].current_id())
        controller = self.require_cloud()
        if not controller:
            return
        if not device:
            self.inform("请先选择设备。")
            return
        self.run(
            lambda: controller.cloud.device_live_sessions(device["device_id"]),
            lambda data: self.show_device_live_sessions(device, data),
            lambda message: self.inform(message),
            locked=False,
        )

    def show_device_live_sessions(self, device, data):
        self.pages.device_session_device = device
        self.pages.device_sessions = list((data or {}).get("items") or [])
        self.pages.render()
        if not self.pages.device_sessions:
            self.inform(f"{device.get('name') or device['device_id']} 暂无近期预览记录。")

    def device_config(self):
        device = self.record("devices", self.pages.tables["devices"].current_id())
        controller = self.require_cloud()
        if not controller or not device or self.role not in ADMINS:
            self.inform("请先选择设备，并使用管理员账号。")
            return
        key = combo([("warning", "预警阈值"), ("critical", "高危阈值")])
        field = QLineEdit()
        field.setPlaceholderText("例如 0.75")

        def validate_threshold():
            try:
                value = float(field.text().strip())
                if 0 < value <= 1 and (key.currentData() != "warning" or value < 1):
                    return None
            except ValueError:
                pass
            return field, "请输入大于 0 的数值。预警阈值须低于 1，高危阈值最高为 1。"

        if not form_dialog(
            self, "调整设备风险阈值", [("参数", key), ("阈值", field)],
            submit="发送配置", validate=validate_threshold,
        ):
            return
        value = float(field.text().strip())
        self.run(
            lambda: controller.device_command(device["device_id"], "UPDATE_CONFIG", {"risk": {key.currentData(): value}}),
            lambda data: self.inform(f"{self.service_name}已受理命令 {data.get('command_id', '')}。可在设备页查看回执。"),
        )

    def device_ping(self):
        device = self.record("devices", self.pages.tables["devices"].current_id())
        controller = self.require_cloud()
        if controller and device and self.role in ADMINS:
            self.run(
                lambda: controller.device_command(device["device_id"], "PING"),
                lambda data: self.inform(f"{self.service_name}已受理连通测试 {data.get('command_id', '')}。可在设备页查看回执。"),
            )

    def model_details(self):
        model = self.record("models", self.pages.tables["models"].current_id())
        if not model:
            self.inform("请选择一个模型版本。")
            return
        if self.relay_mode and not model.get("metrics"):
            self.inform(f"Edge 上报版本：{model.get('model_version') or '—'}。暂无评估指标。")
            return
        metrics = model.get("metrics") or {}
        lead = metrics.get("lead_time_ms")
        lead = f"{lead / 1000:.2f} s" if isinstance(lead, (float, int)) else "—"
        QMessageBox.information(self, "模型指标", "\n".join([
            f"{model.get('name')}  {model.get('model_version')}",
            f"F1  {pct(metrics.get('f1'))}   ·   召回率  {pct(metrics.get('recall'))}",
            f"平均提前量  {lead}",
            f"每小时误报  {metrics.get('false_alarms_per_hour', '—')}",
        ]))

    def model_action(self, operation):
        if self.relay_mode:
            return
        model = self.record("models", self.pages.tables["models"].current_id())
        controller = self.require_cloud()
        if not controller or not model or self.role not in ADMINS:
            self.inform("请先选择模型，并使用管理员账号。")
            return
        devices = QListWidget()
        for device in self.state.get("devices", []):
            if device.get("device_status") in {"ONLINE", "DEGRADED"}:
                item = QListWidgetItem(device.get("name") or device["device_id"], devices)
                item.setData(Qt.ItemDataRole.UserRole, device["device_id"])
                item.setCheckState(Qt.CheckState.Unchecked)
        title = "回滚到所选版本" if operation == "rollback" else "部署所选版本"
        if not devices.count():
            self.inform("目前没有可选的在线目标设备。")
            return

        def selected_devices():
            return [
                devices.item(i).data(Qt.ItemDataRole.UserRole) for i in range(devices.count())
                if devices.item(i).checkState() == Qt.CheckState.Checked
            ]

        def validate_targets():
            return None if selected_devices() else (devices, "请至少勾选一台目标设备。")

        if not form_dialog(
            self, title, [("模型版本", label(model.get("model_version"))), ("目标设备", devices)],
            submit="确认回滚" if operation == "rollback" else "确认部署",
            hint="Cloud 将向选中的设备发送模型切换任务，实际结果由设备回报。",
            validate=validate_targets,
        ):
            return
        ids = selected_devices()
        self.run(
            lambda: controller.model_action(model["model_id"], operation, ids),
            lambda data: self.inform(f"Cloud 已受理任务 {data.get('deployment_id') or data.get('command_id') or '—'}。"),
        )

    def new_alarm_rule(self):
        self.open_alarm_rule()

    def edit_alarm_rule(self):
        rule = self.record("alarm_rules", self.pages.tables["alarm_rules"].current_id())
        if rule:
            self.open_alarm_rule(rule)

    def open_alarm_rule(self, rule=None):
        controller = self.require_cloud()
        if not controller or self.role not in ADMINS:
            self.inform("仅机构管理员可维护告警规则。")
            return
        payload = alarm_rule_dialog(self, rule)
        if not payload:
            return
        if rule:
            self.run(
                lambda: controller.cloud.update_alarm_rule(rule["rule_id"], payload),
                lambda _: self._rule_saved("规则已更新。"),
            )
        else:
            self.run(
                lambda: controller.cloud.create_alarm_rule(payload),
                lambda _: self._rule_saved("规则已创建。"),
            )

    def toggle_alarm_rule(self):
        rule = self.record("alarm_rules", self.pages.tables["alarm_rules"].current_id())
        controller = self.require_cloud()
        if not rule or not controller or self.role not in ADMINS:
            self.inform("请先选择规则，并使用管理员账号。")
            return
        target = "INACTIVE" if rule.get("status") == "ACTIVE" else "ACTIVE"
        self.run(
            lambda: controller.cloud.update_alarm_rule(rule["rule_id"], {"status": target}),
            lambda _: self._rule_saved("已停用规则。" if target == "INACTIVE" else "已启用规则。"),
        )

    def _rule_saved(self, message):
        self.inform(message)
        self.refresh()

    def load_audit_logs(self):
        controller = self.require_cloud()
        if not controller or self.role not in ADMINS:
            self.inform("仅管理员可查看审计日志。")
            return
        result = self.pages.audit_result.currentData() or None
        self.run(
            lambda: controller.cloud.audit_logs(result=result),
            self._audit_loaded,
        )

    def _audit_loaded(self, data):
        self.pages.audit_rows = data.get("items") or []
        self.pages.audit_total = data.get("total") or 0
        self.pages.render_audit()
        self.inform(f"已加载审计日志 {len(self.pages.audit_rows)} 条。")

    def load_app_releases(self):
        controller = self.require_cloud()
        if not controller:
            self.inform("请先连接 Cloud。")
            return
        self.run(lambda: controller.cloud.app_releases(), self._releases_loaded)

    def _releases_loaded(self, data):
        self.pages.app_release_rows = data.get("items") or []
        self.pages.app_release_total = data.get("total") or 0
        self.pages.render_app_releases()
        self.inform(f"已加载版本 {len(self.pages.app_release_rows)} 条。")

    def _selected_release(self):
        release_id = self.pages.tables["app_releases"].current_id()
        return next(
            (row for row in getattr(self.pages, "app_release_rows", [])
             if row.get("app_release_id") == release_id),
            None,
        )

    def register_app_release(self):
        controller = self.require_cloud()
        if not controller or self.role != "SYSTEM_ADMIN":
            self.inform("仅系统管理员可注册版本。")
            return
        payload = app_release_dialog(self)
        if not payload:
            return
        self.run(
            lambda: controller.cloud.register_app_release(payload),
            lambda _: (self.inform("版本已登记（草稿），可继续发布。"), self.load_app_releases()),
        )

    def publish_app_release(self):
        controller = self.require_cloud()
        release = self._selected_release()
        if not controller or self.role != "SYSTEM_ADMIN" or not release:
            self.inform("请选择版本并使用系统管理员账号。")
            return
        percent, confirmed = QInputDialog.getInt(
            self, "发布版本", f"灰度比例（0–100）：{release.get('version')}", 100, 0, 100,
        )
        if not confirmed:
            return
        self.run(
            lambda: controller.cloud.publish_app_release(release["app_release_id"], {"rollout_percent": percent}),
            lambda _: (self.inform(f"已发布（灰度 {percent}%）。"), self.load_app_releases()),
        )

    def withdraw_app_release(self):
        controller = self.require_cloud()
        release = self._selected_release()
        if not controller or self.role != "SYSTEM_ADMIN" or not release:
            self.inform("请选择版本并使用系统管理员账号。")
            return
        answer = QMessageBox.question(self, "下线版本", f"确认下线 {release.get('version')}？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.run(
            lambda: controller.cloud.withdraw_app_release(release["app_release_id"]),
            lambda _: (self.inform("已下线。"), self.load_app_releases()),
        )

    def remind_app_release(self):
        controller = self.require_cloud()
        release = self._selected_release()
        if not controller or self.role != "SYSTEM_ADMIN" or not release:
            self.inform("请选择版本并使用系统管理员账号。")
            return
        self.run(
            lambda: controller.cloud.remind_app_release(release["app_release_id"]),
            lambda _: self.inform("已向待更新用户发送提醒。"),
        )

    def load_family_accounts(self):
        controller = self.require_cloud()
        if not controller:
            return
        self.run(lambda: controller.cloud.family_accounts(), self._family_loaded)

    def _family_loaded(self, data):
        self.pages.family_rows = data.get("items") or []
        self.pages.family_total = data.get("total") or 0
        self.pages.render_family_accounts()

    def new_family_account(self):
        controller = self.require_cloud()
        if not controller or self.role != "ORGANIZATION_ADMIN":
            self.inform("仅机构管理员可创建家属账号。")
            return
        residents = self.state.get("residents") or []
        if not residents:
            self.inform("尚未加载住户列表，请稍后重试。")
            return
        payload = family_account_dialog(self, residents)
        if not payload:
            return
        self.run(
            lambda: controller.cloud.create_family_account(payload),
            lambda _: (self.inform("家属账号已创建并绑定住户。"), self.load_family_accounts()),
        )

    def revoke_family_binding(self):
        controller = self.require_cloud()
        relationship_id = self.pages.tables["family_accounts"].current_id()
        if not controller or self.role not in ADMINS or not relationship_id:
            self.inform("请选择一条已绑定记录并使用管理员账号。")
            return
        self.run(
            lambda: controller.cloud.revoke_relationship(relationship_id),
            lambda _: (self.inform("已解绑该住户。"), self.load_family_accounts()),
        )

    def send_device_command(self):
        controller = self.require_cloud()
        device_id = self.pages.cmd_device.currentData()
        command_type = self.pages.cmd_type.currentData()
        if not controller or not device_id:
            self.inform("请选择设备并连接 Cloud。")
            return
        parameters = None
        raw = self.pages.cmd_params.text().strip()
        if raw:
            try:
                parameters = json.loads(raw)
            except Exception:
                self.inform("参数不是合法 JSON。")
                return
        self.run(
            lambda: controller.cloud.create_device_command(device_id, command_type, parameters),
            lambda _: (self.inform("命令已下发。"), self.load_device_commands()),
            lambda exc: self.inform(f"下发失败：{exc}"),
            locked=False,
        )

    def load_device_commands(self):
        controller = self.require_cloud()
        device_id = self.pages.cmd_device.currentData()
        if not controller or not device_id:
            self.inform("请选择设备并连接 Cloud。")
            return
        self.run(
            lambda: controller.cloud.device_commands(device_id),
            lambda data: self.pages.update_command_history(data.get("items") or []),
            lambda exc: self.inform(f"加载失败：{exc}"),
            locked=False,
        )

    def load_push_stats(self):
        controller = self.require_cloud()
        if not controller:
            return
        self.run(
            lambda: controller.cloud.push_stats(),
            self.pages.render_push_stats,
            lambda exc: self.pages.push_stats_note.setText(f"推送统计加载失败：{exc}"),
            locked=False,
        )

    def load_notification_prefs(self):
        controller = self.require_cloud()
        if not controller:
            return
        self.run(
            lambda: controller.cloud.get_notification_preferences(),
            self.pages.fill_notification_prefs,
            locked=False,
        )

    def save_notification_prefs(self):
        controller = self.require_cloud()
        if not controller:
            self.inform("请先连接 Cloud。")
            return
        payload = self.pages.collect_notification_prefs()
        self.run(
            lambda: controller.cloud.update_notification_preferences(payload),
            lambda _: self.inform("推送偏好已保存。"),
            lambda exc: self.inform(f"保存失败：{exc}"),
            locked=False,
        )

    def load_install_coverage(self):
        controller = self.require_cloud()
        if not controller:
            self.inform("请先连接 Cloud。")
            return
        self.run(
            lambda: (controller.cloud.app_install_stats(), controller.cloud.app_install_trend(days=7)),
            lambda pair: self.pages.update_install_coverage(pair[0], pair[1]),
            lambda exc: self.inform(f"加载失败：{exc}"),
            locked=False,
        )

    def load_device_trends(self):
        controller = self.require_cloud()
        device_id = self.pages.trend_device.currentData()
        minutes = self.pages.trend_range.currentData() or 60
        if not controller or not device_id:
            self.inform("请选择设备，并先连接 Cloud。")
            return
        self.run(
            lambda: (
                controller.cloud.device_risk_history(device_id, minutes=minutes, bucket_seconds=60),
                controller.cloud.device_status_history(device_id, minutes=minutes, bucket_seconds=60),
            ),
            lambda pair: self.pages.update_trend_charts(pair[0], pair[1]),
            lambda exc: self.inform(f"加载失败：{exc}"),
            locked=False,
        )

    def diagnose(self):
        controller = self.require_cloud()
        if not controller:
            return
        events = [e for e in self.state.get("events", []) if e.get("video_available")]

        def work():
            results = {}
            try:
                controller.cloud.health()
                controller.cloud.devices()
                results["REST / JWT"] = "通过"
            except (ApiError, ValueError, OSError) as exc:
                results["REST / JWT"] = str(exc)
            results["WebSocket"] = controller.snapshot().get("diagnostics", {}).get("websocket", "—")
            if events:
                try:
                    source = controller.cloud.event_video(events[0]["event_id"])["url"]
                    with urlopen(Request(source, headers={"Range": "bytes=0-15"}), timeout=5) as response:
                        media_format = response.headers.get_content_type()
                        if not media_format.startswith("video/") or not response.read(16):
                            raise ValueError("服务未返回视频字节")
                    results["视频服务"] = f"可访问（{media_format}）"
                except (ApiError, ValueError, KeyError, OSError) as exc:
                    results["视频服务"] = f"不可用（{getattr(exc, 'code', type(exc).__name__)}）"
            else:
                results["视频服务"] = "当前无可测试的授权录像"
            return results
        self.run(work, lambda results: QMessageBox.information(self, "连接诊断", "\n".join(f"{k}  {v}" for k, v in results.items())))

    def scenario(self, name):
        mock = self.mock
        if mock:
            self.run(lambda: mock.set_scenario(name), lambda _: self.inform("Demo 场景已生效。"), locked=False)

    def closeEvent(self, event):
        self.pages.stop_room_feeds()
        if self.jobs:
            self.inform("等待当前请求结束后退出…")
            QTimer.singleShot(150, self.close)
            event.ignore()
            return
        self.closing = True
        if self.login_dialog is not None:
            self.login_dialog.reject()
        leave = self.stop_live_media(defer=True)
        if leave:
            leave()
        self.close_session(self.controller, self.mock, revoke=True)
        super().closeEvent(event)
        self.shutdown_finished.emit()
