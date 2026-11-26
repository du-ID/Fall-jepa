"""Save preferences and generated summaries on this workstation."""

import hashlib
import json

from PySide6.QtCore import QIODevice, QSaveFile

from pc_manager.client import config_path


def account_key(window):
    user = window.state.get("user") or {}
    if not window.controller or not user.get("user_id"):
        return None
    server = "local-mock" if window.mock else window.controller.cloud.config.base_url
    raw = json.dumps([server, user.get("organization_id"), user["user_id"]], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class WorkspaceStore:
    def __init__(self, directory=None):
        self.directory = directory if directory is not None else config_path().parent / "workspace"

    def load(self, key):
        path = self.directory / f"{key}.json"
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("本机工作区记录格式无效。")
        return data

    def save(self, key, data):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{key}.json"
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        if file.write(payload) != len(payload):
            file.cancelWriting()
            raise OSError(file.errorString())
        if not file.commit():
            raise OSError(file.errorString())
