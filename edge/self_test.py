from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

import cv2
import numpy as np

from .cloud import envelope, topic_for, validate_message
from .config import RiskConfig, Settings, SourceConfig
from .risk import RiskEngine
from .runtime import self_test as model_test
from .store import EventStore
from .video import EventRecorder, Frame, VideoSource


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_workspace(root, model_dir):
    """Load the same Qt classes as the EXE without accessing an operator's profile."""
    from PySide6.QtWidgets import QApplication

    from .app import EdgeService
    from .ui import EdgeWindow, PAGES

    application = QApplication.instance() or QApplication(["Edge self-test", "-platform", "offscreen"])
    settings = Settings(root)
    settings.values["model_dir"] = model_dir
    service = EdgeService(settings)
    try:
        window = EdgeWindow(service)
        try:
            window.show()
            application.processEvents()
            require(window.login.isVisible() and not service.started, "Login view did not open")
            window.login.username.setText("test11")
            window.login.password.setText("123456")
            window.login.submit.click()
            require(window.operator == "test11", "Local login failed")
            for index, (route, title, _) in enumerate(PAGES):
                if index == len(PAGES) // 2:
                    window.change_theme()
                    window.change_rail()
                window.navigation[route].click()
                application.processEvents()
                require(window.pages[route].isVisible() and window.title.text() == title, f"Cannot open {route}")
            window.sign_out()
            require(not window.shell.isVisible() and window.operator is None, "Workspace did not lock")
        finally:
            window.close()
    finally:
        service.close()


def run(model_dir=None, *, scratch_dir=None):
    result = model_test(model_dir)
    risk = RiskEngine(RiskConfig(.55, .85, 1, .5, 1))
    require(risk.push(.90, 0).level == "SAFE", "Risk hold failed")
    update = risk.push(.95, .5)
    require(update.critical_entered and not risk.push(.99, 1).critical_entered, "Risk deduplication failed")
    device, camera, resident, event_id = (str(uuid4()) for _ in range(4))
    payload = dict(event_id=event_id, camera_id=camera, resident_id=resident, risk=update.score,
                   risk_level=update.level, model_version=result["model_version"], created_at=1750000000000)
    message = envelope("EVENT_CREATED", device, payload)
    validate_message(message, topic_for("EVENT_CREATED", device))
    with TemporaryDirectory(dir=scratch_dir) as directory:
        root = Path(directory)
        store = EventStore(root / "events.sqlite3")
        store.record_event(message)
        clips, failed = [], []
        recorder = EventRecorder(root / "recordings", lambda *values: clips.append(values),
                                 lambda *values: failed.append(values))
        try:
            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            for index in range(131):
                tick = index / 8
                recorder.push(Frame(frame, 1750000000000 + round(tick * 1000), 8, camera, index, tick))
                if tick == 5:
                    recorder.trigger(event_id, tick)
        finally:
            recorder.close()
        require(len(clips) == 1 and not failed and clips[0][1] == "saved", "Event recording failed")
        path = clips[0][2]
        capture = cv2.VideoCapture(str(path))
        try:
            duration = capture.get(cv2.CAP_PROP_FRAME_COUNT) / max(1, capture.get(cv2.CAP_PROP_FPS))
        finally:
            capture.release()
        require(14.9 <= duration <= 15.3, "Recorded clip window is wrong")
        stop = Event()
        frames, states = [], []

        def inspect(item):
            frames.append(item)
            if len(frames) == 3:
                stop.set()

        VideoSource(SourceConfig("file", str(path)), camera).run(stop, inspect, states.append)
        require(states == ["connecting", "streaming"] and len(frames) == 3
                and frames[1].source_seconds > frames[0].source_seconds, "File source failed")
        store.set_clip(event_id, "saved", path)
        reopened = EventStore(root / "events.sqlite3")
        require(reopened.pending_messages() == [message], "Persistent replay changed event identity")
        reopened.acknowledge_message(message["message_id"])
        require(reopened.pending_count() == 0 and len(reopened.recent()) == 1, "ACK deleted event or failed to clear outbox")
        check_workspace(root / "workspace", result["model_dir"])
    return {"checks": {"file_source": "PASS", "onnx_cpu": "PASS", "inference_subprocess": "PASS",
                       "risk_hold": "PASS", "event_recording": "PASS", "persistent_outbox": "PASS",
                       "mqtt_schema": "PASS", "qt_workspace": "PASS"}, "model": result, "recorded_seconds": duration}
