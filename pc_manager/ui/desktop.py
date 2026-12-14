"""Offline EquiGuard workspace. All credentials and network I/O stay on the Qt side."""

import json
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, QObject, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

from pc_manager import __version__
from pc_manager.mock_data import TEMPORARY_PASSWORD, TEMPORARY_USERNAME
from . import theme
from .equi_data import present, save_profile, save_room
from .media import SnapshotFeed, SnapshotSurface
from .login_controls import system_reduced_motion
from .widgets import ADMINS, OPERATORS, RESULT, label
from .workspace_store import account_key


class WorkspacePage(QWebEnginePage):
    """Only the bundled local UI may use the session bridge."""

    def __init__(self, path, parent):
        super().__init__(parent)
        self.entry = QUrl.fromLocalFile(str(path))

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        return is_main_frame and url == self.entry

    def createWindow(self, window_type):
        return None


class Desktop(QObject):
    snapshot = Signal(str)
    frameReady = Signal(str, str)
    videoStatus = Signal(str, str)
    message = Signal(str, bool)
    route = Signal(str, str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.view = QWebEngineView(window)
        self.view.setAccessibleName("守衡 · EquiGuard 工作台")
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.setAcceptDrops(False)
        self.page = WorkspacePage(window.resources / "equiguard" / "index.html", self.view)
        self.view.setPage(self.page)
        self.page.setBackgroundColor(QColor(theme.BG))
        settings = self.page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, False)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("guard", self)
        self.page.setWebChannel(self.channel)
        self.session = uuid4().hex
        self.controller = None
        self.connected = False
        self.last_snapshot = None
        self.current_view = "overview"
        self.channels = []
        self.feeds = {}
        self.frame_ids = {}
        self.video_status = {}
        self.video_timer = QTimer(self)
        self.video_timer.setInterval(125)
        self.video_timer.timeout.connect(self.share_frames)
        theme.theme_state.changed.connect(self.theme_changed)
        self.page.loadFinished.connect(self.load_completed)
        self.page.load(self.page.entry)

    def load_completed(self, success):
        if not success and not self.window.closing:
            self.show_tools()
            self.window.inform("守衡主界面加载失败，已打开本机操作工具。", "error")

    def theme_changed(self, mode):
        self.page.setBackgroundColor(QColor(theme.BG))
        if self.connected:
            self.publish()

    def show_tools(self):
        if not self.view.isHidden():
            self.stop_video()
            self.view.hide()
            self.window.native.show()

    def show_workspace(self, view=None):
        w = self.window
        self.stop_video()
        w.stop_live_media()
        w.pages.stop_room_feeds()
        w.native.hide()
        self.view.show()
        w.page = "dashboard"
        if view:
            self.current_view = view
        self.publish()
        if self.connected:
            self.route.emit(self.current_view, "")
        self.view.setFocus()

    def leave_session(self):
        self.stop_video()
        w = self.window
        if w.controller:
            key = account_key(w)
            w.read_history[key] = {
                alarm_id: w.notifications.latest.get(alarm_id)
                for alarm_id in w.notifications.read
            }
        self.controller = None
        self.last_snapshot = None
        self.session = uuid4().hex
        if self.connected:
            self.snapshot.emit(json.dumps({"session": self.session, "signedIn": False}))

    @Slot()
    def ready(self):
        self.connected = True
        self.last_snapshot = None
        self.publish()

    def display_data(self):
        w = self.window
        data = present(w)
        reduced = bool(data["signedIn"] and w.pages.workspaces.saved.get("reduced_motion"))
        system_reduced = system_reduced_motion()
        QApplication.instance().setProperty("workstationReducedMotion", reduced)
        data.update(
            session=self.session, theme=theme.current_theme(), version=__version__,
            busy=w.busy, demo=w.mock is not None, relay=w.relay_mode, modeName=w.mode_name,
            enrollment=w.role in ADMINS and not w.relay_mode,
            show_recent=w.pages.workspaces.saved.get("show_recent_events", True),
            environment="本地连接" if w.mock else "Edge 中继" if w.relay_mode else "Cloud",
            issue=w.connection.property("state") == "bad", reduceMotion=system_reduced or reduced,
            systemReduced=system_reduced, motionPreference=reduced,
            status=w.connection.text().lstrip("●○ "),
        )
        if not data["signedIn"]:
            return data
        data["stats"]["offline"] = sum(d["device_status"] == "OFFLINE" for d in data["devices"])
        available = {camera["camera_id"] for device, camera in w.cameras()
                     if w.pages.video_channel_ready(device, camera)}
        for item in data["rooms"]:
            item["available"] = item["online"] and item["id"] in available
        related = {a["event_id"]: a for a in data["alerts"]}
        for event in data["events"]:
            alarm = related.get(event["event_id"])
            if alarm:
                event.update(disposition=alarm["disposition"], owner=alarm["owner"])
            elif event.get("result"):
                event["disposition"] = RESULT.get(event["result"], "已有复核记录")
        return data

    def publish(self):
        if not self.connected or self.window.closing:
            return
        w = self.window
        if w.controller is not self.controller:
            self.session = uuid4().hex
            self.controller = w.controller
            self.current_view = "overview"
        if w.controller:
            previous = w.read_history.get(account_key(w))
            if previous is not None and w.notifications.latest:
                w.notifications.read.update(key for key, value in previous.items()
                                            if w.notifications.latest.get(key) == value)
                w.read_history.pop(account_key(w), None)
        value = json.dumps(self.display_data(), ensure_ascii=False, allow_nan=False)
        if value != self.last_snapshot:
            self.last_snapshot = value
            self.snapshot.emit(value)

    @Slot(str, str, result=str)
    def command(self, action, body):
        try:
            params = json.loads(body)
            if not isinstance(params, dict) or params.get("session") != self.session or not self.window.controller:
                raise ValueError("会话已变更，请重新选择操作。")
            result = self.dispatch(action, params)
            return json.dumps(result or {"ok": True}, ensure_ascii=False)
        except (TypeError, KeyError, ValueError, OSError) as exc:
            return json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False)

    def dispatch(self, action, params):
        w = self.window
        key = params.get("id", "")
        if action == "theme":
            theme.apply_theme(QApplication.instance(), params["mode"])
        elif action == "motion":
            if type(params.get("reduce")) is not bool:
                raise ValueError("动效配置无效。")
            if not w.pages.workspaces.save({"reduced_motion": params["reduce"]}):
                raise ValueError("未能保存动效偏好，请重试。")
            self.publish()
        elif action == "media":
            if not self.view.isHidden():
                self.set_video(params["view"], params["ids"])
        elif action == "save":
            if params.get("kind") == "room":
                result = save_room(w, key, params["fields"])
            elif params.get("kind") == "account":
                result = save_profile(w, params["fields"]["name"])
            else:
                raise ValueError("资料类型无效。")
            if result["ok"]:
                w.render()
                result["snapshot"] = self.display_data()
            return result
        elif action in {"read", "read-all"}:
            if action == "read-all":
                w.notifications.read.update(a["alarm_id"] for a in w.notifications.recent()
                                            if w.pages.workspaces.notification_allowed(a))
            elif key in w.notifications.items:
                w.notifications.read.symmetric_difference_update({key})
            w.update_notification_badge()
            self.publish()
        elif action == "tool":
            if key not in w.pages.views or (key == "enrollment" and (w.role not in ADMINS or w.relay_mode)):
                raise ValueError("该功能在当前连接中不可用。")
            w.navigate(key)
        elif action == "claim":
            self.claim(key)
        elif action == "process":
            if w.record("alarms", key):
                w.select_alarm(key)
        elif action == "evidence":
            if w.record("events", key) or any(a.get("event_id") == key for a in w.state.get("alarms", [])):
                w.open_event(key)
        elif action == "connection-login":
            w.show_login()
        elif action == "search":
            w.show_search()
        elif action == "logout":
            if w.busy:
                raise ValueError("请等待当前请求完成后退出。")
            w.sign_out()
        elif action == "diagnose":
            w.diagnose()
        elif action == "refresh":
            if not w.busy:
                w.run(w.controller.refresh, lambda _: w.inform("工作台数据已同步。"))
        elif action == "demo":
            w.switch_demo(w.mock is None)
        elif action == "reset" and w.mock:
            if w.busy:
                raise ValueError("当前操作仍在进行。")
            self.reset_demo()
        else:
            raise ValueError("当前操作不可用。")

    def reset_demo(self):
        w = self.window
        user = w.state["user"]
        name = user.get("username")
        if not name:
            from pc_manager.mock_data import USERS
            name = next((key for key, identity in USERS.items() if identity["user_id"] == user["user_id"]), None)
        if not name:
            raise ValueError("请重新登录演示账户。")
        from pc_manager.mock_data import DEMO_PASSWORD
        password = TEMPORARY_PASSWORD if name == TEMPORARY_USERNAME else DEMO_PASSWORD
        original = self.current_view
        def finished():
            w.notifications.read.clear()
            w.read_history.pop(account_key(w), None)
            self.show_workspace(original)
            self.message.emit("演示数据已重置，已保存的资料继续使用。", False)
        w.open_connection(None, name, password, demo=True, on_success=finished)

    def claim(self, identifier):
        w = self.window
        if w.role not in OPERATORS:
            raise ValueError("当前账户没有接手权限。")
        if w.busy:
            raise ValueError("正在提交，请稍候。")
        alarm = w.record("alarms", identifier)
        if not alarm or alarm["status"] != "NEW":
            raise ValueError("告警状态已更新，请重新查看。")
        controller = w.controller
        operator = w.state["user"]["user_id"]
        demo = w.mock is not None

        def take():
            if controller.cloud.config.cloud_stream:
                return controller.alarm_action(identifier, "assign", handler_user_id=operator)
            acknowledged = controller.alarm_action(identifier, "acknowledge")
            if demo and acknowledged["status"] == "ACKNOWLEDGED":
                return controller.alarm_action(identifier, "assign", action="ON_MY_WAY")
            return acknowledged

        w.run(take, lambda _: w.inform("已接手告警，告警保持开启。"), task="正在确认接手…")

    def stop_video(self):
        self.video_timer.stop()
        if self.channels and self.current_view == "monitor":
            self.window.stop_live_media()
        self.channels = []
        self.frame_ids.clear()
        self.video_status.clear()
        for feed in self.feeds.values():
            feed.stop()
            feed.surface.deleteLater()
        self.feeds.clear()

    def set_video(self, view, ids):
        w = self.window
        self.stop_video()
        self.current_view = view
        w.page = "dashboard"
        if view not in {"monitor", "multi"}:
            return
        valid = {camera["camera_id"]: (device["device_id"], camera["camera_id"])
                 for device, camera in w.cameras() if w.pages.video_channel_ready(device, camera)}
        self.channels = [valid[key] for key in ids if key in valid][:1 if view == "monitor" else 4]
        if not self.channels:
            return
        if view == "monitor":
            w.page = "live"
            w.pages.render_live()
            field = w.pages.live_channels
            for index in range(field.count()):
                if field.itemData(index) == self.channels[0]:
                    field.setCurrentIndex(index)
                    w.request_live()
                    break
        elif w.relay_mode:
            for device_id, camera_id in self.channels:
                surface = SnapshotSurface(0, w)
                surface.hide()
                message = label()
                message.setParent(surface)
                feed = SnapshotFeed(surface, message, w.network,
                                    lambda key=camera_id: self.start_feed(key), interval=350)
                self.feeds[camera_id] = feed
                self.start_feed(camera_id)
        self.video_timer.start()

    def start_feed(self, camera_id):
        w = self.window
        feed = self.feeds.get(camera_id)
        channel = next((item for item in self.channels if item[1] == camera_id), None)
        if not feed or not channel or not w.controller:
            return
        cloud = w.controller.cloud

        def opened(ticket):
            if self.feeds.get(camera_id) is feed and ticket.get("stream_type") == "jpeg_snapshot":
                feed.start(ticket["stream_url"])

        def retry(_):
            if self.feeds.get(camera_id) is feed:
                QTimer.singleShot(2500, lambda: self.start_feed(camera_id) if self.feeds.get(camera_id) is feed else None)

        w.run(lambda: cloud.live_session(*channel), opened, retry, locked=False, quiet=True)

    def share_frames(self):
        if not self.channels or self.view.isHidden():
            return
        for _, key in self.channels:
            if self.current_view == "monitor":
                media = self.window.pages.live_media
                status = media.message.text()
                if media.snapshot and (getattr(media.snapshot, "reply", None) is not None
                                       or not media.snapshot.surface.frame.isNull()):
                    frame = media.snapshot.surface.frame
                else:
                    frame = QPixmap.fromImage(media.video.videoSink().videoFrame().toImage())
            else:
                feed = self.feeds.get(key)
                frame = feed.surface.frame if feed else QPixmap()
                status = feed.message.text() if feed else ""
            if status != self.video_status.get(key):
                self.video_status[key] = status
                self.videoStatus.emit(key, status)
            current = frame.cacheKey() if not frame.isNull() else 0
            if current == self.frame_ids.get(key):
                continue
            self.frame_ids[key] = current
            if not current:
                self.frameReady.emit(key, "")
                continue
            width = 960 if self.current_view == "monitor" else 480
            if frame.width() > width:
                frame = frame.scaledToWidth(width, Qt.TransformationMode.FastTransformation)
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if frame.save(buffer, "JPEG", 83):
                self.frameReady.emit(key, bytes(buffer.data().toBase64()).decode("ascii"))

