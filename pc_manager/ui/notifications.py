"""Session-scoped alarm notifications for the current signed-in account."""

from datetime import datetime, timedelta

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .widgets import RISK, STATUS, button, label, local_time, parse_time


class AlarmNotifications:
    def __init__(self):
        self.reset(None)

    def reset(self, session):
        self.session = session
        self.latest = {}
        self.items = {}
        self.read = set()

    def sync(self, session, alarms):
        if self.session is not session:
            self.reset(session)
        visible_ids = {alarm["alarm_id"] for alarm in alarms}
        for key in self.latest.keys() - visible_ids:
            self.items.pop(key, None)
            del self.latest[key]
            self.read.discard(key)
        for alarm in alarms:
            key = alarm["alarm_id"]
            signature = (
                alarm.get("updated_at") or alarm.get("created_at"),
                alarm.get("status"),
                alarm.get("handler_user_id"),
                alarm.get("risk_level"),
            )
            if key not in self.latest and alarm.get("status") == "RESOLVED":
                continue
            if self.latest.get(key) != signature:
                self.latest[key] = signature
                self.items[key] = alarm
                self.read.discard(key)
        if len(self.items) > 100:
            retained = {alarm["alarm_id"] for alarm in self.recent()[:100]}
            self.items = {key: alarm for key, alarm in self.items.items() if key in retained}
            self.read.intersection_update(retained)

    def recent(self):
        return sorted(
            self.items.values(), key=lambda alarm: alarm.get("updated_at") or alarm.get("created_at") or 0,
            reverse=True,
        )

    @property
    def unread(self):
        return len(set(self.items) - self.read)


def notification_time(value):
    timestamp = parse_time(value)
    if not timestamp:
        return "时间未知"
    today = datetime.now().date()
    if timestamp.date() == today:
        return "今天 " + timestamp.strftime("%H:%M")
    if timestamp.date() == today - timedelta(days=1):
        return "昨天 " + timestamp.strftime("%H:%M")
    return timestamp.strftime("%Y-%m-%d %H:%M")


class NotificationsDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.inbox = window.notifications
        self.setWindowTitle("值班通知")
        self.resize(570, 435)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        heading = QHBoxLayout()
        heading.addWidget(label("值班通知", "section"))
        heading.addStretch()
        self.mark_read = button("全部标为已读", self.mark_all)
        heading.addWidget(self.mark_read)
        layout.addLayout(heading)
        layout.addWidget(label("打开通知可查看对应告警。已读状态用于本次 PC 会话。", "muted"))
        self.items = QListWidget()
        self.items.setAccessibleName("告警通知")
        self.items.itemActivated.connect(lambda _: self.open_alarm())
        self.items.currentItemChanged.connect(self.update_open_button)
        layout.addWidget(self.items, 1)
        self.empty = label("本次会话暂无告警通知。", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(button("关闭", self.reject))
        self.open_button = button("查看选中告警", self.open_alarm, primary=True)
        bar.addWidget(self.open_button)
        layout.addLayout(bar)
        window.session_rendered.connect(self.render)
        self.render()

    def update_open_button(self, *_):
        self.open_button.setEnabled(self.items.currentItem() is not None)

    def render(self):
        selection = self.items.currentItem()
        selected_id = selection.data(Qt.ItemDataRole.UserRole) if selection else None
        records = [alarm for alarm in self.inbox.recent() if self.window.pages.workspaces.notification_allowed(alarm)]
        signature = (records, set(self.inbox.read))
        if getattr(self, "signature", None) == signature:
            return
        self.signature = signature
        self.items.clear()
        for alarm in records:
            key = alarm["alarm_id"]
            unread = key not in self.inbox.read
            place = alarm.get("room_name") or alarm.get("device_id")
            status = STATUS.get(alarm.get("status"), "状态更新")
            risk, _ = RISK.get(alarm.get("risk_level"), RISK["UNKNOWN"])
            time = notification_time(alarm.get("updated_at") or alarm.get("created_at"))
            item = QListWidgetItem(f"{'未读' if unread else '已读'}   {risk} · {place} · {status}   {time}", self.items)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(local_time(alarm.get("updated_at") or alarm.get("created_at"), "%Y-%m-%d %H:%M:%S"))
            font = item.font()
            font.setBold(unread)
            item.setFont(font)
            item.setSizeHint(QSize(0, 40))
            if key == selected_id:
                self.items.setCurrentItem(item)
        self.items.setVisible(bool(records))
        self.empty.setVisible(not records)
        self.mark_read.setEnabled(any(alarm["alarm_id"] not in self.inbox.read for alarm in records))
        self.update_open_button()

    def mark_all(self):
        self.inbox.read.update(alarm["alarm_id"] for alarm in self.inbox.items.values()
                               if self.window.pages.workspaces.notification_allowed(alarm))
        self.window.update_notification_badge()
        self.render()

    def open_alarm(self):
        item = self.items.currentItem()
        if item is None:
            return
        alarm_id = item.data(Qt.ItemDataRole.UserRole)
        self.inbox.read.add(alarm_id)
        self.window.update_notification_badge()
        self.accept()
        self.window.select_alarm(alarm_id)
