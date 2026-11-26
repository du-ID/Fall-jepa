"""Additional workflows for a signed-in duty station."""

import csv
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout,
)

from .analytics import save_summary
from .widgets import ADMINS, RISK, STATUS, DataTable, TableCell, button, combo, label, local_time, panel
from .workspace_store import WorkspaceStore, account_key


HELP = [
    ("入门 · 连接与值班", "工作台默认连接本机 Edge 中继。需要访问机构管理服务时，可使用机构分配的 Cloud 账号登录。右上角的演示模式用于本机演练。"),
    ("告警 · 分派与交接", "看板按处置阶段展示告警。从卡片打开告警中心后，可根据角色权限和当前状态进行分派、确认、赶往现场或关闭。交接记录显示已同步的处理时间线。"),
    ("事件 · 录像回放与复核", "打开关联事件后选择加载录像，播放或暂停后可查看风险曲线和处置时间线。获得授权的护理人员与管理员可提交人工标签。"),
    ("接入 · Edge 与机构客户端", "在「设置与诊断」的「连接 Edge」内查看中继地址并复制接入令牌。使用机构 Cloud 时，管理员可在「跨端接入」中生成一次性接入码。"),
    ("报告 · 统计与导出", "处置统计支持日期和房间筛选。生成的本机报告保存汇总数值、日期范围、同步时间和制作人。可在报告中心重新查看和导出。"),
    ("排障 · 连接与视频", "打开「设置与诊断」检查身份、REST、WebSocket 与视频。发生推送中断时，先核对最近同步时间。可向机构管理员提供时间、错误码和请求追踪编号。"),
]


class Workspaces:
    def __init__(self, window):
        self.window = window
        self.store = WorkspaceStore()
        self.owner = None
        self.saved = {}
        self.storage_error = ""

    def sync(self):
        key = account_key(self.window)
        if key == self.owner:
            return
        self.owner = key
        self.saved = {}
        self.storage_error = ""
        if key:
            try:
                self.saved = self.store.load(key)
            except (ValueError, OSError):
                self.storage_error = "本机工作区记录无法读取，请联系工作站管理员。"

    def save(self, data):
        if not self.owner or self.storage_error:
            self.window.inform(self.storage_error or "请先登录，再保存工作区记录。", "error")
            return False
        try:
            self.store.save(self.owner, {**self.saved, **data})
        except OSError:
            self.window.inform("保存失败，请检查本机工作区目录的写入权限。", "error")
            return False
        self.saved.update(data)
        return True

    def make_onboarding(self, layout):
        self.onboarding, body = panel(margin=12, spacing=6)
        actions = QHBoxLayout()
        actions.addWidget(label("首次值班", "section"))
        actions.addStretch()
        for text, page in (("检查房间", "rooms"), ("处理告警", "alarms"), ("检查连接", "diagnostics")):
            actions.addWidget(button(text, lambda _, key=page: self.window.navigate(key)))
        actions.addWidget(button("收起引导", self.dismiss_onboarding))
        body.addLayout(actions)
        layout.addWidget(self.onboarding)

    def dismiss_onboarding(self):
        if self.save({"onboarding_seen": True}):
            self.onboarding.hide()

    def show_onboarding(self):
        if self.save({"onboarding_seen": False}):
            self.window.navigate("dashboard")

    def render_onboarding(self):
        self.onboarding.setVisible(bool(self.owner and not self.saved.get("onboarding_seen")))

    def make_preferences(self, layout):
        card, box = panel()
        box.addWidget(label("本机通知偏好", "section"))
        self.warning_alerts = QCheckBox("在值班通知中显示预警级别")
        self.safe_alerts = QCheckBox("在值班通知中显示其他级别")
        box.addWidget(self.warning_alerts)
        box.addWidget(self.safe_alerts)
        box.addWidget(label("高危告警始终出现在值班通知中。此设置仅影响当前工作站的通知入口。", "muted"))
        self.save_preferences = button("保存通知偏好", self.update_preferences)
        box.addWidget(self.save_preferences, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)
        card, box = panel()
        box.addWidget(label("总览布局", "section"))
        self.recent_preference = QCheckBox("在总览显示最近事件")
        box.addWidget(self.recent_preference)
        box.addWidget(label("待处置队列、房间和风险指标始终显示。", "muted"))
        self.save_layout = button("保存布局", self.update_layout)
        box.addWidget(self.save_layout, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(card)
        self.preference_owner = None

    def render_preferences(self):
        if self.preference_owner != self.owner:
            self.preference_owner = self.owner
            self.warning_alerts.setChecked(self.saved.get("warning_alerts", True))
            self.safe_alerts.setChecked(self.saved.get("safe_alerts", True))
            self.recent_preference.setChecked(self.saved.get("show_recent_events", True))
        for widget in (self.warning_alerts, self.safe_alerts, self.save_preferences, self.recent_preference, self.save_layout):
            widget.setEnabled(bool(self.owner))

    def update_preferences(self):
        if self.save({"warning_alerts": self.warning_alerts.isChecked(), "safe_alerts": self.safe_alerts.isChecked()}):
            self.window.update_notification_badge()
            self.window.inform("已保存当前工作站的通知偏好。")

    def update_layout(self):
        if self.save({"show_recent_events": self.recent_preference.isChecked()}):
            self.window.inform("已保存当前工作站的总览布局。")

    def notification_allowed(self, alarm):
        level = alarm.get("risk_level")
        if level == "CRITICAL":
            return True
        return self.saved.get("warning_alerts" if level == "WARNING" else "safe_alerts", True)

    def make_help(self, layout):
        row = QHBoxLayout()
        self.help_search = QLineEdit()
        self.help_search.setAccessibleName("搜索指南")
        self.help_search.setPlaceholderText("例如：接入、告警、录像")
        self.help_search.setClearButtonEnabled(True)
        self.help_search.textChanged.connect(self.render_help)
        row.addWidget(label("搜索指南", "muted"))
        row.addWidget(self.help_search, 1)
        row.addWidget(button("再次查看入门引导", self.show_onboarding))
        layout.addLayout(row)
        content = QHBoxLayout()
        self.help_articles = QListWidget()
        self.help_articles.setAccessibleName("值班指南目录")
        self.help_articles.currentItemChanged.connect(self.read_help)
        content.addWidget(self.help_articles, 2)
        details, body = panel()
        self.help_title = label("", "section")
        self.help_body = label("", "muted")
        self.help_body.setWordWrap(True)
        self.help_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.help_title)
        body.addWidget(self.help_body)
        body.addStretch()
        body.addWidget(button("打开设置与诊断", lambda: self.window.navigate("diagnostics")), 0, Qt.AlignmentFlag.AlignLeft)
        content.addWidget(details, 3)
        layout.addLayout(content, 1)
        self.render_help()

    def render_help(self, *_):
        text = self.help_search.text().strip().casefold()
        self.help_articles.clear()
        for title, body in HELP:
            if text in f"{title} {body}".casefold():
                article = QListWidgetItem(title, self.help_articles)
                article.setData(Qt.ItemDataRole.UserRole, body)
        if self.help_articles.count():
            self.help_articles.setCurrentRow(0)
        else:
            self.read_help(None)

    def read_help(self, item, *_):
        self.help_title.setText(item.text() if item else "没有匹配的指南")
        self.help_body.setText(item.data(Qt.ItemDataRole.UserRole) if item else "可清空搜索或改用其他关键词。")

    def make_board(self, layout):
        controls = QHBoxLayout()
        self.board_risk = combo([("", "所有风险"), ("CRITICAL", "高危"), ("WARNING", "预警"), ("SAFE", "安全")])
        self.board_risk.setAccessibleName("看板风险等级")
        self.board_risk.currentIndexChanged.connect(self.render_board)
        controls.addWidget(label("风险等级", "muted"))
        controls.addWidget(self.board_risk)
        controls.addStretch()
        controls.addWidget(button("打开告警中心", lambda: self.window.navigate("alarms")))
        layout.addLayout(controls)
        grid = QHBoxLayout()
        self.board = {}
        for status, name in STATUS.items():
            card, column = panel(margin=10)
            header = label(name, "section")
            column.addWidget(header)
            items = QListWidget()
            items.setAccessibleName(f"{name}告警")
            items.setWordWrap(True)
            items.itemActivated.connect(lambda item: self.window.select_alarm(item.data(Qt.ItemDataRole.UserRole)))
            column.addWidget(items, 1)
            action = button("查看所选", lambda _, view=items: self.window.select_alarm(view.currentItem().data(Qt.ItemDataRole.UserRole)))
            action.setEnabled(False)
            items.currentItemChanged.connect(lambda item, _, action=action: action.setEnabled(bool(item and item.data(Qt.ItemDataRole.UserRole))))
            column.addWidget(action)
            grid.addWidget(card, 1)
            self.board[status] = header, items
        layout.addLayout(grid, 1)

    def render_board(self, *_):
        risk = self.board_risk.currentData()
        alarms = [a for a in self.window.state.get("alarms", []) if not risk or a.get("risk_level") == risk]
        for status, (header, items) in self.board.items():
            records = sorted(
                (a for a in alarms if a.get("status") == status),
                key=lambda a: (a.get("risk_level") == "CRITICAL", a.get("updated_at") or a.get("created_at") or 0),
                reverse=True,
            )
            header.setText(f"{STATUS[status]}  {len(records)}")
            if tuple(records) == getattr(items, "records", None):
                continue
            items.records = tuple(records)
            current = items.currentItem()
            selected = current.data(Qt.ItemDataRole.UserRole) if current else None
            items.clear()
            for alarm in records:
                risk_name, _ = RISK.get(alarm.get("risk_level"), RISK["UNKNOWN"])
                room = alarm.get("room_name") or "未知房间"
                owner = self.window.user_name(alarm.get("handler_user_id"))
                identifier = alarm["alarm_id"]
                item = QListWidgetItem(f"{risk_name} · {room}\n{owner}", items)
                item.setData(Qt.ItemDataRole.UserRole, identifier)
                if selected == identifier:
                    items.setCurrentItem(item)
            if not records:
                empty = QListWidgetItem("暂无告警", items)
                empty.setFlags(Qt.ItemFlag.NoItemFlags)

    def make_activity(self, layout):
        row = QHBoxLayout()
        self.activity_query = QLineEdit()
        self.activity_query.setAccessibleName("搜索交接记录")
        self.activity_query.setPlaceholderText("处理人、房间、编号")
        self.activity_query.setClearButtonEnabled(True)
        self.activity_query.textChanged.connect(self.render_activity)
        row.addWidget(label("搜索", "muted"))
        row.addWidget(self.activity_query, 1)
        self.activity_kind = combo([("", "所有类型"), ("alarm", "告警处置"), ("command", "设备命令"), ("deployment", "模型任务")])
        self.activity_kind.setAccessibleName("交接记录类型")
        self.activity_kind.currentIndexChanged.connect(self.render_activity)
        row.addWidget(self.activity_kind)
        self.activity_period = combo([("all", "全部时间"), ("today", "今天")])
        self.activity_period.setAccessibleName("交接记录日期")
        self.activity_period.currentIndexChanged.connect(self.render_activity)
        row.addWidget(self.activity_period)
        self.activity_export = button("导出当前记录", self.export_activity)
        row.addWidget(self.activity_export)
        layout.addLayout(row)
        self.activity_table = DataTable(["时间", "类型", "相关人员", "动作", "对象"], "交接记录")
        self.activity_total = label("", "tableState")
        layout.addWidget(self.activity_total)
        self.activity_table.itemActivated.connect(lambda _: self.open_activity())
        layout.addWidget(self.activity_table, 1)
        layout.addWidget(self.activity_table.controls())
        self.activity_open = button("打开关联告警", self.open_activity)
        self.activity_table.itemSelectionChanged.connect(self.activity_selection)
        layout.addWidget(self.activity_open, 0, Qt.AlignmentFlag.AlignLeft)

    def activity_selection(self):
        key = self.activity_table.current_id()
        self.activity_open.setEnabled(bool(key and key[0] == "alarm"))

    def open_activity(self):
        key = self.activity_table.current_id()
        if key and key[0] == "alarm":
            self.window.select_alarm(key[1])

    def render_activity(self, *_):
        state = self.window.state
        records = []
        for alarm in state.get("alarms", []):
            identifier = alarm["alarm_id"]
            room = alarm.get("room_name") or alarm.get("device_id")
            for index, step in enumerate(alarm.get("timeline") or []):
                actor = step.get("actor_user_id") or step.get("handler_user_id")
                records.append((("alarm", identifier, index), step.get("created_at"), "告警处置",
                                self.window.user_name(actor) if actor else "系统",
                                STATUS.get(step.get("status"), "状态更新"), f"{room} · {identifier}"))
        for group, key, kind, label_text in (("commands", "command_id", "command", "设备命令"), ("deployments", "deployment_id", "deployment", "模型任务")):
            for item in state.get(group, []):
                identifier = item.get(key) or item.get("command_id")
                records.append(((kind, identifier), item.get("updated_at") or item.get("created_at"), label_text,
                                "—", item.get("status") or "已提交", str(identifier)))
        text = self.activity_query.text().strip().casefold()
        kind = self.activity_kind.currentData()
        day = datetime.now().strftime("%Y-%m-%d")
        today = self.activity_period.currentData() == "today"
        records = [r for r in records if (not kind or r[0][0] == kind) and
                   (not today or local_time(r[1], "%Y-%m-%d") == day) and
                   (not text or text in " ".join(map(str, r[2:])).casefold())]
        records.sort(key=lambda r: r[1] or 0, reverse=True)
        signature = tuple(records)
        if getattr(self, "activity_records", None) != signature:
            self.activity_records = signature
            self.activity_table.set_records([
                (identifier, (TableCell(local_time(time), time), *values))
                for identifier, time, *values in records
            ])
        self.activity_total.setText(f"{len(records)} 条交接记录" if records else "当前范围没有交接记录，可调整搜索或筛选。")
        self.activity_export.setEnabled(bool(records))
        self.activity_selection()

    def export_activity(self):
        rows = self.activity_records
        if not rows:
            return
        path, _ = QFileDialog.getSaveFileName(self.window, "导出交接记录", "Fall-JEPA-交接记录.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with Path(path).open("w", newline="", encoding="utf-8-sig") as target:
                writer = csv.writer(target)
                writer.writerow(("发生时间（本地）", "类型", "相关人员", "动作", "对象"))
                for _, time, *details in rows:
                    safe = ["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell for cell in map(str, details)]
                    writer.writerow((local_time(time, "%Y-%m-%d %H:%M:%S"), *safe))
        except OSError:
            self.window.inform("导出失败，请检查文件是否占用或目录可写。", "error")
        else:
            self.window.inform("已导出当前筛选范围的交接记录。")

    def make_reports(self, layout):
        controls = QHBoxLayout()
        controls.addWidget(button("前往处置统计生成报告", lambda: self.window.navigate("analytics"), primary=True))
        controls.addStretch()
        self.report_export = button("导出所选报告", self.export_report)
        controls.addWidget(self.report_export)
        layout.addLayout(controls)
        self.report_table = DataTable(["生成时间", "统计范围", "房间", "生成者", "事件数"], "本机报告列表")
        self.report_table.itemSelectionChanged.connect(self.select_report)
        layout.addWidget(self.report_table, 1)
        layout.addWidget(self.report_table.controls())
        self.report_details = QPlainTextEdit()
        self.report_details.setAccessibleName("报告内容预览")
        self.report_details.setReadOnly(True)
        self.report_details.setMaximumHeight(180)
        layout.addWidget(self.report_details)

    def archive_report(self):
        analytics = self.window.pages.analytics
        if not analytics.table_data:
            return
        start, end = analytics.date_range()
        rows = [list(values) for _, values in analytics.table_data]
        who = self.window.state.get("user") or {}
        report = {
            "id": str(uuid4()), "created_at": datetime.now(timezone.utc).isoformat(),
            "start": start.isoformat(), "end": end.isoformat(), "room": analytics.room.currentText(),
            "actor": who.get("display_name") or who.get("username") or "当前用户",
            "synced": local_time(self.window.state.get("diagnostics", {}).get("last_sync_at")),
            "summary": analytics.headline.text(), "rows": rows,
        }
        if self.save({"reports": [report, *self.saved.get("reports", [])]}):
            self.window.navigate("reports")
            self.report_table.select_id(report["id"])
            self.window.inform("已将此汇总保存到本机报告中心。")

    def render_reports(self):
        reports = self.saved.get("reports", [])
        if reports != getattr(self, "report_records", None):
            self.report_records = reports
            self.report_table.set_records([
                (r["id"], (
                    TableCell(local_time(r["created_at"]), r["created_at"]),
                    f"{r['start']} 至 {r['end']}", r["room"], r["actor"], sum(row[1] for row in r["rows"]),
                )) for r in reports
            ])
        self.select_report()

    def selected_report(self):
        identifier = self.report_table.current_id()
        return next((r for r in self.saved.get("reports", []) if r["id"] == identifier), None)

    def select_report(self):
        r = self.selected_report()
        self.report_export.setEnabled(r is not None)
        if r:
            summary = f"{r['summary']}\n生成者：{r['actor']}   源数据同步：{r['synced']}\n"
            self.report_details.setPlainText(summary + "\n".join(f"{room}：{events} 起事件，{critical} 起高危" for room, events, _, critical, _ in r["rows"]))
        else:
            self.report_details.setPlainText("从上方选择报告查看内容。" if self.report_table.rowCount() else "当前账号在本机暂无报告，可从处置统计生成。")

    def export_report(self):
        r = self.selected_report()
        if r:
            save_summary(self.window, r["start"], r["end"], r["rows"])


class SearchDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("搜索工作台")
        self.resize(720, 475)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.addWidget(label("搜索工作台", "section"))
        controls = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setAccessibleName("搜索关键词")
        self.field.setPlaceholderText("输入房间、对象、事件、设备或编号")
        self.field.setClearButtonEnabled(True)
        self.field.textChanged.connect(self.find_records)
        self.field.returnPressed.connect(self.open_current)
        controls.addWidget(self.field, 1)
        self.types = combo([("", "全部类型"), ("alarms", "告警"), ("events", "事件"), ("devices", "设备"), ("residents", "住户")])
        self.types.setAccessibleName("搜索结果类型")
        self.types.currentIndexChanged.connect(self.find_records)
        controls.addWidget(self.types)
        layout.addLayout(controls)
        self.status = label("", "muted")
        layout.addWidget(self.status)
        self.results = DataTable(["类型", "名称或位置", "编号"], "工作台搜索结果")
        self.results.itemActivated.connect(lambda _: self.open_current())
        self.results.itemSelectionChanged.connect(lambda: self.open_button.setEnabled(self.results.current_id() is not None))
        layout.addWidget(self.results, 1)
        layout.addWidget(self.results.controls())
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("关闭", self.reject))
        self.open_button = button("打开所选结果", self.open_current, primary=True)
        actions.addWidget(self.open_button)
        layout.addLayout(actions)
        self.find_records()
        self.field.setFocus()

    def find_records(self, *_):
        query = self.field.text().strip().casefold()
        domain = self.types.currentData()
        records = []
        if query:
            for group, identifier, display in (("alarms", "alarm_id", "告警"), ("events", "event_id", "事件"),
                                                ("devices", "device_id", "设备"), ("residents", "resident_id", "住户")):
                if domain and group != domain:
                    continue
                for record in self.window.state.get(group, []):
                    name = " / ".join(str(record[key]) for key in ("room_name", "resident_name", "name") if record.get(key))
                    record_id = record[identifier]
                    if query in f"{name} {record_id}".casefold():
                        records.append(((group, record_id), (display, name or record.get("device_id"), record_id)))
        self.results.set_records(records)
        self.status.setText(f"找到 {len(records)} 条" if records else ("没有匹配结果，可修改关键词或选择全部类型。" if query else "请输入关键词搜索当前账号已同步的数据。"))
        self.open_button.setEnabled(self.results.current_id() is not None)

    def open_current(self):
        key = self.results.current_id()
        if not key and self.results.rowCount() == 1:
            self.results.selectRow(0)
            key = self.results.current_id()
        if not key:
            return
        group, identifier = key
        self.accept()
        if group == "alarms":
            self.window.select_alarm(identifier)
        elif group == "events":
            self.window.navigate("history")
            self.window.open_event(identifier)
        elif group == "devices":
            self.window.navigate("devices")
            self.window.pages.tables["devices"].select_id(identifier)
            self.window.device_details()
        else:
            self.window.navigate("people")
            self.window.pages.people_search.clear()
            self.window.pages.tables["residents"].select_id(identifier)
