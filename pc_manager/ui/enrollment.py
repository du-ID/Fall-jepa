"""Cloud-authorized Mobile and Edge enrollment for institutional operators."""

from time import time_ns

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from .clipboard import CopyButton
from .dialogs import form_dialog
from .widgets import ADMINS, ROLE, DataTable, TableCell, button, combo, label, local_time


TARGET_NAMES = {"MOBILE": "移动端", "EDGE": "Edge 设备"}
STATUS_NAMES = {"PENDING": "待接入", "REDEEMED": "已接入", "REVOKED": "已撤销", "EXPIRED": "已过期"}


class EnrollmentPage(QWidget):
    def __init__(self, window):
        super().__init__(objectName="workspace")
        self.window = window
        self.controller = None
        self.records = {}
        self.signature = None
        self.requested = False
        self.loading = False
        self.error = ""
        self.code_dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        description = label(
            "为移动端或 Edge 生成一次性接入码。对方使用接入码登记后，Cloud 将关联结果返回此列表。",
            "muted",
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        actions = QHBoxLayout()
        self.issue = button("生成接入码", self.create, primary=True)
        self.reload = button("刷新接入状态", self.refresh)
        self.cancel_code = button("撤销所选接入码", self.revoke)
        actions.addWidget(self.issue)
        actions.addWidget(self.reload)
        actions.addWidget(self.cancel_code)
        actions.addStretch()
        layout.addLayout(actions)

        self.status = label("", "tableState")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = DataTable(
            ["名称", "接入类型", "状态", "移动端角色", "有效截止", "已关联 ID"],
            "移动端和 Edge 接入记录",
        )
        for index, width in enumerate((140, 95, 80, 95, 138, 113)):
            self.table.setColumnWidth(index, width)
        self.table.itemSelectionChanged.connect(self.update_actions)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.table.controls())
        window.session_rendered.connect(self.clear_on_session_change)
        self.update_actions()

    def available_controller(self):
        return self.window.controller if self.window.role in ADMINS else None

    def reset(self):
        if self.code_dialog is not None:
            self.code_dialog.reject()
        self.controller = None
        self.records.clear()
        self.signature = None
        self.requested = False
        self.loading = False
        self.error = ""
        self.table.set_records([])
        self.update_actions()

    def clear_on_session_change(self):
        if self.controller is not None and self.controller is not self.available_controller():
            self.reset()

    def render(self):
        controller = self.available_controller()
        if self.controller is not controller:
            self.reset()
            self.controller = controller
        if controller and not self.requested:
            self.requested = True
            QTimer.singleShot(0, self.fetch_if_visible)
        self.render_records()

    def fetch_if_visible(self):
        if self.isVisible():
            self.refresh()
        else:
            self.requested = False

    def render_records(self):
        records = sorted(self.records.values(), key=lambda entry: entry["created_at"], reverse=True)
        rows = []
        for entry in records:
            status = self.current_status(entry)
            rows.append((entry["enrollment_id"], (
                entry["name"], TARGET_NAMES.get(entry["target"], entry["target"]),
                STATUS_NAMES.get(status, status), ROLE.get(entry.get("role")),
                TableCell(local_time(entry["expires_at"]), entry["expires_at"]),
                entry.get("user_id") or entry.get("device_id"),
            )))
        if rows != self.signature:
            self.signature = rows
            self.table.set_records(rows)
        if not self.controller:
            message = "请使用机构管理员或系统管理员账号登录后管理接入。"
        elif self.loading:
            message = "正在读取 Cloud 接入记录…"
        elif self.error:
            message = ("保留上次读取结果。" if rows else "暂时无法读取接入记录。") + " " + self.error
        elif rows:
            message = f"共 {len(rows)} 条接入记录。"
        else:
            message = "暂无接入记录。可生成移动端或 Edge 的一次性接入码。"
        self.status.setText(message)
        self.update_actions()

    @staticmethod
    def current_status(record):
        if record.get("status") == "PENDING" and record["expires_at"] <= time_ns() // 1_000_000:
            return "EXPIRED"
        return record.get("status")

    def update_actions(self):
        allowed = self.available_controller() is not None
        idle = allowed and not self.loading and not self.window.busy
        selected = self.records.get(self.table.current_id(), {})
        self.issue.setEnabled(idle)
        self.reload.setEnabled(idle)
        self.cancel_code.setEnabled(idle and self.current_status(selected) == "PENDING")

    def refresh(self):
        controller = self.available_controller()
        if not controller or self.loading or self.window.closing:
            return
        self.requested = True
        self.loading = True
        self.error = ""
        self.render_records()

        def loaded(records):
            if self.controller is controller:
                self.loading = False
                self.records = {record["enrollment_id"]: record for record in records}
                self.render_records()

        def failed(message):
            if self.controller is controller:
                self.loading = False
                self.error = message
                self.render_records()

        self.window.run(controller.cloud.enrollments, loaded, failed, locked=False)

    def create(self):
        controller = self.available_controller()
        if not controller or self.window.busy or self.loading:
            return
        target = combo(TARGET_NAMES.items())
        name = QLineEdit()
        name.setPlaceholderText("例如家属移动端、二号楼 Edge")
        name.setMaxLength(100)
        role = combo((value, ROLE[value]) for value in ("FAMILY", "CARE_STAFF", "VIEWER"))
        expires = combo(((1800, "30 分钟"), (900, "15 分钟"), (3600, "1 小时"), (86400, "24 小时")))
        target.currentIndexChanged.connect(lambda: role.setEnabled(target.currentData() == "MOBILE"))

        def validate():
            if not name.text().strip():
                return name, "请填写可识别本次接入的名称。"
            return None

        if not form_dialog(
            self, "生成一次性接入码", [
                ("接入类型", target), ("接入名称", name),
                ("移动端角色", role), ("有效期", expires),
            ],
            submit="生成接入码", hint="接入码由 Cloud 生成，使用一次后失效。请只交给接入申请方。",
            validate=validate,
        ):
            return
        if controller is not self.available_controller():
            return
        kind = target.currentData()
        description = name.text().strip()
        lifetime = expires.currentData()
        mobile_role = role.currentData() if kind == "MOBILE" else None

        def issued(response):
            if self.controller is not controller:
                return
            metadata = {key: value for key, value in response.items() if key != "enrollment_code"}
            self.records[metadata["enrollment_id"]] = metadata
            self.error = ""
            self.render_records()
            self.table.select_id(metadata["enrollment_id"])
            self.show_code(response["enrollment_code"], metadata)

        self.window.run(lambda: controller.cloud.create_enrollment(kind, description, lifetime, mobile_role),
                        issued, task="正在从 Cloud 生成接入码…")

    def show_code(self, code, entry):
        dialog = QDialog(self)
        self.code_dialog = dialog
        dialog.setWindowTitle("一次性接入码")
        dialog.setMinimumWidth(450)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.addWidget(label(f"{TARGET_NAMES[entry['target']]}接入码", "section"))
        layout.addWidget(label(f"有效截止  {local_time(entry['expires_at'])}", "muted"))
        hint = label("关闭此窗口后无法再次查看接入码。请通过安全渠道交给接入申请方。", "muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        field = QLineEdit(code)
        field.setAccessibleName("一次性接入码")
        field.setReadOnly(True)
        layout.addWidget(field)
        note = label("", "success")
        layout.addWidget(note)

        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("关闭", dialog.accept))
        copy = CopyButton("复制接入码", field.text)
        copy.setProperty("primary", True)

        def copied(successful):
            note.setText("已复制到剪贴板。" if successful else "复制失败，请重新复制。")
            note.setProperty("kind", "success" if successful else "error")
            note.style().unpolish(note)
            note.style().polish(note)

        copy.copied.connect(lambda: copied(True))
        copy.failed.connect(lambda: copied(False))
        actions.addWidget(copy)
        layout.addLayout(actions)
        field.setFocus()
        field.selectAll()
        try:
            dialog.exec()
        finally:
            field.clear()
            self.code_dialog = None
            dialog.deleteLater()

    def revoke(self):
        controller = self.available_controller()
        enrollment_id = self.table.current_id()
        entry = self.records.get(enrollment_id, {})
        if not controller or self.window.busy or self.current_status(entry) != "PENDING":
            return
        if not form_dialog(self, "撤销接入码", [],
                           submit="确认撤销", hint=f"「{entry['name']}」的接入码将立即失效。"):
            return
        if controller is not self.available_controller():
            return

        def revoked(record):
            if self.controller is controller:
                self.records[enrollment_id] = record
                self.error = ""
                self.render_records()
                self.window.inform("接入码已撤销。")

        self.window.run(lambda: controller.cloud.revoke_enrollment(enrollment_id),
                        revoked, task="正在撤销接入码…")
