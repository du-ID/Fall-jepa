"""Edge settings, service connections, help and local audit history."""

import sqlite3

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from . import VERSION
from .ui_theme import label, panel, primary
from .ui_records import csv_save, date_range_controls, dates, fill, table, time_label

CLOUD_STATE = dict(disabled="未配置", connecting="连接中", connected="已连接", disconnected="离线",
                   restart_required="待重开")
RELAY_STATE = dict(disabled="未配置", connecting="连接中", connected="已连接", unreachable="无法连接",
                   unauthorized="密钥被拒绝", rejected="服务未接受上报", restart_required="待重开")


def field(form, title, control):
    caption = label(title)
    caption.setBuddy(control)
    control.setAccessibleName(title)
    form.addRow(caption, control)


def local_url(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def within_scroll(content):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll


class BackgroundSignals(QObject):
    finished = Signal(object, object)


class BackgroundWork(QRunnable):
    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = BackgroundSignals()

    def run(self):
        try:
            result = self.action()
        except Exception as error:
            self.signals.finished.emit(None, error)
        else:
            self.signals.finished.emit(result, None)


HELP = (
    ("启动监测", "在实时监控页选择本地视频回放、USB 摄像头或 RTSP。PC 会显示 Edge 当前使用的视频源类型。"),
    ("连接多个摄像头", "点击「新开实例」并输入不同名称。每个实例单独登录、选择输入和保存数据。USB 设备要求不同的摄像头索引。"),
    ("连接 PC 中继", "在节点接入页保存运行中的中继地址和 Edge 接入密钥。看到已连接后，在 PC 的真实模式查看节点状态和视频。"),
    ("通过 Cloud 注册", "使用 PC Manager 管理员账户签发 Edge 接入码。在节点接入页填写 Cloud 地址和一次性接入码。绑定后重新打开该节点。"),
    ("连接 MQTT", "在节点接入页保存 Cloud 分配的 Broker 地址和端口，重新打开节点以应用。真实部署的客户端身份和证书由 Cloud 配置。"),
    ("录像与断网", "严重风险会生成事件并写入待发队列。断网时继续本地监测，恢复连接后补传。录像最长覆盖触发前 5 秒至触发后 10 秒。"),
    ("键盘操作", "使用 Tab 切换控件，Enter 登录或提交。事件表用方向键选择记录，可用「查看详情」打开。可用 Ctrl+O 浏览本地视频。"),
    ("账户与退出", "test11 和 test12 为本机测试账户。退出登录回到锁定界面，后台运行中的监测继续；关闭窗口将停止当前节点。"),
)


class HelpPage(QWidget):
    def __init__(self, guide, diagnostics):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索视频源、注册、断网或键盘操作")
        self.search.setAccessibleName("搜索帮助")
        self.search.setClearButtonEnabled(True)
        actions = QHBoxLayout()
        actions.addWidget(self.search, 1)
        onboarding = QPushButton("使用导览")
        onboarding.clicked.connect(guide)
        actions.addWidget(onboarding)
        node = QPushButton("节点诊断")
        node.clicked.connect(diagnostics)
        actions.addWidget(node)
        layout.addLayout(actions)
        entries = QWidget()
        content = QVBoxLayout(entries)
        self.articles = []
        for title, description in HELP:
            card, block = panel()
            block.addWidget(label(title, "section"))
            block.addWidget(label(description, "muted", True))
            content.addWidget(card)
            self.articles.append((card, title + description))
        self.empty = label("没有匹配的主题，请清除关键词查看全部。", "muted", True)
        self.empty.hide()
        content.addWidget(self.empty)
        content.addStretch()
        layout.addWidget(within_scroll(entries))
        self.search.textChanged.connect(self.filter)

    def filter(self, term):
        matches = 0
        term = term.strip().casefold()
        for card, content in self.articles:
            visible = term in content.casefold()
            card.setVisible(visible)
            matches += visible
        self.empty.setVisible(not matches)


class SettingsPage(QWidget):
    options = (("warning", "警戒阈值"), ("critical", "严重警戒阈值"), ("smoothing", "平滑系数"),
               ("hold_seconds", "风险确认时长"), ("recovery_seconds", "恢复确认时长"))

    def __init__(self, settings, audit):
        super().__init__()
        self.settings, self.audit = settings, audit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        card, body = panel()
        body.addWidget(label("风险判定", "section"))
        body.addWidget(label("警戒阈值应低于严重警戒阈值。保存后从下一次有效预测起应用。", "muted", True))
        form = QFormLayout()
        self.inputs = {}
        for key, title in self.options:
            control = QDoubleSpinBox()
            in_seconds = key.endswith("seconds")
            control.setRange(0 if in_seconds else .01, 60 if in_seconds else 1)
            control.setSingleStep(.1 if in_seconds else .01)
            control.setDecimals(2)
            if in_seconds:
                control.setSuffix(" 秒")
            self.inputs[key] = control
            field(form, title, control)
        self.sound = QCheckBox("提前预警和严重风险时播放本机提示音")
        body.addLayout(form)
        body.addWidget(label("本地通知", "section"))
        body.addWidget(self.sound)
        actions = QHBoxLayout()
        self.revert = QPushButton("放弃修改")
        self.revert.clicked.connect(self.reset)
        self.save = primary("保存设置")
        self.save.clicked.connect(self.commit)
        actions.addWidget(self.revert)
        actions.addWidget(self.save)
        actions.addStretch()
        body.addLayout(actions)
        self.message = label("", "muted", True)
        body.addWidget(self.message)
        layout.addWidget(card)
        layout.addStretch()
        for control in self.inputs.values():
            control.valueChanged.connect(self.changed)
        self.sound.toggled.connect(self.changed)
        self.reset()

    def reset(self):
        values = vars(self.settings.risk)
        for key, control in self.inputs.items():
            control.setValue(values[key])
        self.sound.setChecked(self.settings.values["sound_alert"])
        self.message.clear()
        self.changed()

    def changes(self):
        return {key: control.value() for key, control in self.inputs.items()}, self.sound.isChecked()

    def changed(self):
        values, sound = self.changes()
        dirty = values != vars(self.settings.risk) or sound != self.settings.values["sound_alert"]
        self.save.setEnabled(dirty)
        self.revert.setEnabled(dirty)

    def commit(self):
        try:
            self.settings.set_preferences(*self.changes())
        except (OSError, ValueError) as error:
            self.message.setText(str(error))
            return
        self.audit("保存设置", "更新风险和通知偏好")
        self.message.setText("已保存监测设置。")
        self.changed()


class RoomEditor(QWidget):
    def __init__(self, settings, saved, cancel):
        super().__init__()
        self.settings = settings
        self.saved = saved
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        card, body = panel()
        body.addWidget(label("当前节点的监护资料", "section"))
        body.addWidget(label("保存后房间名随心跳发送给已连接的 PC 中继。姓名、护理员及备注保存在本机。", "muted", True))
        form = QFormLayout()
        self.fields = {}
        for key, title, hint in (("name", "房间名称", "必填，最多 24 字"), ("person", "住户姓名", "必填，最多 16 字"),
                                 ("caregiver", "责任护理员", "选填，最多 16 字"), ("note", "备注", "选填，最多 80 字")):
            if key == "note":
                control = QPlainTextEdit()
                control.setFixedHeight(76)
            else:
                control = QLineEdit()
                control.returnPressed.connect(self.commit)
            control.setPlaceholderText(hint)
            field(form, title, control)
            self.fields[key] = control
        body.addLayout(form)
        self.error = label("", "error", True)
        body.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch()
        back = QPushButton("取消")
        back.clicked.connect(cancel)
        buttons.addWidget(back)
        save = primary("保存修改")
        save.clicked.connect(self.commit)
        buttons.addWidget(save)
        body.addLayout(buttons)
        layout.addWidget(card)
        layout.addStretch()

    def begin(self):
        data = self.settings.room
        for key, control in self.fields.items():
            if key == "note":
                control.setPlainText(data.get(key, ""))
            else:
                control.setText(data.get(key, ""))
        self.error.clear()

    def clear(self):
        for control in self.fields.values():
            control.clear()
        self.error.clear()

    def commit(self):
        values = {key: item.toPlainText() if key == "note" else item.text() for key, item in self.fields.items()}
        try:
            self.settings.save_room(values)
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            for control in self.fields.values():
                if control.accessibleName() in str(error):
                    control.setFocus()
                    break
            return
        self.saved()


class NodePage(QWidget):
    def __init__(self, service, audit, show_models):
        super().__init__()
        self.service, self.audit = service, audit
        self.jobs = QThreadPool(self)
        self.enrolling = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        contents = QWidget()
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(0, 0, 6, 0)
        node, status = panel()
        status.addWidget(label("设备身份与运行状态", "section"))
        self.identity = label("", "muted", True)
        self.identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status.addWidget(self.identity)
        details = QHBoxLayout()
        copy = QPushButton("复制节点诊断")
        copy.clicked.connect(self.copy)
        data = QPushButton("打开数据目录")
        data.clicked.connect(lambda: local_url(service.root))
        log = QPushButton("打开运行日志")
        log.clicked.connect(lambda: local_url(service.root / "edge.log"))
        versions = QPushButton("模型版本")
        versions.clicked.connect(show_models)
        for widget in (copy, data, log, versions):
            details.addWidget(widget)
        details.addStretch()
        status.addLayout(details)
        self.node_feedback = label("", "hint", True)
        status.addWidget(self.node_feedback)
        layout.addWidget(node)

        relay_card, relay_body = panel()
        relay_body.addWidget(label("PC 中继", "section"))
        relay_body.addWidget(label("填写运行中的中继地址和 Edge 接入密钥。清空地址并保存可断开连接。", "muted", True))
        relay_form = QFormLayout()
        relay = service.settings.relay
        self.relay_url = QLineEdit(relay.url)
        self.relay_url.setPlaceholderText("http://127.0.0.1:8766")
        self.relay_token = QLineEdit(relay.token)
        self.relay_token.setEchoMode(QLineEdit.EchoMode.Password)
        field(relay_form, "中继地址", self.relay_url)
        field(relay_form, "Edge 接入密钥", self.relay_token)
        relay_body.addLayout(relay_form)
        relay_save = primary("保存中继设置")
        relay_save.clicked.connect(self.save_relay)
        relay_body.addWidget(relay_save, 0, Qt.AlignmentFlag.AlignLeft)
        self.relay_message = label("", "muted", True)
        relay_body.addWidget(self.relay_message)
        layout.addWidget(relay_card)

        registration, reg = panel()
        reg.addWidget(label("使用 PC Manager 接入码注册", "section"))
        reg.addWidget(label("管理员签发 Edge 接入码后，在尚未写入事件的新节点上使用。", "muted", True))
        form = QFormLayout()
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("https://cloud.example.com")
        self.endpoint.setText((service.settings.enrollment or {}).get("cloud_base_url", ""))
        self.enrollment_code = QLineEdit()
        self.enrollment_code.setEchoMode(QLineEdit.EchoMode.Password)
        field(form, "Cloud 地址", self.endpoint)
        field(form, "一次性接入码", self.enrollment_code)
        reg.addLayout(form)
        self.join = primary("注册节点")
        self.join.clicked.connect(self.enroll)
        reg.addWidget(self.join, 0, Qt.AlignmentFlag.AlignLeft)
        self.join_message = label("", "muted", True)
        reg.addWidget(self.join_message)
        layout.addWidget(registration)

        mqtt_card, mqtt_body = panel()
        mqtt_body.addWidget(label("MQTT 连接", "section"))
        mqtt_body.addWidget(label("填写管理员分配的 Broker。保存后重新打开节点应用连接设置。", "muted", True))
        broker = QFormLayout()
        settings = service.settings.values["mqtt"]
        self.host = QLineEdit(settings["host"])
        self.host.setPlaceholderText("broker.example.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(settings["port"])
        self.tls = QCheckBox("使用 TLS")
        self.tls.setChecked(settings["tls"])
        field(broker, "Broker 主机", self.host)
        field(broker, "Broker 端口", self.port)
        mqtt_body.addLayout(broker)
        mqtt_body.addWidget(self.tls)
        save = primary("保存连接配置")
        save.clicked.connect(self.save_connection)
        self.connection_message = label("", "muted", True)
        mqtt_body.addWidget(save, 0, Qt.AlignmentFlag.AlignLeft)
        mqtt_body.addWidget(self.connection_message)
        layout.addWidget(mqtt_card)
        layout.addStretch()
        shell.addWidget(within_scroll(contents))

    def refresh(self):
        state = self.service.get_state()
        settings = self.service.settings
        saved = settings.values.get("enrollment") or {}
        name = getattr(settings, "instance_name", "default") or "default"
        self.identity.setText(
            f"实例  {name}\n设备 ID  {settings.values['device_id']}\n"
            f"摄像头 ID  {settings.values['camera_id']}\n住户 ID  {settings.values['resident_id']}\n"
            f"Cloud 注册  {'已登记' if saved else '待注册'}    MQTT  {CLOUD_STATE.get(state['cloud'], state['cloud'])}"
            f"\nPC 中继  {RELAY_STATE[state['relay']]}"
            f"\n运行版本  {VERSION}    当前模型  {state['model']}    MQTT 待发  {state['pending']}"
            + (f"\n登记名称  {saved['name']}" if saved else "")
        )
        allowed = not saved and not self.enrolling
        self.join.setEnabled(allowed)
        self.endpoint.setEnabled(allowed)
        self.enrollment_code.setEnabled(allowed)
        if saved and not self.join_message.text():
            self.join_message.setText("此节点已登记。如需绑定另一设备，可新开一个 Edge 实例。")

    def copy(self):
        QApplication.clipboard().setText(self.identity.text())
        self.node_feedback.setText("已复制设备身份和运行状态。")

    def save_connection(self):
        try:
            self.service.settings.set_mqtt(dict(host=self.host.text().strip(), port=self.port.value(),
                                                tls=self.tls.isChecked()))
        except (OSError, ValueError) as error:
            self.connection_message.setText(str(error))
            return
        self.audit("保存连接", "更新 MQTT 地址、端口与 TLS 设置")
        self.connection_message.setText("连接配置已保存。关闭后重新打开此节点以应用。")

    def save_relay(self):
        previous = self.service.settings.relay
        try:
            relay = self.service.settings.set_relay(self.relay_url.text(), self.relay_token.text())
        except (OSError, ValueError) as error:
            self.relay_message.setText(str(error))
            return
        self.relay_url.setText(relay.url)
        self.relay_token.setText(relay.token)
        if relay != previous and not self.service.enrollment_restart_required:
            self.service.update_state(relay="connecting" if relay.url else "disabled")
        self.audit("保存中继设置", "已设置 PC 中继" if relay.url else "已停用 PC 中继")
        self.service.relay.wake()
        self.relay_message.setText("已保存。连接结果显示在上方运行状态。")
        self.refresh()

    def enroll(self):
        endpoint, code = self.endpoint.text().strip(), self.enrollment_code.text().strip()
        if not endpoint or not code:
            self.join_message.setText("请填写 Cloud 地址及一次性接入码。")
            (self.endpoint if not endpoint else self.enrollment_code).setFocus()
            return
        self.enrolling = True
        self.join.setEnabled(False)
        self.join.setText("正在注册…")
        self.join_message.clear()
        self.enrollment_code.clear()
        job = BackgroundWork(lambda: self.service.enroll(endpoint, code))
        job.signals.finished.connect(self.enroll_complete)
        self.jobs.start(job)

    def enroll_complete(self, result, error):
        self.enrolling = False
        self.join.setText("注册节点")
        self.join.setEnabled(error is not None)
        if error:
            self.join_message.setText(f"注册失败。{error}")
            self.refresh()
            return
        self.audit("注册节点", "保存 Cloud 返回的设备身份")
        self.join_message.setText("节点已注册。关闭并重新打开当前实例后，使用新身份连接。")
        self.refresh()


class ActivityPage(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.start, self.end = date_range_controls(layout, 29)
        self.rows = []
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setAccessibleName("搜索操作记录")
        self.search.setPlaceholderText("搜索操作、账户或详情")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.operation = QComboBox()
        self.operation.setAccessibleName("操作类型")
        for title in ("全部类型", "登录", "退出", "编辑账户", "编辑监护资料", "打开实例", "注册节点", "保存设置", "保存连接", "保存中继设置"):
            self.operation.addItem(title)
        filters.addWidget(self.operation)
        reload_button = QPushButton("刷新")
        reload_button.clicked.connect(self.refresh)
        filters.addWidget(reload_button)
        export = QPushButton("导出记录")
        export.clicked.connect(self.export)
        filters.addWidget(export)
        layout.addLayout(filters)
        self.status = label("", "muted", True)
        layout.addWidget(self.status)
        self.table = table(["时间", "本机账户", "操作", "详情"])
        self.table.setAccessibleName("本机操作记录")
        layout.addWidget(self.table)
        self.search.textChanged.connect(self.refresh)
        self.operation.currentIndexChanged.connect(self.refresh)
        self.start.dateChanged.connect(self.refresh)
        self.end.dateChanged.connect(self.refresh)

    def refresh(self):
        try:
            begin, end = dates(self.start, self.end)
            operation = self.operation.currentText() if self.operation.currentIndex() else ""
            rows = self.store.activities(self.search.text().strip(), start=begin, end=end, operation=operation)
        except (sqlite3.Error, ValueError) as error:
            self.rows = []
            fill(self.table, [])
            self.status.setText(str(error) if isinstance(error, ValueError) else "无法读取记录，请点击「刷新」重试。")
            return
        self.rows = [[time_label(row["created_at"]), row["operator"], row["operation"], row["message"]] for row in rows]
        fill(self.table, self.rows)
        self.status.setText(f"显示 {len(rows)} 条记录，最多 500 条" if rows else "暂无符合条件的操作。")

    def export(self):
        try:
            if csv_save(self, "fall-jepa-activity.csv", ("时间", "本机账户", "操作", "详情"), self.rows):
                self.status.setText("已导出当前操作记录。")
        except OSError:
            self.status.setText("无法保存，请选择可写入的位置。")
