"""Operator views for monitoring, triage, history and administration."""

from datetime import datetime

from PySide6.QtCore import QDateTime, QSignalBlocker, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QValueAxis
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)

from . import theme
from .analytics import Analytics
from .enrollment import EnrollmentPage
from .media import SnapshotFeed, SnapshotSurface, VideoPanel
from .workspace import Workspaces
from .widgets import (
    ADMINS, DEVICE, OPERATORS, RESULT, RISK, ROLE, STATUS, DataTable, TableCell,
    button, combo, label, lead_time, local_time, panel, parse_time, pct, risk_badge,
)


def priority(record):
    return {"CRITICAL": 0, "WARNING": 1, "SAFE": 2}.get(record.get("risk_level"), 3)


def today(record):
    time = parse_time(record.get("created_at"))
    return bool(time and time.date() == datetime.now().date())


def active(record):
    return record.get("status") != "RESOLVED"


def task_status(record):
    value = record.get("status") or record.get("result")
    return {"PENDING": "已受理", "SUCCESS": "成功", "SUCCEEDED": "成功", "FAILED": "失败",
            "TIMEOUT": "超时", "ROLLED_BACK": "已回滚"}.get(value, value)


SESSION_STATUS = {"REQUESTED": "已申请", "CONNECTING": "连接中", "ACTIVE": "观看中",
                  "ENDED": "已结束", "FAILED": "失败", "TIMEOUT": "超时"}


class Pages:
    def __init__(self, window):
        self.window = window
        self.views = {}
        self.tables = {}
        self.table_status = {}
        self.filters = {}
        self.filter_reset = {}
        self.selected_alarm = None
        self.audit_rows = []
        self.audit_total = 0
        self.app_release_rows = []
        self.app_release_total = 0
        self.device_sessions = []
        self.device_session_device = None
        self.family_rows = []
        self.family_total = 0
        self.family_requested = False
        self.coverage_rows = []
        self.coverage_total = 0
        self.command_rows = []
        self.push_requested = False
        self.dashboard_signature = None
        self.table_signatures = {}
        self.rooms_signatures = {}
        self.room_feeds = {}
        self.room_details = {}
        self.workspaces = Workspaces(window)

    def add(self, key, title, caption):
        widget = QWidget(objectName="workspace")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)
        heading = label(title, "title")
        heading.setAccessibleName(title)
        layout.addWidget(heading)
        if caption:
            explanation = label(caption, "muted")
            explanation.setWordWrap(True)
            layout.addWidget(explanation)
        self.views[key] = widget
        return layout

    def create(self):
        self.make_dashboard()
        self.make_rooms("rooms", "多画面", "按房间查看通道风险。选择任一房间进入视频查看。")
        self.make_live()
        self.make_alarms()
        self.make_history()
        self.make_devices()
        self.make_people()
        enrollment_layout = self.add("enrollment", "跨端接入", "管理移动端与 Edge 的机构接入。")
        self.enrollment = EnrollmentPage(self.window)
        enrollment_layout.addWidget(self.enrollment, 1)
        self.make_models()
        self.make_alarm_rules()
        self.make_audit()
        self.make_app_releases()
        self.make_device_trends()
        self.make_install_coverage()
        self.make_device_commands()
        self.make_push_center()
        self.make_analytics()
        self.workspaces.make_reports(self.add("reports", "报告中心", "查看并导出当前账号在本机归档的处置汇总。"))
        self.workspaces.make_board(self.add("board", "处置看板", "按阶段查看当前告警，打开条目后按权限继续处理。"))
        self.workspaces.make_activity(self.add("activity", "交接记录", "按时间查看已同步告警的处置步骤，以及本次会话的命令与部署回执。"))
        self.workspaces.make_help(self.add("help", "帮助中心", "按任务查找操作与排障指南。"))
        self.make_diagnostics()
        return self.views

    def make_dashboard(self):
        page = self.add("dashboard", "值班总览", "")
        self.shift_summary = label("登录后查看当前值班情况。", "muted")
        self.shift_summary.setWordWrap(True)
        page.addWidget(self.shift_summary)
        self.dashboard_connect = button("连接数据来源", self.window.show_login, primary=True)
        page.addWidget(self.dashboard_connect, 0, Qt.AlignmentFlag.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget(objectName="workspace")
        scroll.setWidget(content)
        page.addWidget(scroll, 1)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 4)
        layout.setSpacing(14)
        self.workspaces.make_onboarding(layout)
        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.metrics = {}
        for key, name, detail in (
            ("active", "活跃告警", "尚未关闭"),
            ("online", "在线设备", "在线 / 已接入"),
            ("warning", "今日预警", "自本地时间 00:00"),
            ("critical", "今日高危", "自本地时间 00:00"),
            ("residents", "监护对象", "当前账号范围"),
        ):
            card, content = panel(margin=14, spacing=3)
            content.addWidget(label(name, "muted"))
            value = label("—", "metric")
            if key == "critical":
                value.setStyleSheet(f"color: {theme.RED};")
            content.addWidget(value)
            content.addWidget(label(detail, "muted"))
            self.metrics[key] = value
            metrics.addWidget(card, 1)
        layout.addLayout(metrics)
        grid = QHBoxLayout()
        grid.setSpacing(14)
        queue, queue_layout = panel()
        heading = QHBoxLayout()
        heading.addWidget(label("待处置队列", "section"))
        heading.addStretch()
        heading.addWidget(button("告警中心", lambda: self.window.navigate("alarms"), primary=True))
        queue_layout.addLayout(heading)
        self.queue = QVBoxLayout()
        self.queue.setSpacing(8)
        queue_layout.addLayout(self.queue)
        self.recent_panel = QWidget()
        recent_body = QVBoxLayout(self.recent_panel)
        recent_body.setContentsMargins(0, 4, 0, 0)
        recent_heading = QHBoxLayout()
        recent_heading.addWidget(label("最近事件", "section"))
        recent_heading.addStretch()
        recent_heading.addWidget(button("事件历史", lambda: self.window.navigate("history")))
        recent_body.addLayout(recent_heading)
        self.recent_events = QVBoxLayout()
        self.recent_events.setSpacing(2)
        recent_body.addLayout(self.recent_events)
        queue_layout.addWidget(self.recent_panel)
        queue_layout.addStretch()
        grid.addWidget(queue, 6)
        overview, overview_layout = panel()
        room_heading = QHBoxLayout()
        room_heading.addWidget(label("房间状态", "section"))
        room_heading.addStretch()
        room_heading.addWidget(button("查看多画面", lambda: self.window.navigate("rooms")))
        overview_layout.addLayout(room_heading)
        self.overview = QGridLayout()
        self.overview.setSpacing(8)
        overview_layout.addLayout(self.overview)
        self.lead = label("平均提前预警  —", "muted")
        overview_layout.addWidget(self.lead)
        overview_layout.addStretch()
        grid.addWidget(overview, 5)
        layout.addLayout(grid, 1)

    def make_rooms(self, key, title, caption):
        layout = self.add(key, title, caption)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget(objectName="workspace")
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        grid.setSpacing(12)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        setattr(self, key + "_grid", grid)

    def make_live(self):
        layout = self.add("live", "实时监控", "选择已上线的通道查看实时画面。")
        controls = QHBoxLayout()
        controls.addWidget(label("监控通道", "muted"))
        self.live_channels = combo([])
        self.live_channels.setAccessibleName("监控通道")
        self.live_channels.currentIndexChanged.connect(self.window.stop_live_media)
        controls.addWidget(self.live_channels, 1)
        self.live_open = button("打开视频", self.window.request_live, primary=True)
        controls.addWidget(self.live_open)
        controls.addWidget(button("结束视频", self.window.stop_live_media))
        layout.addLayout(controls)
        self.live_media = VideoPanel("选择在线通道后打开视频。")
        layout.addWidget(self.live_media.widget, 1)

    def controls(self, layout, key, items, action_text, action):
        search_bar = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText("房间、监护对象或编号")
        search.setAccessibleName("搜索房间、对象或编号")
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self.render)
        search_label = label("搜索", "muted")
        search_label.setBuddy(search)
        search_bar.addWidget(search_label)
        search_bar.addWidget(search, 2)
        search_bar.addStretch(1)
        action_button = button(action_text, action, primary=True)
        search_bar.addWidget(action_button)
        layout.addLayout(search_bar)
        bar = QHBoxLayout()
        filters = []
        for title, values in items:
            field = combo(values)
            field.setAccessibleName(title)
            field_label = label(title, "muted")
            field_label.setBuddy(field)
            field.currentIndexChanged.connect(self.render)
            bar.addWidget(field_label)
            bar.addWidget(field)
            filters.append(field)
        reset = button("重置筛选", lambda: self.clear_filters(key))
        reset.setEnabled(False)
        self.filter_reset[key] = reset
        bar.addStretch()
        bar.addWidget(reset)
        layout.addLayout(bar)
        self.filters[key] = (search, *filters)
        return action_button

    def clear_filters(self, key):
        search, *selectors = self.filters[key]
        with QSignalBlocker(search):
            search.clear()
        for field in selectors:
            with QSignalBlocker(field):
                field.setCurrentIndex(0)
        self.render()

    def make_alarms(self):
        layout = self.add("alarms", "告警中心", "按风险、处置阶段和房间筛选，查看接手人员与关联事件。")
        layout.addWidget(button("打开处置看板", lambda: self.window.navigate("board")), 0, Qt.AlignmentFlag.AlignRight)
        self.controls(
            layout, "alarms", [
                ("告警状态", [("active", "所有活跃"), ("", "全部状态"), *STATUS.items()]),
                ("风险等级", [("", "所有风险"), *[(key, RISK[key][0]) for key in ("WARNING", "CRITICAL", "SAFE")]]),
            ], "刷新", self.window.refresh,
        )
        split = QHBoxLayout()
        table = self.make_table("alarms", ["房间 / 对象", "风险", "处置阶段", "处理人", "发生时间"], "告警")
        for index, width in enumerate((123, 72, 85, 82, 116)):
            table.setColumnWidth(index, width)
        table.itemSelectionChanged.connect(self.render_alarm_preview)
        table.itemActivated.connect(lambda _: self.window.open_alarm_event())
        table_column = QVBoxLayout()
        table_column.addWidget(self.table_status["alarms"])
        table_column.addWidget(table, 1)
        table_column.addWidget(table.controls())
        split.addLayout(table_column, 7)
        preview, box = panel()
        preview.setMinimumWidth(268)
        self.alarm_preview = box
        split.addWidget(preview, 4)
        layout.addLayout(split, 1)

    def make_history(self):
        layout = self.add("history", "事件历史", "搜索模型事件，打开详情查看证据、风险曲线与人工反馈。")
        self.history_details = self.controls(
            layout, "history", [
                ("人工标签", [("", "所有标签"), *RESULT.items()]),
                ("风险等级", [("", "所有风险"), *[(key, RISK[key][0]) for key in ("WARNING", "CRITICAL", "SAFE")]]),
                ("事件时段", [("", "全部时段"), ("today", "今日")]),
            ], "打开事件详情", self.window.open_history_event,
        )
        table = self.add_table(
            layout, "history", ["房间 / 对象", "风险", "人工标签", "录像", "发生时间"],
            self.window.open_history_event, 1,
        )
        table.itemSelectionChanged.connect(self.update_history_action)

    def update_history_action(self):
        self.history_details.setEnabled(self.tables["history"].current_id() is not None)

    def make_table(self, key, headers, name):
        table = DataTable(headers, f"{name}列表")
        status = label("", "tableState")
        status.setWordWrap(True)
        self.tables[key] = table
        self.table_status[key] = status
        return table

    def add_table(self, layout, key, headers, callback=None, stretch=0):
        name = {
            "history": "事件", "devices": "设备", "commands": "命令回执", "residents": "监护对象",
            "users": "成员", "models": "模型版本", "deployments": "部署任务", "analytics": "房间统计",
            "alarm_rules": "告警规则", "audit": "审计日志", "app_releases": "App 版本",
            "family_accounts": "家属账户", "install_versions": "版本分布", "device_commands": "设备命令",
            "device_sessions": "预览会话",
        }[key]
        table = self.make_table(key, headers, name)
        if callback:
            table.itemActivated.connect(lambda _: callback())
        layout.addWidget(self.table_status[key])
        layout.addWidget(table, stretch)
        layout.addWidget(table.controls())
        return table

    def make_devices(self):
        layout = self.add("devices", "设备管理", "查看 Edge 状态、版本与最后心跳，发送命令后可查看设备回执。")
        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(button("刷新", self.window.refresh))
        self.device_ping = button("连通测试", self.window.device_ping)
        bar.addWidget(self.device_ping)
        self.device_edit = button("调整设备配置", self.window.device_config, primary=True)
        bar.addWidget(self.device_edit)
        layout.addLayout(bar)
        channel_row = QHBoxLayout()
        channel_row.addWidget(label("监控通道", "muted"))
        self.device_channel = combo([])
        self.device_channel.setAccessibleName("设备监控通道")
        self.device_channel.currentIndexChanged.connect(self.update_device_channel_action)
        channel_row.addWidget(self.device_channel, 1)
        self.device_channel_open = button("查看视频", self.open_device_channel)
        self.device_channel_open.setEnabled(False)
        channel_row.addWidget(self.device_channel_open)
        layout.addLayout(channel_row)
        table = self.add_table(
            layout, "devices", ["设备名称", "状态", "通道", "模型版本", "最后心跳"],
            self.window.device_details, 3,
        )
        table.itemSelectionChanged.connect(self.update_device_action)
        live_bar = QHBoxLayout()
        live_bar.addWidget(label("近期预览", "section"))
        live_bar.addStretch()
        live_bar.addWidget(button("刷新近期预览", self.window.load_device_live_sessions))
        layout.addLayout(live_bar)
        sessions = self.add_table(
            layout, "device_sessions", ["通道", "状态", "录像", "开始时间"], stretch=1,
        )
        sessions.itemActivated.connect(self.open_device_session_recording)
        layout.addWidget(label("近期命令回执", "section"))
        self.add_table(layout, "commands", ["设备", "命令", "状态", "任务编号"], stretch=2)

    def update_device_action(self):
        device = self.window.record("devices", self.tables["devices"].current_id())
        selected = self.window.role in ADMINS and device is not None
        if selected and self.window.relay_mode:
            selected = device.get("device_status") != "OFFLINE"
        self.device_edit.setEnabled(selected)
        self.device_ping.setEnabled(selected)
        self.render_device_channels(device)

    def render_device_channels(self, device):
        cameras = (device or {}).get("cameras") or []
        previous = self.device_channel.currentData()
        with QSignalBlocker(self.device_channel):
            self.device_channel.clear()
            for camera in cameras:
                name = camera.get("room_name") or camera.get("name") or camera.get("camera_id")
                self.device_channel.addItem(name, camera.get("camera_id"))
            index = next(
                (i for i in range(self.device_channel.count())
                 if self.device_channel.itemData(i) == previous), -1,
            )
            if index >= 0:
                self.device_channel.setCurrentIndex(index)
        self.device_channel.setEnabled(bool(cameras))
        self.update_device_channel_action()

    def current_device_camera(self, device):
        camera_id = self.device_channel.currentData()
        return next(
            (camera for camera in (device or {}).get("cameras") or []
             if camera.get("camera_id") == camera_id), None,
        )

    def update_device_channel_action(self, *_):
        device = self.window.record("devices", self.tables["devices"].current_id())
        camera = self.current_device_camera(device)
        self.device_channel_open.setEnabled(
            camera is not None and self.video_channel_ready(device, camera)
        )

    def open_device_channel(self):
        device = self.window.record("devices", self.tables["devices"].current_id())
        camera = self.current_device_camera(device)
        if device is None or camera is None:
            self.window.inform("请选择设备与监控通道。")
            return
        self.window.open_live(device, camera)

    def render_device_sessions(self):
        device = self.device_session_device
        labels = {}
        if device:
            for camera in device.get("cameras") or []:
                labels[camera.get("camera_id")] = (
                    camera.get("room_name") or camera.get("name") or camera.get("camera_id")
                )
        self.render_rows("device_sessions", [
            (item.get("session_id"), (
                labels.get(item.get("camera_id")) or item.get("camera_id") or "—",
                SESSION_STATUS.get(item.get("status"), item.get("status")),
                "可回看" if item.get("recording_url") else "—",
                TableCell(local_time(item.get("created_at")), item.get("created_at")),
            ))
            for item in self.device_sessions
        ])

    def open_device_session_recording(self, *_):
        session_id = self.tables["device_sessions"].current_id()
        item = next(
            (row for row in self.device_sessions if row.get("session_id") == session_id), None,
        )
        url = (item or {}).get("recording_url")
        if not url:
            self.window.inform("该预览会话没有可回看的录像。")
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))

    def make_people(self):
        layout = self.add("people", "人员与住户", "查看当前会话可访问的监护对象与团队成员。")
        search_row = QHBoxLayout()
        search_label = label("搜索人员", "muted")
        self.people_search = QLineEdit()
        self.people_search.setAccessibleName("按姓名、账号、房间或编号搜索人员")
        self.people_search.setPlaceholderText("姓名、账号、房间或编号")
        self.people_search.setClearButtonEnabled(True)
        self.people_search.textChanged.connect(self.render)
        search_label.setBuddy(self.people_search)
        search_row.addWidget(search_label)
        search_row.addWidget(self.people_search, 1)
        search_row.addWidget(label("团队角色", "muted"))
        self.people_role = combo([("", "全部角色"), *ROLE.items()])
        self.people_role.setAccessibleName("按团队角色筛选")
        self.people_role.currentIndexChanged.connect(self.render)
        search_row.addWidget(self.people_role)
        layout.addLayout(search_row)
        group = QHBoxLayout()
        residents, resident_box = panel()
        resident_box.addWidget(label("监护对象", "section"))
        self.add_table(resident_box, "residents", ["对象", "房间", "编号"], stretch=1)
        group.addWidget(residents, 1)
        users, users_box = panel()
        users_box.addWidget(label("团队成员", "section"))
        self.add_table(users_box, "users", ["成员", "角色", "编号"], stretch=1)
        group.addWidget(users, 1)
        layout.addLayout(group, 1)
        family_bar = QHBoxLayout()
        family_bar.addWidget(label("家属账户", "muted"))
        family_bar.addStretch()
        self.family_new = button("新建家属账号", self.window.new_family_account, primary=True)
        self.family_revoke = button("解绑所选", self.window.revoke_family_binding)
        self.family_revoke.setEnabled(False)
        family_bar.addWidget(self.family_new)
        family_bar.addWidget(self.family_revoke)
        layout.addLayout(family_bar)
        self.family_note = label("正在加载家属账户…", "muted")
        layout.addWidget(self.family_note)
        table = self.add_table(
            layout, "family_accounts", ["家属", "账号", "绑定住户", "关系", "状态"], stretch=1,
        )
        table.itemSelectionChanged.connect(self.update_family_actions)

    def render_family_accounts(self):
        out = []
        for acc in self.family_rows:
            bindings = acc.get("bindings") or []
            if bindings:
                for b in bindings:
                    status = b.get("status")
                    out.append((b.get("relationship_id"), (
                        acc.get("display_name") or acc.get("username"),
                        acc.get("username"),
                        b.get("resident_name") or b.get("resident_id"),
                        b.get("relation"),
                        "已绑定" if status == "ACTIVE" else ("已解绑" if status == "REVOKED" else status),
                    )))
            else:
                out.append((acc.get("user_id"), (
                    acc.get("display_name") or acc.get("username"),
                    acc.get("username"), "—", "—", "未绑定",
                )))
        self.render_rows("family_accounts", out, total=self.family_total)
        self.family_note.setText(
            f"共 {len(self.family_rows)} 个家属账户。" if self.family_rows else "暂无家属账户。"
        )

    def update_family_actions(self):
        selected = self.tables["family_accounts"].current_id()
        allowed = bool(selected) and self.window.role in ADMINS and not self.window.relay_mode
        self.family_revoke.setEnabled(allowed)

    def make_models(self):
        layout = self.add("models", "AI 模型管理", "查看模型版本、指标与部署结果。")
        self.model_note = label("本机中继显示 Edge 上报的模型版本。远程模型部署需连接机构 Cloud。", "muted")
        layout.addWidget(self.model_note)
        bar = QHBoxLayout()
        bar.addStretch()
        self.model_details = button("模型指标", self.window.model_details)
        bar.addWidget(self.model_details)
        self.model_rollback = button("回滚所选版本", lambda: self.window.model_action("rollback"))
        self.model_deploy = button("部署所选版本", lambda: self.window.model_action("deploy"), primary=True)
        bar.addWidget(self.model_rollback)
        bar.addWidget(self.model_deploy)
        layout.addLayout(bar)
        table = self.add_table(
            layout, "models", ["模型", "版本", "阶段", "数据集", "部署设备数"],
            self.window.model_details, 1,
        )
        table.itemSelectionChanged.connect(self.update_model_actions)
        layout.addWidget(label("近期部署任务", "section"))
        self.add_table(layout, "deployments", ["任务", "模型", "设备", "结果"], stretch=1)

    def update_model_actions(self):
        selected = self.tables["models"].current_id() is not None
        allowed = selected and self.window.role in ADMINS and not self.window.relay_mode
        self.model_details.setEnabled(selected)
        self.model_deploy.setEnabled(allowed)
        self.model_rollback.setEnabled(allowed)
        self.model_note.setVisible(self.window.relay_mode)

    def make_alarm_rules(self):
        layout = self.add("alarm_rules", "告警规则", "维护触发等级、最小风险、冷却与升级策略；停用后该规则不再产生新告警。")
        bar = QHBoxLayout()
        bar.addStretch()
        self.rule_new = button("新建规则", self.window.new_alarm_rule, primary=True)
        self.rule_edit = button("编辑所选", self.window.edit_alarm_rule)
        self.rule_toggle = button("启用 / 停用", self.window.toggle_alarm_rule)
        self.rule_edit.setEnabled(False)
        self.rule_toggle.setEnabled(False)
        for widget in (self.rule_new, self.rule_edit, self.rule_toggle):
            bar.addWidget(widget)
        layout.addLayout(bar)
        table = self.add_table(
            layout, "alarm_rules",
            ["名称", "触发等级", "最小风险", "冷却(秒)", "持续(秒)", "升级(秒)", "状态"], stretch=1,
        )
        table.itemSelectionChanged.connect(self.update_rule_actions)

    def update_rule_actions(self):
        selected = self.tables["alarm_rules"].current_id() is not None
        allowed = selected and self.window.role in ADMINS and not self.window.relay_mode
        self.rule_edit.setEnabled(allowed)
        self.rule_toggle.setEnabled(allowed)

    def make_audit(self):
        layout = self.add("audit", "审计日志", "查看本机构的操作留痕（登录、处置、配置变更与拒绝访问）；查看动作本身也会被记录。")
        bar = QHBoxLayout()
        bar.addWidget(label("结果", "muted"))
        self.audit_result = combo([("", "全部"), ("SUCCESS", "成功"), ("DENIED", "拒绝")])
        bar.addWidget(self.audit_result)
        bar.addWidget(button("加载最近 100 条", self.window.load_audit_logs, primary=True))
        bar.addStretch()
        layout.addLayout(bar)
        self.audit_note = label("尚未加载。", "muted")
        layout.addWidget(self.audit_note)
        self.add_table(layout, "audit", ["时间", "操作", "结果", "操作人", "资源", "来源"], stretch=1)

    def render_audit(self):
        status = {"SUCCESS": "成功", "DENIED": "拒绝"}
        self.render_rows("audit", [
            (row["audit_id"], (
                TableCell(local_time(row.get("occurred_at")), row.get("occurred_at")),
                row.get("action"),
                status.get(row.get("result"), row.get("result")),
                row.get("actor_user_id") or "—",
                f"{row.get('resource_type') or '—'} {row.get('resource_id') or ''}".strip(),
                row.get("client_type") or row.get("client_ip") or "—",
            ))
            for row in self.audit_rows
        ], total=self.audit_total)
        self.audit_note.setText(
            f"共 {self.audit_total} 条，显示最近 {len(self.audit_rows)} 条。" if self.audit_rows else "尚未加载。"
        )

    def make_app_releases(self):
        layout = self.add("app_releases", "App 版本", "注册、发布与下线移动端版本；发布后客户端启动时自动检查更新。注册与发布仅系统管理员可操作。")
        bar = QHBoxLayout()
        self.release_register = button("注册版本", self.window.register_app_release, primary=True)
        self.release_publish = button("发布", self.window.publish_app_release)
        self.release_withdraw = button("下线", self.window.withdraw_app_release)
        self.release_remind = button("提醒更新", self.window.remind_app_release)
        self.release_load = button("刷新", self.window.load_app_releases)
        for widget in (self.release_register, self.release_publish, self.release_withdraw,
                       self.release_remind, self.release_load):
            bar.addWidget(widget)
        bar.addStretch()
        layout.addLayout(bar)
        self.app_release_note = label("尚未加载。点击「刷新」查看已登记版本。", "muted")
        layout.addWidget(self.app_release_note)
        table = self.add_table(
            layout, "app_releases",
            ["版本", "平台", "渠道", "构建", "状态", "灰度", "强制", "发布时间"], stretch=1,
        )
        table.itemSelectionChanged.connect(self.update_release_actions)

    def update_release_actions(self):
        selected = self.tables["app_releases"].current_id() is not None
        admin = self.window.role == "SYSTEM_ADMIN" and not self.window.relay_mode
        self.release_register.setEnabled(admin)
        self.release_publish.setEnabled(selected and admin)
        self.release_withdraw.setEnabled(selected and admin)
        self.release_remind.setEnabled(selected and admin)

    def render_app_releases(self):
        status_label = {"DRAFT": "草稿", "PUBLISHED": "已发布", "WITHDRAWN": "已下线"}
        rows = self.app_release_rows
        self.render_rows("app_releases", [
            (row["app_release_id"], (
                row.get("version"),
                row.get("platform"),
                row.get("channel"),
                row.get("build_number"),
                status_label.get(row.get("status"), row.get("status")),
                f"{int(row.get('rollout_percent') or 0)}%",
                "是" if row.get("force_update") else "否",
                TableCell(local_time(row.get("published_at")), row.get("published_at")),
            ))
            for row in rows
        ], total=self.app_release_total)
        self.app_release_note.setText(
            f"共 {self.app_release_total} 条。" if rows else "尚未加载。点击「刷新」查看已登记版本。"
        )

    def make_device_trends(self):
        layout = self.add("device_trends", "设备趋势", "按设备查看近段时间的风险峰值曲线与运行状态（CPU）。")
        bar = QHBoxLayout()
        bar.addWidget(label("设备", "muted"))
        self.trend_device = combo([])
        self.trend_device.setMinimumWidth(240)
        bar.addWidget(self.trend_device)
        bar.addWidget(label("时间范围", "muted"))
        self.trend_range = combo([(30, "近 30 分钟"), (60, "近 1 小时"), (360, "近 6 小时"), (1440, "近 24 小时")])
        bar.addWidget(self.trend_range)
        bar.addWidget(button("加载", self.window.load_device_trends, primary=True))
        bar.addStretch()
        layout.addLayout(bar)
        self.trend_note = label("选择设备后点击「加载」。", "muted")
        layout.addWidget(self.trend_note)
        charts = QHBoxLayout()
        self.risk_chart = QChart()
        self.risk_chart.setTitle("风险峰值曲线")
        self.runtime_chart = QChart()
        self.runtime_chart.setTitle("CPU 运行状态")
        for chart in (self.risk_chart, self.runtime_chart):
            chart.legend().setVisible(True)
            view = QChartView(chart)
            view.setRenderHint(QPainter.RenderHint.Antialiasing)
            view.setMinimumHeight(260)
            charts.addWidget(view, 1)
        layout.addLayout(charts, 1)

    def render_device_trends(self, state):
        devices = state.get("devices", [])
        current = self.trend_device.currentData()
        with QSignalBlocker(self.trend_device):
            self.trend_device.clear()
            for item in devices:
                self.trend_device.addItem(item.get("name") or item.get("device_id"), item.get("device_id"))
            if current:
                index = self.trend_device.findData(current)
                if index >= 0:
                    self.trend_device.setCurrentIndex(index)
        self.trend_note.setText(f"{len(devices)} 台设备，选择后点击「加载」。" if devices else "暂无设备。")

    def update_trend_charts(self, risk, runtime):
        self._fill_chart(self.risk_chart, risk.get("items") or [], "risk", 1.0, "风险")
        self._fill_chart(self.runtime_chart, runtime.get("items") or [], "cpu_percent", 100.0, "CPU%")
        self.trend_note.setText(
            f"风险样本 {risk.get('sample_count', 0)} · 运行样本 {runtime.get('sample_count', 0)} · "
            f"bucket {risk.get('bucket_seconds', '—')}s"
        )

    def _fill_chart(self, chart, items, field, ymax, name):
        chart.removeAllSeries()
        for axis in list(chart.axes()):
            chart.removeAxis(axis)
        series = QLineSeries()
        series.setName(name)
        x_min = x_max = None
        for item in items:
            at = item.get("at")
            value = item.get(field)
            if at is None or value is None:
                continue
            series.append(float(at), float(value))
            x_min = at if x_min is None else min(x_min, at)
            x_max = at if x_max is None else max(x_max, at)
        if x_min is None:
            return
        chart.addSeries(series)
        axis_x = QDateTimeAxis()
        axis_x.setFormat("HH:mm")
        axis_x.setTickCount(max(2, min(6, len(items))))
        axis_x.setRange(QDateTime.fromMSecsSinceEpoch(int(x_min)), QDateTime.fromMSecsSinceEpoch(int(x_max)))
        axis_y = QValueAxis()
        axis_y.setRange(0.0, ymax)
        axis_y.setLabelFormat("%.2f" if ymax <= 1 else "%.0f")
        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_x)
        series.attachAxis(axis_y)

    def make_device_commands(self):
        layout = self.add("device_commands", "设备命令", "向在线设备下发 PING / 重启推理 / 更新配置命令，并跟踪回执状态。")
        bar = QHBoxLayout()
        bar.addWidget(label("设备", "muted"))
        self.cmd_device = combo([])
        self.cmd_device.setMinimumWidth(240)
        bar.addWidget(self.cmd_device)
        bar.addWidget(label("命令", "muted"))
        self.cmd_type = combo([("PING", "PING 心跳"), ("RESTART_INFERENCE", "重启推理"), ("UPDATE_CONFIG", "更新配置")])
        bar.addWidget(self.cmd_type)
        self.cmd_params = QLineEdit()
        self.cmd_params.setPlaceholderText('参数 JSON（可选），如 {"min_risk":0.8}')
        bar.addWidget(self.cmd_params, 1)
        bar.addWidget(button("下发", self.window.send_device_command, primary=True))
        bar.addWidget(button("刷新历史", self.window.load_device_commands))
        layout.addLayout(bar)
        self.cmd_note = label("选择在线设备后下发；离线设备会被后端拒绝（DEVICE_OFFLINE）。", "muted")
        layout.addWidget(self.cmd_note)
        self.add_table(
            layout, "device_commands",
            ["命令编号", "类型", "状态", "下发时间", "结果", "消息"], stretch=1,
        )

    def render_device_commands(self, state):
        devices = state.get("devices", [])
        current = self.cmd_device.currentData()
        with QSignalBlocker(self.cmd_device):
            self.cmd_device.clear()
            for item in devices:
                label_text = f'{item.get("name") or item.get("device_id")}（{item.get("device_status")}）'
                self.cmd_device.addItem(label_text, item.get("device_id"))
            if current:
                index = self.cmd_device.findData(current)
                if index >= 0:
                    self.cmd_device.setCurrentIndex(index)
        if not devices:
            self.cmd_note.setText("暂无设备。")

    def update_command_history(self, items):
        rows = [
            (c.get("command_id"), (
                (c.get("command_id") or "")[:8],
                c.get("command_type"),
                c.get("status"),
                TableCell(local_time(c.get("issued_at")), c.get("issued_at")),
                c.get("result") or c.get("error_code") or "—",
                c.get("message") or "—",
            ))
            for c in items
        ]
        self.render_rows("device_commands", rows, total=len(rows))
        self.cmd_note.setText(f"共 {len(rows)} 条命令记录。")

    def make_push_center(self):
        layout = self.add("push_center", "推送与通知", "查看推送投递统计（管理员），并设置个人推送偏好；站内通知不受偏好影响。")
        bar = QHBoxLayout()
        bar.addWidget(button("刷新统计", self.window.load_push_stats, primary=True))
        bar.addStretch()
        layout.addLayout(bar)
        self.push_stats_note = label("尚未加载推送统计。", "muted")
        self.push_stats_note.setWordWrap(True)
        layout.addWidget(self.push_stats_note)
        layout.addWidget(label("我的推送偏好（静音后仅影响 App 推送，站内通知照常）", "muted"))
        grid = QGridLayout()
        self.pref_types = QLineEdit()
        self.pref_types.setPlaceholderText("逗号分隔：ALARM_CREATED,ALARM_ESCALATED,DEVICE_OFFLINE,APP_UPDATE")
        self.pref_levels = QLineEdit()
        self.pref_levels.setPlaceholderText("逗号分隔：CRITICAL,WARNING,SAFE")
        self.pref_qs = QLineEdit()
        self.pref_qs.setPlaceholderText("免打扰开始小时 0-23（可空）")
        self.pref_qe = QLineEdit()
        self.pref_qe.setPlaceholderText("免打扰结束小时 0-23（可空）")
        grid.addWidget(label("静音类型", "muted"), 0, 0)
        grid.addWidget(self.pref_types, 0, 1)
        grid.addWidget(label("静音等级", "muted"), 1, 0)
        grid.addWidget(self.pref_levels, 1, 1)
        grid.addWidget(label("免打扰开始", "muted"), 2, 0)
        grid.addWidget(self.pref_qs, 2, 1)
        grid.addWidget(label("免打扰结束", "muted"), 3, 0)
        grid.addWidget(self.pref_qe, 3, 1)
        layout.addLayout(grid)
        bar2 = QHBoxLayout()
        bar2.addStretch()
        bar2.addWidget(button("保存偏好", self.window.save_notification_prefs, primary=True))
        layout.addLayout(bar2)
        layout.addStretch()

    def render_push_center(self):
        if not self.push_requested:
            self.push_requested = True
            self.window.load_push_stats()
            self.window.load_notification_prefs()

    def render_push_stats(self, data):
        notifications = data.get("notifications", {})
        deliveries = data.get("deliveries", {})
        tokens = data.get("tokens", {})
        self.push_stats_note.setText(
            f"通知：总 {notifications.get('total', 0)} · 未读 {notifications.get('unread', 0)} · 按状态 {notifications.get('by_status', {})}\n"
            f"投递：总 {deliveries.get('total', 0)} · 失败率 {round(float(deliveries.get('failure_rate', 0)) * 100, 1)}% · "
            f"重试中 {deliveries.get('retrying', 0)} · 按状态 {deliveries.get('by_status', {})}\n"
            f"Token：活跃 {tokens.get('active', 0)} · 活跃用户 {tokens.get('active_users', 0)}"
        )

    def fill_notification_prefs(self, data):
        self.pref_types.setText(", ".join(data.get("muted_types") or []))
        self.pref_levels.setText(", ".join(data.get("muted_levels") or []))
        self.pref_qs.setText("" if data.get("quiet_start_hour") is None else str(data.get("quiet_start_hour")))
        self.pref_qe.setText("" if data.get("quiet_end_hour") is None else str(data.get("quiet_end_hour")))

    def collect_notification_prefs(self):
        def split(text):
            return [item.strip() for item in text.split(",") if item.strip()]

        quiet_start = self.pref_qs.text().strip()
        quiet_end = self.pref_qe.text().strip()
        return {
            "muted_types": split(self.pref_types.text()),
            "muted_levels": split(self.pref_levels.text()),
            "quiet_start_hour": int(quiet_start) if quiet_start else None,
            "quiet_end_hour": int(quiet_end) if quiet_end else None,
        }

    def make_install_coverage(self):
        layout = self.add("install_coverage", "安装覆盖率", "按平台/版本查看安装分布与待更新数量，并展示近 7 天上报趋势。")
        bar = QHBoxLayout()
        bar.addWidget(button("刷新", self.window.load_install_coverage, primary=True))
        bar.addStretch()
        layout.addLayout(bar)
        self.coverage_note = label("点击「刷新」加载安装统计。", "muted")
        layout.addWidget(self.coverage_note)
        self.add_table(
            layout, "install_versions",
            ["平台", "渠道", "版本", "构建", "安装数", "占比", "最新"], stretch=1,
        )
        self.coverage_chart = QChart()
        self.coverage_chart.setTitle("近 7 天上报趋势")
        self.coverage_chart.legend().setVisible(True)
        view = QChartView(self.coverage_chart)
        view.setRenderHint(QPainter.RenderHint.Antialiasing)
        view.setMinimumHeight(200)
        layout.addWidget(view, 1)

    def render_install_coverage(self):
        out = [
            (f"{v.get('platform')}-{v.get('channel')}-{v.get('version')}-{v.get('build_number')}", (
                v.get("platform"), v.get("channel"), v.get("version"), v.get("build_number"),
                v.get("installs"), f"{float(v.get('share') or 0) * 100:.1f}%",
                "是" if v.get("is_latest") else "否",
            ))
            for v in self.coverage_rows
        ]
        self.render_rows("install_versions", out, total=self.coverage_total)

    def update_install_coverage(self, stats, trend):
        self.coverage_rows = stats.get("versions") or []
        self.coverage_total = stats.get("total_installs") or 0
        self.render_install_coverage()
        self.coverage_note.setText(
            f"总安装 {stats.get('total_installs', 0)} · 近 7 天活跃 {stats.get('active_7d', 0)} · "
            f"待更新 {stats.get('outdated_installs', 0)}"
        )
        items = []
        for day in trend.get("days") or []:
            ms = QDateTime.fromString(str(day.get("date")), "yyyy-MM-dd").toMSecsSinceEpoch()
            if ms > 0:
                items.append({"at": ms, "devices": day.get("devices", 0)})
        ymax = max([1.0] + [float(i["devices"]) for i in items])
        self._fill_chart(self.coverage_chart, items, "devices", ymax, "上报设备数")

    def make_analytics(self):
        layout = self.add("analytics", "处置统计", "按发生日期汇总当前会话的数据。提前量仅统计已有实测数值的确认跌倒事件。")
        self.analytics = Analytics(self.window, layout)
        self.add_table(layout, "analytics", ["房间", "事件数", "预警", "高危", "活跃告警"], stretch=1)

    def make_diagnostics(self):
        page = self.add("diagnostics", "设置与诊断", "配置数据来源并检查连接、实时推送和事件视频。")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget(objectName="workspace")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(12)
        scroll.setWidget(body)
        page.addWidget(scroll, 1)
        account, account_details = panel()
        account_details.addWidget(label("登录与连接", "section"))
        self.account_summary = label("", "muted")
        self.account_summary.setWordWrap(True)
        account_details.addWidget(self.account_summary)
        account_actions = QHBoxLayout()
        account_actions.addWidget(button("连接设置", self.window.show_login, primary=True))
        self.sign_out_button = button("退出登录", self.window.sign_out)
        account_actions.addWidget(self.sign_out_button)
        account_actions.addStretch()
        account_details.addLayout(account_actions)
        layout.addWidget(account)
        self.pairing_panel, pairing = panel()
        pairing.addWidget(label("连接 Edge", "section"))
        if self.window.relay:
            self.make_pairing(pairing)
        layout.addWidget(self.pairing_panel)
        frame, inner = panel()
        inner.addWidget(label("连接诊断", "section"))
        self.diagnostic_summary = label("", "muted")
        self.diagnostic_summary.setWordWrap(True)
        self.diagnostic_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inner.addWidget(self.diagnostic_summary)
        bar = QHBoxLayout()
        self.run_diagnostics = button("检查 REST / WS / 视频", self.window.diagnose)
        bar.addWidget(self.run_diagnostics)
        bar.addWidget(button("复制诊断摘要", self.window.copy_diagnostics))
        bar.addWidget(button("值班帮助（F1）", self.window.show_help))
        bar.addStretch()
        inner.addLayout(bar)
        layout.addWidget(frame)
        self.demo_panel, inner = panel()
        inner.addWidget(label("演示场景控制", "section"))
        scenario = combo([
            ("normal", "恢复正常"), ("new_alarm", "推送一条新告警"),
            ("ws_disconnect", "断开 WebSocket 一次"), ("video_unavailable", "视频不可用"),
            ("401", "401 未登录"), ("403", "403 无权限"), ("404", "404 找不到资源"),
            ("500", "500 服务异常"), ("timeout", "请求超时"), ("cloud_offline", "云服务离线"),
        ])
        scenario.setAccessibleName("演示场景")
        scenario_bar = QHBoxLayout()
        scenario_bar.addWidget(scenario)
        scenario_bar.addWidget(button("应用场景", lambda: self.window.scenario(scenario.currentData())))
        scenario_bar.addStretch()
        inner.addLayout(scenario_bar)
        layout.addWidget(self.demo_panel)
        self.workspaces.make_preferences(layout)
        layout.addStretch()

    def make_pairing(self, layout):
        relay = self.window.relay
        local = relay.host in {"127.0.0.1", "::1", "localhost"}
        address = f"http://127.0.0.1:{relay.port}"
        details = [f"同机运行 Edge 时，中继地址使用 {address}。"]
        if local:
            details.append("跨电脑接入时，以 --relay-host 0.0.0.0 启动本程序，然后使用 PC 的局域网 IPv4 地址。")
        elif relay.host == "0.0.0.0":
            details.append(f"跨电脑接入时，用 PC 的局域网 IPv4 地址替换 127.0.0.1，端口为 {relay.port}。")
        else:
            details.append(f"跨电脑接入时，使用 http://{relay.host}:{relay.port}。")
        details.append("将地址和接入令牌填入 Edge 的中继配置。")
        help_label = label("\n".join(details), "muted")
        help_label.setWordWrap(True)
        help_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(help_label)

        def copy(value, message):
            QApplication.clipboard().setText(value)
            self.window.inform(message)

        actions = QHBoxLayout()
        actions.addWidget(button("复制同机中继地址", lambda: copy(address, "已复制同机中继地址。")))
        actions.addWidget(button("复制 Edge 接入令牌", lambda: copy(relay.edge_token, "已复制 Edge 接入令牌。")))
        actions.addStretch()
        layout.addLayout(actions)

    @staticmethod
    def clear(layout):
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

    def filtered(self, key, records):
        search, first, level, *extra = self.filters[key]
        terms, choice = search.text().casefold().split(), first.currentData()
        level = level.currentData()
        for record in records:
            if terms:
                searchable = " ".join(str(record.get(name) or "") for name in (
                    "alarm_id", "event_id", "room_name", "resident_name", "resident_id",
                    "camera_name", "camera_id", "device_id",
                )).casefold()
                if any(term not in searchable for term in terms):
                    continue
            if level and record.get("risk_level") != level:
                continue
            if extra and extra[0].currentData() == "today" and not today(record):
                continue
            if key == "alarms" and choice and (not active(record) if choice == "active" else record.get("status") != choice):
                continue
            if key == "history" and choice and (record.get("result") or "UNKNOWN") != choice:
                continue
            yield record

    def render(self, *_):
        state = self.window.state
        self.workspaces.sync()
        self.window.navigation["enrollment"].setVisible(self.window.role in ADMINS and not self.window.relay_mode)
        self.window.navigation["alarm_rules"].setVisible(self.window.role in ADMINS and not self.window.relay_mode)
        self.window.navigation["audit"].setVisible(self.window.role in ADMINS and not self.window.relay_mode)
        self.window.navigation["app_releases"].setVisible(self.window.role in ADMINS and not self.window.relay_mode)
        key = self.window.page
        if key == "dashboard":
            self.workspaces.render_onboarding()
            self.recent_panel.setVisible(self.workspaces.saved.get("show_recent_events", True))
            self.render_dashboard(state)
        elif key == "rooms":
            self.render_rooms(key)
        elif key == "live":
            self.render_live()
        elif key == "alarms":
            all_alarms = state.get("alarms", [])
            alarms = sorted(self.filtered(key, all_alarms), key=lambda alarm: alarm.get("created_at") or 0, reverse=True)
            alarms.sort(key=priority)
            data = [
                (alarm["alarm_id"], (self.place(alarm),
                                     TableCell(RISK.get(alarm.get("risk_level"), RISK["UNKNOWN"])[0], 3 - priority(alarm)),
                                     STATUS.get(alarm.get("status"), alarm.get("status")),
                                     self.window.user_name(alarm.get("handler_user_id")),
                                     TableCell(local_time(alarm.get("created_at")), alarm.get("created_at"))))
                for alarm in alarms
            ]
            table = self.tables[key]
            self.render_rows(key, data, total=len(all_alarms))
            if self.selected_alarm:
                table.select_id(self.selected_alarm)
                self.selected_alarm = None
            self.render_alarm_preview()
        elif key == "history":
            all_events = state.get("events", [])
            events = sorted(self.filtered(key, all_events), key=lambda event: event.get("created_at") or 0, reverse=True)
            self.render_rows(key, [
                (event["event_id"], (self.place(event),
                                     TableCell(RISK.get(event.get("risk_level"), RISK["UNKNOWN"])[0], 3 - priority(event)),
                                     RESULT.get(event.get("result"), "待确认"),
                                     "可查询" if event.get("video_available") is not False else "暂无",
                                     TableCell(local_time(event.get("created_at")), event.get("created_at"))))
                for event in events
            ], total=len(all_events))
            self.update_history_action()
        elif key == "devices":
            self.render_rows(key, [
                (d["device_id"], (d.get("name") or d["device_id"], DEVICE.get(d.get("device_status"), "未知"),
                                  len(d.get("cameras") or []), d.get("model_version"),
                                  TableCell(local_time(d.get("last_seen")), d.get("last_seen"))))
                for d in state.get("devices", [])
            ])
            self.update_device_action()
            self.render_device_sessions()
            self.render_rows("commands", [
                (command["command_id"], (
                    (self.window.record("devices", command.get("device_id")) or {}).get("name") or command.get("device_id"),
                    command.get("command_type"), task_status(command), command["command_id"],
                ))
                for command in reversed(state.get("commands", []))
            ])
        elif key == "people":
            search = self.people_search.text().strip().casefold()
            role = self.people_role.currentData()
            residents = state.get("residents", [])
            users = state.get("users", [])

            def matches(person, fields):
                return not search or any(search in str(person.get(field) or "").casefold() for field in fields)

            self.render_rows("residents", [
                (p["resident_id"], (p.get("name"), p.get("room_name") or p.get("room_id"), p["resident_id"]))
                for p in residents if matches(p, ("name", "room_name", "room_id", "resident_id"))
            ], total=len(residents))
            self.render_rows("users", [
                (p["user_id"], (p.get("display_name") or p.get("username"), ROLE.get(p.get("role"), p.get("role")), p["user_id"]))
                for p in users if (not role or p.get("role") == role) and matches(p, ("display_name", "username", "user_id"))
            ], total=len(users))
            self.render_family_accounts()
            if not self.family_requested:
                self.family_requested = True
                self.window.load_family_accounts()
        elif key == "models":
            lifecycle_label = {"PRODUCTION": "生产", "CANARY": "灰度", "CANDIDATE": "候选",
                               "DEPRECATED": "弃用", "VALIDATED": "已验证", "ARCHIVED": "归档"}
            self.render_rows("models", [
                (m["model_id"], (m.get("model_version"), m.get("model_version"),
                                 lifecycle_label.get(m.get("lifecycle"), m.get("lifecycle")),
                                 m.get("dataset_version"), m.get("lifecycle")))
                for m in state.get("models", [])
            ])
            self.update_model_actions()
            self.render_rows("deployments", [
                (m.get("deployment_id", m.get("command_id")), (
                    m.get("deployment_id", m.get("command_id")), m.get("model_id") or m.get("model_version"),
                    (f"{m.get('succeeded_device_count', 0)}/{m.get('target_device_count', 0)}"
                     if m.get("target_device_count") is not None
                     else ", ".join(m.get("device_ids") or []) or m.get("device_id")),
                    task_status(m)))
                for m in state.get("deployments", [])
            ])
        elif key == "alarm_rules":
            rules = state.get("alarm_rules", [])
            status_label = {"ACTIVE": "启用", "INACTIVE": "停用"}
            self.render_rows("alarm_rules", [
                (r["rule_id"], (
                    r.get("name"),
                    RISK.get(r.get("risk_level"), RISK["UNKNOWN"])[0],
                    f"{float(r.get('min_risk') or 0):.2f}",
                    r.get("cooldown_seconds"),
                    r.get("sustained_seconds") if r.get("sustained_seconds") is not None else "—",
                    r.get("escalate_after_seconds") if r.get("escalate_after_seconds") is not None else "—",
                    status_label.get(r.get("status"), r.get("status")),
                ))
                for r in rules
            ], total=len(rules))
            self.update_rule_actions()
        elif key == "audit":
            self.render_audit()
        elif key == "app_releases":
            self.render_app_releases()
        elif key == "install_coverage":
            self.render_install_coverage()
        elif key == "push_center":
            self.render_push_center()
        elif key == "device_commands":
            self.render_device_commands(state)
        elif key == "device_trends":
            self.render_device_trends(state)
        elif key == "analytics":
            self.render_rows(key, self.analytics.update(state))
        elif key == "reports":
            self.workspaces.render_reports()
        elif key == "enrollment":
            self.enrollment.render()
        elif key == "board":
            self.workspaces.render_board()
        elif key == "activity":
            self.workspaces.render_activity()
        elif key == "diagnostics":
            self.workspaces.render_preferences()
            self.demo_panel.setVisible(self.window.mock is not None)
            self.pairing_panel.setVisible(self.window.relay_mode and bool(self.window.relay))
            self.sign_out_button.setEnabled(self.window.controller is not None and not self.window.busy)
            self.run_diagnostics.setEnabled(self.window.controller is not None and not self.window.busy)
            user = state.get("user") or {}
            if user:
                username = user.get("display_name") or user.get("username") or "当前账号"
                server = self.window.controller.cloud.config.base_url
                self.account_summary.setText(f"{username}   ·   {ROLE.get(self.window.role, '角色未知')}\n{self.window.mode_name}  ·  {server}")
            else:
                self.account_summary.setText("请选择真实数据来源或进入演示模式。")
            diagnostic = state.get("diagnostics", {})
            self.diagnostic_summary.setText(
                f"{self.window.mode_name}   ·   API v1 / 协议 1.0\n"
                f"REST {diagnostic.get('api', '—')}   ·   WebSocket {diagnostic.get('websocket', '—')}   ·   JWT {diagnostic.get('auth', '—')}\n"
                f"最近同步  {local_time(diagnostic.get('last_sync_at'))}   ·   最近推送  {local_time(diagnostic.get('last_message_at'))}\n"
                + "\n".join(str(diagnostic[k]) for k in ("api_error", "websocket_error", "auth_error") if diagnostic.get(k))
                + "".join(f"\n受限接口 {name}  {error}" for name, error in diagnostic.get("limited_endpoints", {}).items())
            )

    def render_rows(self, key, data, *, total=None):
        if self.table_signatures.get(key) != data:
            self.table_signatures[key] = data
            self.tables[key].set_records(data)
        if key in self.filters:
            search, *selectors = self.filters[key]
            self.filter_reset[key].setEnabled(bool(search.text()) or any(field.currentIndex() for field in selectors))
        count = len(data)
        diagnostics = self.window.state.get("diagnostics", {})
        if count:
            description = f"显示 {count} / {total} 条" if total is not None and total != count else f"共 {count} 条"
            if diagnostics.get("api") in {"ERROR", "OFFLINE"}:
                description += " · 连接异常，显示已同步的数据"
        elif total:
            detail = "可修改或重置筛选条件。"
            if key in {"users", "residents"}:
                detail = "可清空搜索或恢复全部角色。"
            if key == "alarms" and self.filters[key][1].currentData() == "active":
                detail = "可调整筛选，或选择「全部状态」查看已关闭的告警。"
            description = f"显示 0 / {total} 条 · 没有匹配的记录。{detail}"
        elif self.window.relay_mode and key == "residents":
            description = "本机 Edge 中继暂无住户资料。"
        elif self.window.relay_mode and key == "deployments":
            description = "本机 Edge 中继不提供远程部署。"
        elif key in diagnostics.get("limited_endpoints", {}):
            description = "当前连接未提供此列表。"
        elif diagnostics.get("auth") == "UNAUTHORIZED":
            description = "登录会话已失效，请重新登录。"
        elif diagnostics.get("api") in {"ERROR", "OFFLINE"}:
            description = "暂时无法加载列表，检查连接后重试。"
        elif diagnostics.get("api") == "CONNECTING" or (self.window.busy and not self.window.controller):
            description = "正在加载数据…"
        elif not self.window.controller:
            description = "连接数据来源后可查看数据。"
        else:
            description = {
                "alarms": "暂无告警。",
                "history": "暂无事件。",
                "devices": "等待 Edge 首次上报。" if self.window.relay_mode else "当前账号没有可见设备。",
                "commands": "本次会话暂无命令回执。",
                "residents": "当前账号没有可见的监护对象。",
                "users": "当前账号没有可见的团队成员。",
                "models": "等待 Edge 上报模型版本。" if self.window.relay_mode else "当前暂无可见的模型版本。",
                "deployments": "本次会话暂无部署任务。",
                "analytics": "暂无可统计的事件或告警。",
                "alarm_rules": "暂无告警规则。",
                "audit": "尚未加载审计日志。",
                "app_releases": "尚未加载版本列表。",
                "family_accounts": "暂无家属账户。",
                "install_versions": "尚未加载版本分布。",
                "device_commands": "暂无命令记录。",
                "device_sessions": "暂无近期预览记录。",
            }[key]
        state_label = self.table_status[key]
        if state_label.text() != description:
            state_label.setText(description)

    @staticmethod
    def place(record):
        return " / ".join(str(v) for v in (record.get("room_name") or record.get("device_id"), record.get("resident_name")) if v)

    def render_dashboard(self, state):
        devices, events, alarms = (state.get(key, []) for key in ("devices", "events", "alarms"))
        pending = sorted((alarm for alarm in alarms if active(alarm)), key=lambda a: a.get("created_at") or "", reverse=True)
        pending.sort(key=priority)
        rooms = self.window.cameras()
        synced = bool(state.get("diagnostics", {}).get("last_sync_at"))
        user = state.get("user") or {}
        name = user.get("display_name") or user.get("username")
        self.dashboard_connect.setVisible(not self.window.controller and not self.window.busy)
        if name and synced:
            unattended = sum(a.get("status") == "NEW" for a in pending)
            urgent = sum(a.get("risk_level") == "CRITICAL" for a in pending)
            if self.window.relay_mode and not devices:
                self.shift_summary.setText("等待 Edge 首次上报。请在「设置与诊断」查看中继地址和接入令牌。")
            else:
                self.shift_summary.setText(f"{name}，当前有 {unattended} 条待接手告警，{urgent} 条高危告警尚未关闭。")
        elif self.window.busy and not synced:
            self.shift_summary.setText("正在连接并获取房间、事件和告警数据…")
        elif not synced:
            self.shift_summary.setText("连接数据来源后，可查看值班情况。")
        counts = (
            len(pending), f"{sum(d.get('device_status') == 'ONLINE' for d in devices)} / {len(devices)}",
            sum(today(e) and e.get("risk_level") == "WARNING" for e in events),
            sum(today(e) and e.get("risk_level") == "CRITICAL" for e in events),
            "—" if self.window.relay_mode else len(state.get("residents", [])),
        )
        for metric, value in zip(self.metrics.values(), counts):
            metric.setText(str(value) if synced else "—")
        self.lead.setText(f"平均提前预警  {lead_time(events)}")
        recent = sorted(events, key=lambda event: event.get("created_at") or 0, reverse=True)[:3]
        signature = (self.window.mode, pending[:3], rooms[:4], recent, state.get("users", []),
                     synced, self.window.busy and not synced)
        if signature == self.dashboard_signature:
            return
        self.dashboard_signature = signature
        self.clear(self.queue)
        unavailable = "正在同步数据…" if self.window.busy else "连接后查看。"
        for alarm in pending[:3]:
            card, layout = panel("queueRow", margin=10, spacing=2)
            card.setProperty("level", alarm.get("risk_level") or "UNKNOWN")
            top = QHBoxLayout()
            top.setSpacing(12)
            top.addWidget(risk_badge(alarm.get("risk_level")))
            top.addWidget(label(self.place(alarm), "section"))
            top.addStretch()
            top.addWidget(button("处置", lambda _, key=alarm["alarm_id"]: self.window.select_alarm(key)))
            layout.addLayout(top)
            layout.addWidget(label(
                f"{STATUS.get(alarm.get('status'), '未知')}  ·  {self.window.user_name(alarm.get('handler_user_id'))}  ·  {local_time(alarm.get('created_at'))}", "muted",
            ))
            self.queue.addWidget(card)
        if not pending:
            self.queue.addWidget(label("当前没有活跃告警。" if synced else unavailable, "muted"))
        self.clear(self.recent_events)
        for event in recent:
            identifier = event["event_id"]
            room = event.get("room_name") or event.get("device_id") or "未知房间"
            timestamp = local_time(event.get("created_at"), "%m-%d %H:%M")
            level = RISK.get(event.get("risk_level"), RISK["UNKNOWN"])[0]
            item = button(f"{timestamp}   {room}   ·   {level}", lambda _, key=identifier: self.window.open_event(key))
            item.setToolTip("打开事件详情")
            item.setStyleSheet("text-align: left;")
            self.recent_events.addWidget(item)
        if not recent:
            self.recent_events.addWidget(label("当前没有事件。" if synced else unavailable, "muted"))
        self.clear(self.overview)
        for i, (device, camera) in enumerate(rooms[:4]):
            self.overview.addWidget(self.room_card(device, camera, compact=True), i // 2, i % 2)
        if not rooms:
            self.overview.addWidget(label("当前没有可监看的通道。" if synced else unavailable, "muted"))

    def room_feed_is_current(self, channel, feed):
        return self.window.page == "rooms" and self.room_feeds.get(channel) is feed

    def stop_room_feeds(self):
        for feed in self.room_feeds.values():
            feed.stop()
        self.room_feeds.clear()
        self.room_details.clear()
        self.rooms_signatures.clear()

    def render_rooms(self, key):
        grid = getattr(self, key + "_grid")
        cameras = self.window.cameras()
        signature = (self.window.mode, [
            (device["device_id"], camera["camera_id"], device.get("device_status"),
             camera.get("source_status"), camera.get("name"), camera.get("room_name"),
             camera.get("resident_name"), camera.get("risk_level"))
            for device, camera in cameras
        ])
        if self.rooms_signatures.get(key) == signature:
            for device, camera in cameras:
                self.update_room_details(device, camera)
            return
        self.stop_room_feeds()
        self.rooms_signatures[key] = signature
        self.clear(grid)
        for index, (device, camera) in enumerate(cameras):
            grid.addWidget(self.room_card(device, camera, compact=False), index // 2, index % 2)
        if not cameras:
            text = "等待 Edge 上报通道。可在「设置与诊断」查看接入方式。" if self.window.relay_mode else "当前没有可监看的通道。"
            grid.addWidget(label(text, "muted"))
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

    def render_live(self):
        channels = [
            ((device["device_id"], camera["camera_id"]), camera.get("room_name") or camera["camera_id"])
            for device, camera in self.window.cameras() if self.video_channel_ready(device, camera)
        ]
        if getattr(self, "live_channel_signature", None) == channels:
            return
        self.live_channel_signature = channels
        self.live_open.setEnabled(bool(channels))
        select = self.live_channels
        previous = select.currentData()
        select.blockSignals(True)
        select.clear()
        for key, name in channels:
            select.addItem(name, key)
        index = next((i for i in range(select.count()) if select.itemData(i) == previous), -1)
        if index >= 0:
            select.setCurrentIndex(index)
        elif previous is not None:
            self.window.stop_live_media()
        select.blockSignals(False)
        if not channels:
            self.live_media.message.setText("暂无可用通道。请检查 Edge 心跳与视频源。" if self.window.relay_mode else "暂无在线通道。")
        elif previous is None or index < 0:
            self.live_media.message.setText("选择在线通道后打开视频。")

    def video_channel_ready(self, device, camera):
        if self.window.relay_mode:
            return device.get("device_status") != "OFFLINE" and camera.get("source_status") == "streaming"
        if self.window.mode == "cloud" and self.window.controller.cloud.config.cloud_stream:
            if self.window.role == "VIEWER":
                return False
        return device.get("device_status") in {"ONLINE", "DEGRADED"}

    @staticmethod
    def room_summary(device, camera):
        details = camera.get("resident_name") or camera.get("name") or camera["camera_id"]
        if isinstance(camera.get("risk"), (int, float)):
            details += f"    {pct(camera['risk'])}"
        if device.get("device_status") == "DEGRADED":
            details += "    ·    运行降级"
        return details

    def update_room_details(self, device, camera):
        channel = (device["device_id"], camera["camera_id"])
        summary, sample = self.room_details[channel]
        summary.setText(self.room_summary(device, camera))
        if sample:
            sample.setText(f"采样时间  {local_time(camera.get('inferred_at'))}")

    def room_card(self, device, camera, compact):
        status = device.get("device_status")
        available = self.video_channel_ready(device, camera)
        channel = (device["device_id"], camera["camera_id"])
        frame, layout = panel("room", margin=11, spacing=5)
        title = camera.get("room_name") or camera.get("name") or camera["camera_id"]
        heading = QHBoxLayout()
        heading.addWidget(label(title, "section"))
        heading.addStretch()
        if available and camera.get("risk_level"):
            heading.addWidget(risk_badge(camera.get("risk_level")))
        else:
            status_badge = label(f"●  {DEVICE.get(status, '状态未知')}", "status")
            status_badge.setStyleSheet(f"color: {theme.RED if status == 'ERROR' else theme.MUTED};")
            heading.addWidget(status_badge)
        layout.addLayout(heading)
        summary = label(self.room_summary(device, camera), "muted")
        layout.addWidget(summary)
        if not compact:
            if self.window.relay_mode and available:
                surface = SnapshotSurface(160)
                layout.addWidget(surface)
                frame_message = label("正在等待 Edge 视频…", "muted")
                layout.addWidget(frame_message)
                feed = SnapshotFeed(surface, frame_message, self.window.network,
                                    lambda: self.window.request_room_feed(channel, feed), interval=350)
                self.room_feeds[channel] = feed
                self.window.request_room_feed(channel, feed)
            elif self.window.mock is not None and available:
                poster = QLabel()
                image = QPixmap(str(self.window.resources / "mock_room.jpg"))
                poster.setPixmap(image.scaled(320, 180, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
                poster.setAccessibleName("演示房间预览")
                layout.addWidget(poster)
            else:
                if self.window.relay_mode:
                    message = "Edge 已离线" if status == "OFFLINE" else "等待 Edge 视频源启动"
                else:
                    message = "进入通道查看授权视频" if available else "当前无法查看视频"
                empty = label(message, "muted")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setMinimumHeight(115)
                layout.addWidget(empty)
            sample = None
            if available:
                sample = label(f"采样时间  {local_time(camera.get('inferred_at'))}", "muted")
                layout.addWidget(sample)
            self.room_details[channel] = summary, sample
        view = button("查看通道", lambda: self.window.open_live(device, camera))
        view.setEnabled(available)
        layout.addWidget(view)
        return frame

    def render_alarm_preview(self):
        box = self.alarm_preview
        alarm = self.window.record("alarms", self.tables["alarms"].current_id())
        signature = (alarm, self.window.role, self.window.state.get("users", []))
        if getattr(self, "preview_signature", None) == signature:
            return
        self.preview_signature = signature
        self.clear(box)
        box.addWidget(label("告警详情", "section"))
        if not alarm:
            box.addWidget(label("选择一条告警查看详情。", "muted"))
            box.addStretch()
            return
        box.addWidget(risk_badge(alarm.get("risk_level")))
        box.addWidget(label(self.place(alarm), "section"))
        status = alarm.get("status")
        for line in (
            f"处置阶段  {STATUS.get(status, status)}",
            f"处理人员  {self.window.user_name(alarm.get('handler_user_id'))}",
            f"发生时间  {local_time(alarm.get('created_at'))}",
            f"风险值  {pct(alarm.get('risk'))}",
        ):
            box.addWidget(label(line, "muted"))
        box.addWidget(button("查看关联事件 / 回放", self.window.open_alarm_event, primary=True))
        if self.window.role in OPERATORS and active(alarm):
            options = {
                "NEW": (("分派", "assign"), ("确认", "acknowledge"), ("赶往现场", "on_my_way")),
                "ASSIGNED": (("重新分派", "assign"), ("确认", "acknowledge"), ("赶往现场", "on_my_way")),
                "ACKNOWLEDGED": (("赶往现场", "on_my_way"), ("关闭告警", "resolve")),
                "IN_PROGRESS": (("关闭告警", "resolve"),),
            }
            if self.window.controller.cloud.config.cloud_stream:
                defer_item = ("恢复", "resume") if alarm.get("deferred_until") else ("延后", "defer")
                options = {
                    "NEW": (("分派", "assign"), defer_item),
                    "ASSIGNED": (("确认", "acknowledge"), defer_item),
                    "ACKNOWLEDGED": (("赶往现场", "on_my_way"), defer_item),
                    "IN_PROGRESS": (("关闭告警", "resolve"), defer_item),
                }
            for title, operation in options.get(status, ()):
                box.addWidget(button(title, lambda _, action=operation: self.window.alarm_action(action)))
        box.addStretch()

