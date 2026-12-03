"""Connection, alarm handling and event review dialogs."""

from threading import Event

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit,
    QScrollArea, QVBoxLayout, QWidget,
)

from pc_manager.client import ConnectionConfig

from .media import VideoPanel
from .widgets import (
    OPERATORS, RESULT, STATUS, RiskCurve, button, combo, label, local_time, panel,
    pct, risk_badge,
)


class FormField:
    """Label, input, and inline hint/error in a single form row."""

    def __init__(self, form, title, input_widget, *, hint="", trailing=None):
        self.control = input_widget
        input_widget.setAccessibleName(title)
        name = label(title)
        name.setBuddy(input_widget)
        name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        name.setContentsMargins(0, 8, 0, 0)
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        if trailing is None:
            layout.addWidget(input_widget)
        else:
            controls = QHBoxLayout()
            controls.setSpacing(8)
            controls.addWidget(input_widget, 1)
            controls.addWidget(trailing)
            layout.addLayout(controls)
        self.hint = hint
        if hint:
            description = label(hint, "muted")
            description.setWordWrap(True)
            layout.addWidget(description)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        form.addRow(name, row)
        self.set_error("")
        if isinstance(input_widget, QLineEdit):
            input_widget.textEdited.connect(lambda: self.set_error(""))
        elif isinstance(input_widget, QPlainTextEdit):
            input_widget.textChanged.connect(lambda: self.set_error(""))

    def set_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))
        self.control.setAccessibleDescription(text or self.hint)
        if self.control.property("invalid") != bool(text):
            self.control.setProperty("invalid", bool(text))
            self.control.style().unpolish(self.control)
            self.control.style().polish(self.control)


def form_dialog(parent, title, fields, *, submit="提交", hint="", validate=None):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(445)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.addWidget(label(title, "section"))
    if hint:
        description = label(hint, "muted")
        description.setWordWrap(True)
        layout.addWidget(description)
    form = QFormLayout()
    entries = {field: FormField(form, name, field) for name, field in fields}
    layout.addLayout(form)

    def accept():
        error = validate() if validate else None
        if not error:
            dialog.accept()
        else:
            field, message = error
            entries[field].set_error(message)
            field.setFocus()

    controls = QHBoxLayout()
    controls.addStretch()
    controls.addWidget(button("取消", dialog.reject))
    primary = button(submit, accept, primary=True)
    primary.setDefault(True)
    controls.addWidget(primary)
    layout.addLayout(controls)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return accepted


def alarm_rule_dialog(parent, rule=None):
    """Create/edit an alarm rule. Returns the payload dict, or None when cancelled."""
    rule = rule or {}
    dialog = QDialog(parent)
    dialog.setWindowTitle("编辑告警规则" if rule else "新建告警规则")
    dialog.setMinimumWidth(470)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.addWidget(label("编辑告警规则" if rule else "新建告警规则", "section"))
    hint = label("触发等级与最小风险决定是否产生告警；冷却抑制重复；持续与升级秒数可留空。", "muted")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    form = QFormLayout()

    name = QLineEdit(str(rule.get("name") or ""))
    level = QComboBox()
    level.addItems(["CRITICAL", "WARNING"])
    level.setCurrentText(rule.get("risk_level") or "CRITICAL")
    min_risk = QLineEdit(str(rule.get("min_risk", 0.7)))
    cooldown = QLineEdit(str(rule.get("cooldown_seconds", 300)))
    sustained = QLineEdit("" if rule.get("sustained_seconds") is None else str(rule.get("sustained_seconds")))
    hit_ratio = QLineEdit(str(rule.get("sustained_min_hit_ratio", 1.0)))
    escalate = QLineEdit("" if rule.get("escalate_after_seconds") is None else str(rule.get("escalate_after_seconds")))
    status = QComboBox()
    status.addItems(["ACTIVE", "INACTIVE"])
    status.setCurrentText(rule.get("status") or "ACTIVE")

    entries = {
        "name": FormField(form, "规则名称", name),
        "risk_level": FormField(form, "触发等级", level, hint="WARNING 预警 / CRITICAL 高危"),
        "min_risk": FormField(form, "最小风险 (0–1)", min_risk),
        "cooldown_seconds": FormField(form, "冷却秒数", cooldown, hint="同设备同等级在该时间内不重复告警"),
        "sustained_seconds": FormField(form, "持续秒数（可空）", sustained),
        "sustained_min_hit_ratio": FormField(form, "达标占比 (0–1，1=严格)", hit_ratio, hint="窗口内达到最小风险的采样占比阈值"),
        "escalate_after_seconds": FormField(form, "升级秒数（可空）", escalate),
        "status": FormField(form, "状态", status),
    }
    layout.addLayout(form)

    result = {}

    def parse(field, text, *, allow_empty=False, integer=True, high=86400):
        raw = text.strip()
        if not raw:
            return None if allow_empty else (field, "请填写数值")
        try:
            value = int(raw) if integer else float(raw)
        except ValueError:
            return field, "请填写数字"
        if not 0 <= value <= high:
            return field, f"取值需在 0–{high} 之间"
        return value

    def accept():
        if not name.text().strip():
            entries["name"].set_error("请填写规则名称")
            name.setFocus()
            return
        risk = parse("min_risk", min_risk.text(), integer=False, high=1)
        if isinstance(risk, tuple):
            entries["min_risk"].set_error(risk[1])
            return
        cd = parse("cooldown_seconds", cooldown.text())
        if isinstance(cd, tuple):
            entries["cooldown_seconds"].set_error(cd[1])
            return
        sus = parse("sustained_seconds", sustained.text(), allow_empty=True, high=3600)
        if isinstance(sus, tuple):
            entries["sustained_seconds"].set_error(sus[1])
            return
        esc = parse("escalate_after_seconds", escalate.text(), allow_empty=True)
        if isinstance(esc, tuple):
            entries["escalate_after_seconds"].set_error(esc[1])
            return
        ratio = parse("sustained_min_hit_ratio", hit_ratio.text(), integer=False, high=1)
        if isinstance(ratio, tuple):
            entries["sustained_min_hit_ratio"].set_error(ratio[1])
            return
        result["payload"] = {
            "name": name.text().strip(),
            "risk_level": level.currentText(),
            "min_risk": risk,
            "cooldown_seconds": cd,
            "sustained_seconds": sus,
            "sustained_min_hit_ratio": ratio,
            "escalate_after_seconds": esc,
            "status": status.currentText(),
        }
        dialog.accept()

    controls = QHBoxLayout()
    controls.addStretch()
    controls.addWidget(button("取消", dialog.reject))
    primary = button("保存", accept, primary=True)
    primary.setDefault(True)
    controls.addWidget(primary)
    layout.addLayout(controls)

    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return result.get("payload") if accepted else None


def app_release_dialog(parent):
    """Register a new app release. Returns the payload dict, or None when cancelled."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("注册 App 版本")
    dialog.setMinimumWidth(520)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.addWidget(label("注册 App 版本", "section"))
    hint = label("登记后为草稿（DRAFT），需再执行「发布」客户端才会拿到更新；版本号形如 1.2.0，sha256 为 64 位十六进制。", "muted")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    form = QFormLayout()

    platform = QComboBox()
    platform.addItems(["ANDROID", "IOS", "HARMONYOS"])
    channel = QComboBox()
    channel.addItems(["STABLE", "BETA"])
    version = QLineEdit("1.0.0")
    build = QLineEdit("1")
    artifact = QLineEdit("")
    digest = QLineEdit("")
    size = QLineEdit("")
    min_supported = QLineEdit("")
    min_os = QLineEdit("")
    force = QComboBox()
    force.addItems(["否", "是"])
    notes = QLineEdit("")

    entries = {
        "platform": FormField(form, "平台", platform),
        "channel": FormField(form, "渠道", channel),
        "version": FormField(form, "版本号", version, hint="x.y.z，例如 1.0.1"),
        "build_number": FormField(form, "构建号", build),
        "artifact_url": FormField(form, "下载地址", artifact, hint="APK 的 HTTPS 下载地址"),
        "sha256": FormField(form, "SHA256", digest, hint="64 位十六进制，用于校验下载"),
        "size_bytes": FormField(form, "字节大小", size),
        "min_supported_version": FormField(form, "最低支持版本（可空）", min_supported),
        "min_os_version": FormField(form, "最低系统版本（可空）", min_os),
        "force_update": FormField(form, "强制更新", force),
        "release_notes": FormField(form, "更新说明（可空）", notes),
    }
    layout.addLayout(form)
    result = {}

    def accept():
        payload = {}
        if not artifact.text().strip():
            entries["artifact_url"].set_error("请填写下载地址")
            return
        if len(digest.text().strip()) != 64 or any(c not in "0123456789abcdefABCDEF" for c in digest.text().strip()):
            entries["sha256"].set_error("SHA256 需为 64 位十六进制")
            return
        try:
            build_number = int(build.text().strip())
            size_bytes = int(size.text().strip())
        except ValueError:
            entries["build_number"].set_error("构建号与字节大小需为整数")
            return
        if build_number < 1 or size_bytes < 1:
            entries["build_number"].set_error("构建号与字节大小需为正整数")
            return
        parts = version.text().strip().split(".")
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            entries["version"].set_error("版本号需为 x.y.z")
            return
        payload.update(
            platform=platform.currentText(),
            channel=channel.currentText(),
            version=version.text().strip(),
            build_number=build_number,
            artifact_url=artifact.text().strip(),
            sha256=digest.text().strip().lower(),
            size_bytes=size_bytes,
            release_notes=notes.text().strip() or None,
            force_update=force.currentText() == "是",
            min_supported_version=min_supported.text().strip() or None,
            min_os_version=min_os.text().strip() or None,
        )
        result["payload"] = payload
        dialog.accept()

    controls = QHBoxLayout()
    controls.addStretch()
    controls.addWidget(button("取消", dialog.reject))
    primary = button("注册", accept, primary=True)
    primary.setDefault(True)
    controls.addWidget(primary)
    layout.addLayout(controls)

    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return result.get("payload") if accepted else None


def family_account_dialog(parent, residents):
    """Create a family account bound to a resident. Returns payload dict or None."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("新建家属账号")
    dialog.setMinimumWidth(500)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.addWidget(label("新建家属账号并绑定住户", "section"))
    hint = label("机构管理员直接创建家属账号；创建后该家属登录 App 即可查看绑定住户的数据。密码至少 8 位且含字母和数字。", "muted")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    form = QFormLayout()

    resident = QComboBox()
    for item in residents:
        resident.addItem(
            f'{item.get("name")} · {item.get("room_name") or item.get("room_id") or ""}',
            item.get("resident_id"),
        )
    username = QLineEdit("")
    password = QLineEdit("")
    password.setEchoMode(QLineEdit.EchoMode.Password)
    display = QLineEdit("")
    email = QLineEdit("")
    relation = QComboBox()
    relation.addItems(["FAMILY", "RELATIVE", "GUARDIAN"])

    entries = {
        "resident": FormField(form, "绑定住户", resident),
        "username": FormField(form, "登录账号", username),
        "password": FormField(form, "初始密码", password),
        "display": FormField(form, "显示名称（可空）", display),
        "email": FormField(form, "邮箱（选填，用于接收告警）", email),
        "relation": FormField(form, "关系", relation),
    }
    layout.addLayout(form)
    result = {}

    def accept():
        rid = resident.currentData()
        if not rid:
            entries["resident"].set_error("请先选择住户（确保已加载监护对象）")
            return
        if not username.text().strip():
            entries["username"].set_error("请填写登录账号")
            return
        pwd = password.text()
        if len(pwd) < 8 or not any(c.isalpha() for c in pwd) or not any(c.isdigit() for c in pwd):
            entries["password"].set_error("至少 8 位，且需同时包含字母和数字")
            return
        email_text = email.text().strip()
        if email_text and "@" not in email_text:
            entries["email"].set_error("邮箱格式不正确")
            return
        result["payload"] = {
            "resident_id": rid,
            "username": username.text().strip(),
            "password": pwd,
            "display_name": display.text().strip() or None,
            "email": email_text or None,
            "relation": relation.currentText(),
        }
        dialog.accept()

    controls = QHBoxLayout()
    controls.addStretch()
    controls.addWidget(button("取消", dialog.reject))
    primary = button("创建", accept, primary=True)
    primary.setDefault(True)
    controls.addWidget(primary)
    layout.addLayout(controls)

    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return result.get("payload") if accepted else None


class ConnectionDialog(QDialog):
    def __init__(self, window, config, load_error, *, prefer_cloud=False, prefer_mode=None,
                 relay=None, relay_error=None, required=True, notice=""):
        super().__init__(window)
        self.window = window
        self.load_error = load_error
        self.relay = relay
        self.relay_error = relay_error
        self.required = required
        self.canceled = Event()
        self.pending = False
        self.setWindowTitle("Fall-JEPA Manager · 连接设置" if required else "切换连接")
        self.setMinimumWidth(627)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Fall-JEPA Manager", "brand"))
        layout.addWidget(label("连接设置" if required else "切换连接", "title"))

        frame, controls = panel(margin=16, spacing=8)
        environment_form = QFormLayout()
        self.environment = combo([("edge", "真实联通 · 本机 Edge 中继"), ("cloud", "真实联通 · Cloud"), ("local", "演示模式")])
        self.environment.setCurrentIndex(self.environment.findData(prefer_mode or ("cloud" if prefer_cloud else "edge")))
        FormField(environment_form, "数据来源", self.environment)
        controls.addLayout(environment_form)
        self.environment_hint = label("", "muted")
        self.environment_hint.setWordWrap(True)
        controls.addWidget(self.environment_hint)
        layout.addWidget(frame)

        self.addresses = QWidget()
        addresses_form = QFormLayout(self.addresses)
        addresses_form.setContentsMargins(0, 0, 0, 0)
        addresses_form.setVerticalSpacing(10)
        self.base = QLineEdit(config.base_url if config else "")
        self.base.setPlaceholderText("https://test.example.org")
        self.ws = QLineEdit(config.ws_url if config else "")
        self.ws.setPlaceholderText("wss://test.example.org/api/v1/ws/stream")
        self.base_field = FormField(addresses_form, "REST 地址", self.base)
        self.ws_field = FormField(addresses_form, "WebSocket 地址", self.ws, hint="可留空，应用将根据 REST 地址生成。")
        self.base.editingFinished.connect(self.check_base)
        self.ws.editingFinished.connect(self.check_ws)
        layout.addWidget(self.addresses)

        self.credentials = QWidget()
        form = QFormLayout(self.credentials)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(10)
        self.username = QLineEdit()
        self.username.setPlaceholderText("请输入账号")
        self.password = QLineEdit()
        self.password.setPlaceholderText("请输入密码")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.reveal = button("显示", self.toggle_password)
        self.reveal.setCheckable(True)
        self.reveal.setAutoDefault(False)
        self.reveal.setAccessibleName("显示密码")
        self.username_field = FormField(form, "账号", self.username)
        self.password_field = FormField(form, "密码", self.password, trailing=self.reveal)
        self.fields = self.base_field, self.ws_field, self.username_field, self.password_field
        layout.addWidget(self.credentials)
        self.support = label("", "muted")
        self.support.setWordWrap(True)
        layout.addWidget(self.support)
        self.message = label("", "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel = button("退出应用" if required else "取消", self.reject)
        self.cancel.setAutoDefault(False)
        buttons.addWidget(self.cancel)
        self.login = button("登录", self.submit, primary=True)
        self.login.setDefault(True)
        buttons.addWidget(self.login)
        layout.addLayout(buttons)
        self.environment.currentIndexChanged.connect(self.switch_environment)
        self.switch_environment()
        if notice:
            self.set_message(notice, "muted")
        self.finished.connect(self.finish)

    @property
    def cloud_mode(self):
        return self.environment.currentData() == "cloud"

    @property
    def relay_mode(self):
        return self.environment.currentData() == "edge"

    def switch_environment(self):
        self.addresses.setVisible(self.cloud_mode)
        self.credentials.setVisible(not self.relay_mode)
        if self.relay_mode:
            self.environment_hint.setText("接收 Edge 实际上报的设备状态、画面、告警和录像。")
            self.support.setText(f"本机 Edge 中继  {self.relay.base_url}" if self.relay else "本机 Edge 中继尚未启动。")
            self.set_message(str(self.relay_error or ""), "error")
        elif self.cloud_mode:
            self.environment_hint.setText("连接所填 Cloud 服务，工作台显示该账号获准访问的机构数据。")
            self.support.setText("机构账号由管理员开通。忘记账号或密码时，请联系机构管理员。")
            self.set_message(self.load_error or "", "error")
        else:
            self.environment_hint.setText("启动本机演示服务，使用演示画面、告警和机构数据。")
            self.support.setText("请使用交接说明中的临时机构测试账号。")
            self.set_message("", "muted")
        self.username.clear()
        self.password.clear()
        self.reveal.setChecked(False)
        self.toggle_password(False)
        for field in self.fields:
            field.set_error("")
        self.set_pending(False)
        if self.relay_mode:
            (self.login if self.relay else self.environment).setFocus()
        else:
            (self.base if self.cloud_mode and not self.base.text() else self.username).setFocus()

    def toggle_password(self, shown):
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)
        self.reveal.setText("隐藏" if shown else "显示")
        self.reveal.setAccessibleName("隐藏密码" if shown else "显示密码")

    def set_message(self, text, kind):
        self.message.setProperty("kind", kind)
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def set_pending(self, pending):
        self.pending = pending
        for widget in (
            self.base, self.ws, self.username, self.password, self.reveal,
            self.login, self.environment,
        ):
            widget.setEnabled(not pending)
        if self.relay_mode:
            self.login.setEnabled(bool(self.relay) and not pending)
            self.login.setText("正在连接…" if pending else "连接 Edge 中继")
        else:
            self.login.setText("正在登录…" if pending else "登录")
        self.cancel.setText("退出应用" if self.required else "取消连接" if pending else "取消")

    def check_base(self):
        if self.cloud_mode and self.base.text().strip():
            try:
                ConnectionConfig(self.base.text().strip())
            except ValueError as exc:
                self.base_field.set_error(str(exc))

    def check_ws(self):
        base, ws = self.base.text().strip(), self.ws.text().strip()
        if self.cloud_mode and base and ws and not self.base_field.error.text():
            try:
                ConnectionConfig(base, ws)
            except ValueError as exc:
                self.ws_field.set_error(str(exc))

    def submit(self):
        if self.pending or self.window.busy:
            return
        if self.relay_mode:
            if self.relay:
                self.set_pending(True)
                self.set_message("正在连接本机 Edge 中继…", "muted")
                self.window.open_relay(canceled=self.canceled, on_success=self.accept, on_error=self.connection_failed)
            return
        base, ws = self.base.text().strip(), self.ws.text().strip()
        username, password = self.username.text().strip(), self.password.text()
        errors = {}
        config = None
        if self.cloud_mode:
            try:
                ConnectionConfig(base)
            except ValueError as exc:
                errors[self.base] = "请输入 REST 服务地址。" if not base else str(exc)
            if self.base not in errors:
                try:
                    config = ConnectionConfig(base, ws)
                except ValueError as exc:
                    errors[self.ws] = str(exc)
        if not username:
            errors[self.username] = "请输入账号。"
        if not password:
            errors[self.password] = "请输入密码。"
        for field in self.fields:
            field.set_error(errors.get(field.control, ""))
        if errors:
            self.set_message("", "muted")
            next(iter(errors)).setFocus()
            return
        self.set_pending(True)
        self.set_message("正在验证账号并同步机构数据…", "muted")
        self.window.open_connection(
            config, username, password, demo=not self.cloud_mode, canceled=self.canceled,
            on_success=self.accept, on_error=self.connection_failed,
        )

    def connection_failed(self, message):
        if self.canceled.is_set():
            return
        self.set_pending(False)
        self.set_message(message, "error")
        if "AUTH_INVALID_CREDENTIALS" in message:
            self.password.clear()
            self.reveal.setChecked(False)
            self.toggle_password(False)
            self.password.setFocus()
            self.password_field.set_error("账号或密码有误。请核对账号后重新输入密码。")

    def finish(self, result):
        if result != QDialog.DialogCode.Accepted:
            self.canceled.set()
        self.password.clear()


def copyable(text, kind=""):
    widget = label(text, kind)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    return widget


class EventDialog(QDialog):
    def __init__(self, parent, event, alarm, back_label="返回列表"):
        super().__init__(parent)
        self.window = parent
        self.controller = parent.controller
        self.event_id = event["event_id"]
        self.closed = False
        self.relay_mode = getattr(parent, "relay_mode", False)
        self.has_video = (event.get("video_available") is True if self.relay_mode
                          else event.get("video_available") is not False)
        self.feedback_pending = False
        self.result_code = event.get("result") or "UNKNOWN"
        self.result_notes = event.get("notes") or ""
        self.setWindowTitle("事件详情")
        self.resize(1010, 735)
        self.setMinimumSize(790, 555)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        heading = QHBoxLayout()
        back = button(back_label, self.reject)
        back.setAutoDefault(False)
        heading.addWidget(back)
        heading.addWidget(label("事件详情", "section"))
        heading.addStretch()
        heading.addWidget(risk_badge(event.get("risk_level")))
        layout.addLayout(heading)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName("事件证据与处置信息")
        content = QWidget()
        content.setObjectName("workspace")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 5, 0)
        content_layout.setSpacing(12)
        content_layout.addWidget(label(event.get("room_name") or event.get("camera_name") or "跌倒风险事件", "title"))
        content_layout.addWidget(copyable(self.event_id, "muted"))

        overview, overview_layout = panel(margin=13, spacing=6)
        metadata = QGridLayout()
        metadata.setHorizontalSpacing(20)
        metadata.setVerticalSpacing(5)
        for index, (caption, value) in enumerate((
            ("发生时间（本地）", local_time(event.get("created_at"), "%Y-%m-%d %H:%M:%S")),
            ("监护对象", event.get("resident_name") or "—"),
            ("摄像头", event.get("camera_name") or event.get("camera_id") or "—"),
            ("模型版本", event.get("model_version") or "—"),
        )):
            row, column = divmod(index, 2)
            metadata.addWidget(label(caption, "muted"), row, 2 * column)
            metadata.addWidget(copyable(value), row, 2 * column + 1)
        metadata.setColumnStretch(1, 1)
        metadata.setColumnStretch(3, 1)
        overview_layout.addLayout(metadata)
        content_layout.addWidget(overview)

        body = QHBoxLayout()
        body.setSpacing(12)
        media_hint = "此事件暂未提供录像。"
        if self.has_video:
            media_hint = "此事件附有 Edge 录像。" if self.relay_mode else "获取授权后可播放事件录像。"
        self.media = VideoPanel(media_hint, heading="事件录像")
        self.replay_button = button("加载事件回放", self.play, primary=True)
        self.replay_button.setEnabled(self.has_video)
        self.media.widget.layout().addWidget(self.replay_button)
        body.addWidget(self.media.widget, 6)
        review, details = panel(margin=13)
        details.addWidget(label(f"风险曲线  ·  {pct(event.get('risk'))}", "section"))
        details.addWidget(RiskCurve(event.get("risk_curve") or []))
        if alarm or event.get("alarm_id"):
            status = (alarm or {}).get("status")
            details.addWidget(label(f"关联告警  ·  {STATUS.get(status, '状态待同步')}", "section"))
            details.addWidget(copyable((alarm or {}).get("alarm_id") or event["alarm_id"], "muted"))
        details.addWidget(label("处置时间线", "section"))
        self.add_timeline(details, (alarm or {}).get("timeline") or event.get("timeline") or [])
        body.addWidget(review, 5)
        content_layout.addLayout(body)

        self.add_feedback(content_layout)
        content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        back.setFocus()
        self.finished.connect(self.finish)

    def add_timeline(self, layout, entries):
        if not entries:
            layout.addWidget(label("暂无处置记录", "muted"))
            return
        steps = QGridLayout()
        steps.setHorizontalSpacing(10)
        steps.setVerticalSpacing(9)
        steps.setColumnStretch(1, 1)
        for row, step in enumerate(sorted(entries, key=lambda entry: entry.get("created_at") or 0)):
            time = label(local_time(step.get("created_at"), "%H:%M:%S"), "muted")
            time.setAlignment(Qt.AlignmentFlag.AlignTop)
            steps.addWidget(time, row, 0)
            state = STATUS.get(step.get("status"), step.get("status") or "未知状态")
            name = self.window.user_name(step["handler_user_id"]) if step.get("handler_user_id") else ""
            summary = f"{state}  ·  {name}" if name else state
            if step.get("notes"):
                summary += f"\n{step['notes']}"
            steps.addWidget(copyable(summary), row, 1)
        layout.addLayout(steps)

    def add_feedback(self, container):
        frame, layout = panel(margin=13, spacing=8)
        container.addWidget(frame)
        title = QHBoxLayout()
        title.addWidget(label("人工复核", "section"))
        title.addStretch()
        self.edit = button("编辑人工反馈", self.open_feedback)
        self.edit.setVisible(self.window.role in OPERATORS)
        title.addWidget(self.edit)
        layout.addLayout(title)
        self.result = copyable("")
        layout.addWidget(self.result)
        self.update_result()
        self.feedback_message = label("", "success")
        self.feedback_message.setWordWrap(True)
        self.feedback_message.hide()
        layout.addWidget(self.feedback_message)
        self.editor = QWidget()
        editor = QVBoxLayout(self.editor)
        editor.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.decision = combo(RESULT.items())
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(80)
        FormField(form, "人工标签", self.decision)
        self.notes_field = FormField(form, "备注", self.notes, hint="可选，最多 2000 字。")
        editor.addLayout(form)
        controls = QHBoxLayout()
        controls.addStretch()
        self.cancel_feedback = button("取消编辑", self.close_feedback)
        controls.addWidget(self.cancel_feedback)
        self.save_feedback = button("保存人工反馈", self.submit_feedback, primary=True)
        controls.addWidget(self.save_feedback)
        editor.addLayout(controls)
        layout.addWidget(self.editor)
        self.editor.hide()
        self.decision.currentIndexChanged.connect(self.refresh_save_button)
        self.notes.textChanged.connect(self.refresh_save_button)

    def feedback_status(self, text, kind):
        self.feedback_message.setProperty("kind", kind)
        self.feedback_message.style().unpolish(self.feedback_message)
        self.feedback_message.style().polish(self.feedback_message)
        self.feedback_message.setText(text)
        self.feedback_message.setVisible(bool(text))

    def update_result(self):
        summary = RESULT.get(self.result_code, "待确认")
        if self.result_notes:
            summary += f"\n{self.result_notes}"
        self.result.setText(summary)

    def open_feedback(self):
        self.decision.setCurrentIndex(max(0, self.decision.findData(self.result_code)))
        self.notes.setPlainText(self.result_notes)
        self.notes_field.set_error("")
        self.feedback_status("", "muted")
        self.editor.show()
        self.edit.hide()
        self.refresh_save_button()
        self.decision.setFocus()

    def close_feedback(self):
        self.editor.hide()
        self.edit.show()
        self.feedback_status("", "muted")
        self.edit.setFocus()

    def refresh_save_button(self):
        changed = (self.decision.currentData(), self.notes.toPlainText().strip()) != (self.result_code, self.result_notes)
        self.save_feedback.setEnabled(changed and not self.feedback_pending)

    def set_feedback_pending(self, pending):
        self.feedback_pending = pending
        self.decision.setEnabled(not pending)
        self.notes.setEnabled(not pending)
        self.cancel_feedback.setEnabled(not pending)
        self.save_feedback.setText("正在保存…" if pending else "保存人工反馈")
        self.refresh_save_button()

    def submit_feedback(self):
        result, notes = self.decision.currentData(), self.notes.toPlainText().strip()
        if self.feedback_pending or (result, notes) == (self.result_code, self.result_notes):
            return
        if len(notes) > 2000:
            self.notes_field.set_error("请将备注缩短至 2000 字以内。")
            self.notes.setFocus()
            return
        self.set_feedback_pending(True)
        self.feedback_status("正在保存人工反馈…", "muted")
        self.window.run(
            lambda: self.controller.feedback(self.event_id, result, notes),
            self.feedback_saved, self.feedback_failed, locked=False,
        )

    def feedback_saved(self, data):
        if self.closed:
            return
        self.result_code = data.get("result") or "UNKNOWN"
        self.result_notes = data.get("notes") or ""
        self.update_result()
        self.set_feedback_pending(False)
        self.close_feedback()
        self.feedback_status("人工反馈已保存。", "success")

    def feedback_failed(self, message):
        if not self.closed:
            self.set_feedback_pending(False)
            self.feedback_status(message, "error")

    def play(self):
        self.replay_button.setEnabled(False)
        self.replay_button.setText("正在获取授权…")
        self.media.message.setText("正在请求录像地址…")
        self.window.run(
            lambda: self.controller.cloud.event_video(self.event_id),
            self.play_url, self.play_failed, locked=False,
        )

    def reset_play_action(self):
        self.replay_button.setEnabled(self.has_video)
        self.replay_button.setText("重新获取回放")

    def play_url(self, data):
        if not self.closed:
            self.reset_play_action()
            self.media.load(data.get("url"))

    def play_failed(self, message):
        if not self.closed:
            self.reset_play_action()
            self.media.message.setText(message)

    def finish(self, _):
        self.closed = True
        self.media.stop()


def resolution(parent):
    result = combo([("", "请选择处置结果"), *RESULT.items()])
    notes = QPlainTextEdit()
    notes.setFixedHeight(78)

    def validate():
        if not result.currentData():
            return result, "请选择一个处置结果。"
        if len(notes.toPlainText().strip()) > 2000:
            return notes, "请将备注缩短至 2000 字以内。"
        return None

    if form_dialog(
        parent, "关闭告警", [("处置结果", result), ("备注（可选）", notes)],
        submit="确认关闭告警", hint="所填处置结果将记录在该告警的时间线中。",
        validate=validate,
    ):
        return {"result": result.currentData(), "notes": notes.toPlainText().strip()}
    return None
