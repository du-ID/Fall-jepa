"""Per-instance overview and active model inventory, backed by the Edge service."""

from datetime import datetime, timedelta
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .runtime import resolve_model_dir
from .ui_monitor import Preview, SOURCES
from .ui_records import CLIPS, fill, table, time_label
from .ui_theme import keep_short, label, panel, primary, set_tone
from .ui_tools import CLOUD_STATE, RELAY_STATE


SOURCE_LABEL = {
    "idle": "未启动", "connecting": "连接中", "streaming": "采集中", "eof": "回放结束",
    "source_error": "视频源不可用", "invalid_source": "地址无效", "reconnecting": "断流重连", "stopping": "正在停止",
}
INFERENCE_LABEL = {
    "idle": "待机", "loading": "加载中", "ready": "运行中", "warming": "收集观测",
    "waiting": "等待画面", "retrying": "恢复中", "error": "推理异常",
}


class OverviewPage(QWidget):
    def __init__(self, service, navigate, open_event, guide, edit_room):
        super().__init__()
        self.service = service
        self.open_event = open_event
        self.events = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        strip = QHBoxLayout()
        self.metrics = {}
        for key, name in (("source", "视频输入"), ("inference", "推理状态"), ("risk", "事件风险"),
                          ("today", "今日事件"), ("pending", "MQTT 待发")):
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(label(name, "muted"))
            value = label("—", "metric" if key in {"risk", "today", "pending"} else "section")
            value.setAccessibleName(name)
            value.setMinimumHeight(34)
            column.addWidget(value)
            strip.addLayout(column, 1)
            self.metrics[key] = value
        layout.addLayout(strip)

        main = QHBoxLayout()
        main.setSpacing(12)
        video, preview = panel()
        row = QHBoxLayout()
        row.addWidget(label("本地画面", "section"))
        row.addStretch()
        self.source_name = label("", "muted")
        row.addWidget(self.source_name)
        preview.addLayout(row)
        self.preview = Preview()
        self.preview.setMinimumSize(220, 110)
        preview.addWidget(self.preview, 1)
        main.addWidget(video, 3)
        summary, status = panel()
        room_header = QHBoxLayout()
        room_header.addWidget(label("本机监护", "section"))
        room_header.addStretch()
        edit = QPushButton("编辑资料", objectName="flat")
        edit.clicked.connect(edit_room)
        room_header.addWidget(edit)
        status.addLayout(room_header)
        self.room_label = label()
        status.addWidget(self.room_label)
        self.person = label("", "muted")
        status.addWidget(self.person)
        status.addWidget(label("运行状态", "section"))
        self.status = label("", "muted", True)
        status.addWidget(self.status)
        self.reason = label("", "hint", True)
        self.reason.setMaximumHeight(50)
        status.addWidget(self.reason)
        status.addStretch()
        self.guide = QPushButton("首次使用导览")
        self.guide.clicked.connect(guide)
        self.guide.hide()
        status.addWidget(self.guide)
        self.open_monitor = primary("选择视频源")
        self.open_monitor.clicked.connect(lambda: navigate("monitor"))
        status.addWidget(self.open_monitor)
        main.addWidget(summary, 2)
        layout.addLayout(main, 1)
        recent, records = panel()
        recent_header = QHBoxLayout()
        recent_header.addWidget(label("最近事件", "section"))
        recent_header.addStretch()
        all_events = QPushButton("查看全部", objectName="flat")
        all_events.clicked.connect(lambda: navigate("events"))
        recent_header.addWidget(all_events)
        records.addLayout(recent_header)
        self.empty = label("暂无本地事件", "muted", True)
        records.addWidget(self.empty)
        links = QHBoxLayout()
        self.links = []
        for index in range(3):
            link = QPushButton()
            link.clicked.connect(lambda _checked=False, i=index: self.open_event(self.events[i]["event_id"]))
            link.hide()
            links.addWidget(link, 1)
            self.links.append(link)
        records.addLayout(links)
        layout.addWidget(recent)

    def show_guide(self):
        self.guide.show()

    def refresh(self):
        room = self.service.settings.room
        width = max(175, self.status.width() - 5)
        keep_short(self.room_label, room.get("name") or "尚未填写房间资料", width)
        keep_short(self.person, f"{room.get('person', '—')}    ·    护理员  {room.get('caregiver') or '未设置'}", width)
        self.person.setVisible(bool(room))
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            today = self.service.store.daily_summary(round(start.timestamp() * 1000),
                                                     round((start + timedelta(days=1)).timestamp() * 1000))
            self.events = self.service.store.recent(3)
        except sqlite3.Error:
            self.events = []
            self.empty.setText("本地事件读取失败，请检查数据目录。")
            self.metrics["today"].setText("—")
        else:
            self.empty.setText("暂无本地事件")
            self.metrics["today"].setText(str(sum(row["events"] for row in today)))
        self.empty.setVisible(not self.events)
        for index, link in enumerate(self.links):
            link.setVisible(index < len(self.events))
            if index < len(self.events):
                event = self.events[index]
                link.setText(f"{time_label(event['created_at'])[5:]}   ·   {event['risk']:.1%}")
                link.setToolTip(f"{event['event_id']}  ·  {CLIPS.get(event['clip_status'], '—')}")

    def display(self, state):
        source = state["source"]
        live = source == "streaming"
        values = self.metrics
        values["source"].setText(SOURCE_LABEL[source])
        values["inference"].setText(INFERENCE_LABEL[state["inference"]])
        risk = state["risk"] if live else None
        values["risk"].setText(f"{risk.score:.1%}" if risk else "—")
        set_tone(values["risk"], risk.level if risk else "")
        values["pending"].setText(str(state["pending"]))
        relay = RELAY_STATE.get(state["relay"], "未知")
        mqtt = CLOUD_STATE.get(state["cloud"], "未知")
        self.source_name.setText(SOURCES[self.service.settings.source.type])
        self.open_monitor.setText("查看实时监控" if live else "选择视频源")
        self.status.setText(f"PC 中继  {relay}     MQTT  {mqtt}\n"
                            f"CPU  {state['cpu']:.0%}     内存  {state['memory']:.0%}\n"
                            f"模型  {state['model']}")
        notice = state["error"] or state.get("reason_zh") or SOURCE_LABEL[source]
        keep_short(self.reason, notice, max(180, self.reason.width() - 6))
        set_tone(self.reason, "CRITICAL" if state["error"] else state.get("business_level") or "")
        self.preview.message = SOURCE_LABEL[source]
        self.preview.caption = "请在实时监控页启动视频源"
        self.preview.show_frame(state["frame"] if live else None, state["prediction"], source=source,
                                inference=state["inference"], generation=state["source_generation"],
                                now=state["source_now"], display_state=state["display_state"],
                                overlay_enabled=self.service.settings.values["vision_enabled"])


class ModelPage(QWidget):
    def __init__(self, service):
        super().__init__()
        self.service = service
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        model, body = panel()
        body.addWidget(label("Fall-JEPA   /   F42", "section"))
        self.info = label("", "muted", True)
        body.addWidget(self.info)
        body.addWidget(label("实时推理使用 F42 clip 与 SSDLite 人体检测。预测窗口 1 秒，输出未来 8 个位置。", "muted", True))
        layout.addWidget(model)
        self.listing = table(["本机模型版本", "状态"])
        self.listing.setAccessibleName("节点可用模型版本")
        layout.addWidget(self.listing, 1)
        reload_button = QPushButton("刷新版本")
        reload_button.clicked.connect(self.refresh)
        layout.addWidget(reload_button, 0, Qt.AlignmentFlag.AlignLeft)

    def refresh(self):
        current = self.service.get_state()["model"]
        base = self.service.model_updates.base[1]
        available = {current, base}
        for directory in self.service.model_updates.root.glob("*"):
            if not directory.is_dir() or directory.name.startswith("staging-"):
                continue
            try:
                resolve_model_dir(directory)
            except FileNotFoundError:
                continue
            available.add(directory.name)
        risk = self.service.settings.risk
        self.info.setText(f"当前版本  {current}    ·    CPU 推理\n事件警戒阈值  {risk.warning:.1%}    ·    严重风险阈值  {risk.critical:.1%}")
        fill(self.listing, [(name, "当前版本" if name == current else "本地留存") for name in sorted(available)])
