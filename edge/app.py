from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from uuid import uuid4

import cv2
import psutil

from . import VERSION
from .cloud import CloudBridge, HttpsUploadFinalizer, HttpsUploadTargetProvider, MqttConfig, ObsUploader, envelope
from .config import SourceConfig
from .enrollment import redeem_enrollment
from .relay import RelayPublisher
from .risk import LocalWarningUpdate, PredictionPolicy
from .runtime import (
    MAX_RESULT_AGE_SECONDS, MODEL_VERSION, InferenceWorker, prediction_is_current,
    resolve_model_dir, self_test as model_self_test,
)
from .ota import ModelUpdates
from .store import EventStore
from .video import EventRecorder, VideoSource
from .vision import fresh_display_state

LOG = logging.getLogger("edge")


def unix_ms():
    return time.time_ns() // 1_000_000


def _semver(value):
    """把 'ICT-v1.0-F42_COMBO_LAST' 之类模型版本归一化为后端要求的 x.y.z。"""
    import re

    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", value or "")
    return f"{match.group(1)}.{match.group(2)}.{match.group(3) or 0}" if match else "1.0.0"


class EdgeService:
    def __init__(self, settings):
        self.settings = settings
        self.root = settings.root
        self.device = settings.values["device_id"]
        self.camera = settings.values["camera_id"]
        self.resident = settings.values["resident_id"]
        self.state_lock = Lock()
        self.latest = None
        self.latest_received_at = None
        self.state = dict(source="idle", cloud="disabled", relay="disabled", inference="idle", risk=None,
                          prediction=None, inferred_at=None, warning=LocalWarningUpdate(), display_state=None,
                          model=MODEL_VERSION, event=None, error="", cpu=0.0, memory=0.0, pending=0, fps=None,
                          source_generation=0)
        self.store = EventStore(self.root / "edge.sqlite3")
        self.store.recover_recordings()
        self.recorder = EventRecorder(self.root / "recordings", self.clip_saved, self.clip_failed)
        self.model_updates = ModelUpdates(self.root / "models", resolve_model_dir(settings.model_dir), MODEL_VERSION)
        self.model = self.model_updates.current()
        self.update_state(model=self.model[1])
        self.model_lock = Lock()
        self.capture_stop = Event()
        self.stop = Event()
        self.reset = Event()
        self.operation_lock = Lock()
        self.started = False
        self.enrollment_restart_required = False
        self.command_queue = Queue(maxsize=256)
        self.capture = None
        self.inference = None
        self.idle = Event()
        self.idle.set()
        self.frames = Queue(maxsize=4)
        self.aux = []
        cfg = dict(settings.values["mqtt"])
        cfg["password"] = os.environ.get(cfg.pop("password_env"), "")
        for key in ("ca_file", "cert_file", "key_file"):
            cfg[key] = settings.resolve(cfg[key])
        self.bridge = CloudBridge(MqttConfig(device_id=self.device, **cfg), self.store,
                                  self.on_command, lambda value: self.update_state(cloud=value))
        self.relay = RelayPublisher(settings, self.device, self.store, self.relay_heartbeat,
                                    self.latest_frame, self.process_relay_command,
                                    lambda value: self.update_state(relay=value))
        obs = settings.values["obs"]
        token = os.environ.get(obs["token_env"], "")
        self.uploader = ObsUploader(HttpsUploadTargetProvider(obs["signer_url"], token)) if obs["signer_url"] else None
        self.finalizer = HttpsUploadFinalizer(obs["finalizer_url"], token) if obs["finalizer_url"] else None

    def start(self):
        if self.started or self.enrollment_restart_required:
            return
        self.bridge.start()
        self.relay.start()
        for target in (self.health_loop, self.command_loop, self.media_loop):
            thread = Thread(target=target, daemon=True)
            thread.start()
            self.aux.append(thread)
        self.started = True

    def enroll(self, cloud_base_url: str, enrollment_code: str):
        with self.operation_lock:
            if self.settings.enrollment:
                raise ValueError("这个实例已登记，请打开新的 Edge 实例")
            if not self.idle.is_set():
                raise ValueError("登记前请先停止视频源")
            if self.store.recent(limit=1) or self.store.pending_count():
                raise ValueError("这个实例已保存事件或待发消息，请用新的 Edge 实例登记以保留原记录")
            result = redeem_enrollment(cloud_base_url, enrollment_code)
            try:
                self.settings.bind_enrollment(result)
            except OSError:
                raise RuntimeError(f"Cloud 已登记设备 {result.device_id}，但本地配置写入失败，请保留 PC 中的登记记录") from None
            self.enrollment_restart_required = True
            self.stop.set()
            self.bridge.close()
            self.relay.close()
            self.update_state(cloud="restart_required", relay="restart_required")
            return result

    def update_state(self, **updates):
        with self.state_lock:
            self.state.update(updates)

    def get_state(self):
        with self.state_lock:
            state = {**self.state, "frame": self.latest}
            received_at = self.latest_received_at
        frame = state["frame"]
        state["source_now"] = (frame.source_seconds + max(0., time.monotonic() - received_at)
                               if frame is not None and received_at is not None else None)
        prediction = state["prediction"]
        if (state["source"] == "streaming" and prediction is not None
                and not self.prediction_is_current(prediction, state["source_now"])):
            state.update(risk=None, inference="waiting", fps=None, inferred_at=None)
        warning = state.get("warning") or LocalWarningUpdate()
        if (state["source"] != "streaming" or state["source_now"] is None
                or warning.observation_time is None
                or not 0 <= state["source_now"] - warning.observation_time <= MAX_RESULT_AGE_SECONDS):
            warning = LocalWarningUpdate()
        if (warning.source == "model" and (warning.source_time is None
                or not 0 <= state["source_now"] - warning.source_time <= MAX_RESULT_AGE_SECONDS)):
            warning = LocalWarningUpdate()
        state["warning"] = warning
        display = (fresh_display_state(state.get("display_state"), state["source_now"], MAX_RESULT_AGE_SECONDS)
                   if state["source"] == "streaming" else None)
        state["display_state"] = display
        state["display_score"] = display.display_score if display is not None else None
        state["reason_zh"] = display.reason_zh if display is not None else ""
        raw_level = state["risk"].level if state["risk"] is not None else None
        state["business_level"] = ("CRITICAL" if raw_level == "CRITICAL"
                                   else warning.business_level or raw_level)
        return state

    prediction_is_current = staticmethod(prediction_is_current)

    def latest_frame(self):
        with self.state_lock:
            if self.state["source"] == "streaming":
                return self.latest
        return None

    def relay_heartbeat(self):
        state = self.get_state()
        enrollment = self.settings.enrollment or {}
        active = state["source"] == "streaming" and state["inference"] == "ready"
        result = state["risk"] if active else None
        risk = self.settings.risk
        return dict(
            device_id=self.device, camera_id=self.camera, resident_id=self.resident,
            name=enrollment.get("name") or self.settings.instance_name or f"Edge {self.device[:8]}",
            room_name=self.settings.room.get("name"),
            source_type=self.settings.source.type, source_status=state["source"],
            inference_status=state["inference"], model_version=state["model"],
            fps=state["fps"] if active else None, cpu=state["cpu"], memory=state["memory"],
            warning_threshold=risk.warning, critical_threshold=risk.critical,
            risk=result.score if result else None, risk_level=result.level if result else None,
            inferred_at=state["inferred_at"] if result else None,
        )

    def change_source(self, source):
        if not self.operation_lock.acquire(blocking=False):
            raise ValueError("Edge 正在处理登记或设备命令，请稍后启动视频源")
        try:
            if self.enrollment_restart_required:
                raise ValueError("请重新打开这个实例以启用登记后的设备身份")
            self._change_source(source)
        finally:
            self.operation_lock.release()

    def _change_source(self, source):
        if source.type != "webcam" and not source.value:
            raise ValueError("请先选择视频文件或填写 RTSP 地址")
        if source.type == "rtsp" and not source.value.startswith(("rtsp://", "rtsps://")):
            raise ValueError("请输入 rtsp:// 或 rtsps:// 地址")
        if source.type == "webcam" and source.value and not source.value.isdecimal():
            raise ValueError("摄像头编号须为非负整数")
        if not self.idle.is_set():
            raise ValueError("请先停止当前视频源")
        if source.type == "file":
            path = self.settings.resolve(source.value)
            if not path.is_file():
                raise ValueError("视频文件不存在")
            source = SourceConfig("file", str(path))
        self.settings.set_source(source)
        self.start_source(source)

    def start_source(self, source):
        self.capture_stop = Event()
        self.capture_done = Event()
        self.model_ready = Event()
        # Retain brief decode bursts across a detector pass so the 8 Hz sampler
        # sees the same source frames even while the preview is repainting.
        self.frames = Queue(maxsize=4)
        self.reset.clear()
        self.idle.clear()
        with self.state_lock:
            self.latest = None
            self.latest_received_at = None
            self.state.update(source="connecting", inference="waiting", risk=None, prediction=None, inferred_at=None,
                              event=None, error="", fps=None, warning=LocalWarningUpdate(), display_state=None,
                              source_generation=self.state["source_generation"] + 1)
        self.inference = Thread(target=self.infer_loop, name="edge-inference-supervisor", daemon=True)
        self.capture = Thread(target=self.capture_loop, args=(source,), name="edge-capture", daemon=True)
        self.inference.start()
        self.capture.start()
        LOG.info("Video source started: %s", source.type)

    def stop_source(self):
        self.capture_stop.set()
        self.update_state(source="stopping")

    def capture_loop(self, source):
        try:
            if source.type == 'file':
                while not self.model_ready.wait(.1):
                    if self.capture_stop.is_set():
                        return
                if self.capture_stop.is_set():
                    return
            VideoSource(source, self.camera).run(self.capture_stop, self.publish_frame,
                                                 lambda status: self.update_state(source=status))
        except Exception:
            self.update_state(source="source_error", error="视频采集异常，详见运行日志")
            LOG.exception("Video acquisition failed (%s)", source.type)
        finally:
            self.capture_done.set()

    def publish_frame(self, item):
        with self.state_lock:
            self.latest = item
            self.latest_received_at = time.monotonic()
        try:
            self.recorder.push(item)
        except (ValueError, OSError, cv2.error):
            LOG.exception("Recording frame skipped")
        try:
            self.frames.put_nowait(item)
        except Full:
            try:
                self.frames.get_nowait()
            except Empty:
                pass
            self.frames.put_nowait(item)

    def infer_loop(self):
        policy = PredictionPolicy(self.settings.risk)
        worker = None
        previous_model = None
        last_telemetry = last_frame = None
        last_level = None
        retry_after = 0.0
        startup_failures = 0
        try:
            while not self.capture_stop.is_set():
                with self.model_lock:
                    active_model = self.model
                if active_model != previous_model:
                    if worker:
                        worker.close()
                    worker = None
                    self.model_ready.clear()
                    policy.reset()
                    last_telemetry = last_level = last_frame = None
                    previous_model = active_model
                    retry_after = 0.
                    self.update_state(inference="loading", risk=None, prediction=None, inferred_at=None, fps=None,
                                      warning=LocalWarningUpdate(), display_state=None)
                if worker is None:
                    if time.monotonic() < retry_after:
                        self.capture_stop.wait(.1)
                        continue
                    try:
                        self.update_state(inference='loading')
                        worker = InferenceWorker(active_model[0], model_version=active_model[1])
                        worker.start(cancel_event=self.capture_stop)
                        startup_failures = 0
                        self.model_ready.set()
                        self.update_state(inference='warming')
                    except (RuntimeError, OSError, ValueError):
                        if self.capture_stop.is_set():
                            break
                        LOG.exception("Inference worker startup failed")
                        if worker:
                            worker.close()
                        worker = None
                        startup_failures += 1
                        # Playback waits for model_ready before decoding its first frame.
                        # A broken model must not leave a file job waiting forever.
                        if startup_failures >= 3 and self.settings.source.type == "file":
                            self.update_state(source="source_error", inference="error", risk=None, prediction=None,
                                              error="模型连续三次启动失败，请检查模型文件和运行日志。")
                            self.capture_stop.set()
                            break
                        retry_after = time.monotonic() + 2
                        self.update_state(inference='retrying', risk=None, prediction=None,
                                          error="推理异常，正在恢复", warning=LocalWarningUpdate(), display_state=None)
                        continue
                try:
                    item = self.frames.get(timeout=.2)
                except Empty:
                    if self.capture_done.is_set():
                        break
                    state = self.get_state()
                    if state["source"] in {"reconnecting", "connecting"} and state["inference"] != "waiting":
                        policy.reset()
                        last_telemetry = last_level = None
                        self.update_state(risk=None, prediction=None, inferred_at=None, inference="waiting", fps=None,
                                          warning=LocalWarningUpdate(), display_state=None)
                    continue
                # Keep current camera latency bounded when inference falls behind.
                with self.state_lock:
                    latest = self.latest
                if latest is not None and latest.source_seconds - item.source_seconds > .25:
                    continue
                discontinuity = last_frame is not None and (item.source_seconds - last_frame > .9 or item.source_seconds < last_frame)
                last_frame = item.source_seconds
                if self.reset.is_set() or discontinuity:
                    self.reset.clear()
                    worker.reset()
                    policy.reset()
                    last_telemetry = last_level = None
                    self.update_state(inference="warming", risk=None, prediction=None, inferred_at=None, fps=None,
                                      warning=LocalWarningUpdate(), display_state=None)
                try:
                    prediction = worker.push(item.frame, item.source_seconds)
                except (RuntimeError, OSError, ValueError):
                    if self.capture_stop.is_set():
                        break
                    LOG.exception("Inference worker failed")
                    if worker:
                        worker.close()
                    worker = None
                    self.model_ready.clear()
                    retry_after = time.monotonic() + 2
                    policy.reset()
                    last_telemetry = last_level = None
                    self.update_state(inference="retrying", risk=None, prediction=None,
                                      error="推理异常，正在恢复", warning=LocalWarningUpdate(), display_state=None)
                    continue
                if not prediction:
                    continue
                state = self.get_state()
                decision = policy.observe(item, prediction, source=state['source'],
                                          generation=state['source_generation'], now=state['source_now'],
                                          config=self.settings.risk)
                result, warning = decision.risk, decision.warning
                updates = dict(inference=decision.inference, risk=result, prediction=prediction, fps=decision.fps,
                               inferred_at=decision.inferred_at, warning=warning, display_state=decision.display_state)
                if decision.new_prediction and state["error"] == "推理异常，正在恢复":
                    updates["error"] = ""
                self.update_state(**updates)
                if result is None:
                    last_telemetry = last_level = None
                if not decision.new_prediction:
                    if warning.entered and (result is None or result.level != 'CRITICAL'):
                        self.play_local_warning(warning)
                    continue
                identity = dict(camera_id=self.camera, resident_id=self.resident,
                                risk=result.score, risk_level=result.level, model_version=_semver(prediction.model_version))
                interval = {"SAFE": 4.0, "WARNING": 1.0, "CRITICAL": .5}[result.level]
                if result.level != last_level or last_telemetry is None or item.source_seconds - last_telemetry >= interval:
                    self.bridge.send("RISK_UPDATE", {**identity, "inferred_at": decision.inferred_at})
                    last_telemetry, last_level = item.source_seconds, result.level
                if result.critical_entered:
                    self.create_event(identity, item)
                elif warning.entered and result.level != "CRITICAL":
                    self.play_local_warning(warning)
        except Exception:
            LOG.exception("Unexpected inference supervisor failure")
            self.update_state(error="推理管线异常，详见运行日志", inference="error")
            self.capture_stop.set()
        finally:
            if worker:
                worker.close()
            self.capture_done.wait(5)
            self.recorder.end_source()
            if self.get_state()["inference"] != "error":
                self.update_state(inference="idle", warning=LocalWarningUpdate(), display_state=None)
            if self.get_state()["source"] == "stopping":
                self.update_state(source="idle", risk=None, prediction=None)
            self.idle.set()

    def play_local_warning(self, warning=None):
        if warning is not None:
            LOG.info("Local early warning source=%s reason=%s at=%s", warning.source,
                     warning.reason, warning.source_time)
        if self.settings.values["sound_alert"] and os.name == "nt":
            import winsound
            try:
                winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except RuntimeError:
                LOG.warning("Local early warning tone could not play")

    def create_event(self, identity, item):
        event_id = str(uuid4())
        payload = {**identity, "created_at": item.captured_at, "event_id": event_id}
        self.update_state(event=payload)
        if self.settings.values["sound_alert"] and os.name == "nt":
            import winsound
            try:
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except RuntimeError:
                LOG.warning("System alert tone could not play")
        try:
            self.store.record_event(envelope("EVENT_CREATED", self.device, payload))
        except Exception:
            LOG.exception("Failed to persist event %s", event_id)
            self.update_state(error="本地事件写入失败，请检查磁盘空间")
            return
        self.recorder.trigger(event_id, item.source_seconds)
        self.bridge.wake()
        self.relay.wake()
        LOG.info("Local critical event %s", event_id)

    def clip_saved(self, event_id, status, path):
        try:
            self.store.set_clip(event_id, status, path)
            self.relay.wake()
        except Exception:
            LOG.exception("Could not save recording index for %s", event_id)
            self.update_state(error="录像索引写入失败，请检查磁盘空间")

    def clip_failed(self, event_id, reason):
        self.clip_saved(event_id, "failed", None)
        self.update_state(error=reason)
        LOG.error("Recording failed for %s: %s", event_id, reason)

    def health_loop(self):
        counter = 0
        while not self.stop.is_set():
            try:
                state = self.get_state()
                cpu = psutil.cpu_percent() / 100
                memory = psutil.virtual_memory().percent / 100
                self.update_state(cpu=cpu, memory=memory, pending=self.store.pending_count())
                if counter % 5 == 0:
                    ready = state["inference"] == "ready"
                    status = "ONLINE" if ready else "DEGRADED"
                    if state["inference"] == "error":
                        status = "ERROR"
                    now = unix_ms()
                    model_version = _semver(state["model"])
                    self.bridge.send("HEARTBEAT", dict(agent_version=VERSION, model_version=model_version,
                                                       device_type="EDGE", platform="WINDOWS"))
                    self.bridge.send("DEVICE_STATUS", dict(device_status=status, reported_at=now))
                    self.bridge.send("TELEMETRY", dict(fps=state["fps"] if ready else None,
                                                       cpu_percent=round(cpu * 100, 1),
                                                       memory_percent=round(memory * 100, 1),
                                                       agent_version=VERSION, model_version=model_version,
                                                       inferred_at=now))
                counter += 1
            except Exception:
                LOG.exception("Health sample failed")
            self.stop.wait(1)

    def on_command(self, message):
        try:
            self.command_queue.put_nowait(message)
        except Full:
            LOG.error("Command queue full")

    def command_loop(self):
        while not self.stop.is_set():
            try:
                message = self.command_queue.get(timeout=.25)
            except Empty:
                continue
            try:
                with self.operation_lock:
                    if not self.stop.is_set():
                        self.process_command(message)
            except Exception:
                LOG.exception("Command processing failed")

    def process_relay_command(self, command):
        if not self.operation_lock.acquire(blocking=False):
            return None
        try:
            if self.stop.is_set():
                return None
            kind = command["command_type"]
            if kind not in {"PING", "RESTART_INFERENCE", "UPDATE_CONFIG"}:
                raise ValueError("Unsupported relay command")
            payload = dict(command_id=command["command_id"], command_type=kind,
                           parameters=command.get("parameters", {}))
            message = envelope("COMMAND", self.device, payload, command.get("trace_id"))
            return self.process_command(message, relay=True)["payload"]
        finally:
            self.operation_lock.release()

    def process_command(self, message, *, relay=False):
        payload = message["payload"]
        is_ota = message["message_type"] == "MODEL_UPDATE"
        if is_ota:
            request_id, result_type = payload["deployment_id"], "UPDATE_RESULT"
            result = dict(deployment_id=request_id, model_id=payload["model_id"], device_ids=[self.device])
        else:
            request_id, result_type = payload["command_id"], "COMMAND_RESULT"
            result = dict(command_id=request_id, device_id=self.device, command_type=payload["command_type"])
        existing = self.store.command_receipt(request_id)
        if existing:
            if not relay:
                self.store.queue_result(request_id, existing)
                self.bridge.wake()
            return existing
        try:
            if is_ota:
                self.install_model(payload)
            elif payload["command_type"] == "UPDATE_CONFIG":
                parameters = payload.get("parameters", {})
                aliases = {"warning_threshold": "warning", "critical_threshold": "critical"}
                if set(parameters) == {"risk"} and isinstance(parameters["risk"], dict):
                    changes = parameters["risk"]
                elif parameters and parameters.keys() <= aliases.keys():
                    changes = {aliases[key]: value for key, value in parameters.items()}
                else:
                    raise ValueError("可下发 parameters.risk 或 PC 风险阈值字段")
                self.settings.set_risk(changes)
            elif payload["command_type"] == "RESTART_INFERENCE":
                if relay and self.idle.is_set():
                    raise ValueError("请先启动视频源")
                self.reset.set()
            result.update(status="SUCCEEDED")
        except (ValueError, TypeError, KeyError, RuntimeError, OSError) as error:
            safe_message = str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__
            if "://" in safe_message:
                safe_message = "操作失败，详见 Edge 日志"
            LOG.warning("%s failed (%s)", result_type, type(error).__name__)
            result.update(status="FAILED", message=safe_message[:300])
        receipt = envelope(result_type, self.device, result, message.get("trace_id"))
        if relay:
            self.store.save_command_receipt(request_id, receipt)
        else:
            self.store.queue_result(request_id, receipt)
            self.bridge.wake()
        return receipt

    @staticmethod
    def check_model(path, version):
        model_self_test(path, model_version=version)

    def install_model(self, payload):
        from zipfile import BadZipFile
        try:
            location, version, previous = self.model_updates.install(payload, self.check_model)
        except BadZipFile:
            raise ValueError("模型 ZIP 损坏") from None
        try:
            self.check_model(location, version)
        except Exception as error:
            self.model_updates.rollback(*previous)
            raise RuntimeError("切换后健康检查失败，已恢复上一版本") from error
        with self.model_lock:
            self.model = (location, version)
        self.update_state(model=version)

    def media_loop(self):
        while self.uploader and not self.stop.wait(5):
            try:
                rows = self.store.pending_media()
            except Exception:
                LOG.exception("Unable to read OBS queue")
                continue
            for item in rows:
                if self.stop.is_set():
                    return
                try:
                    key, event_id = item["object_key"], item["event_id"]
                    if not key:
                        key = self.uploader.upload(event_id, Path(item["clip_path"]))
                        self.store.set_media(event_id, key, self.finalizer is None)
                    if self.finalizer:
                        self.finalizer(event_id, key)
                        self.store.set_media(event_id, key, True)
                except Exception as error:
                    LOG.warning("OBS sync pending for %s (%s)", item["event_id"], type(error).__name__)

    def close(self, *, flush_relay=False):
        self.stop.set()
        self.capture_stop.set()
        self.bridge.close()
        if self.capture:
            self.capture.join(6)
        if self.inference:
            self.inference.join(35)
        self.recorder.close()
        try:
            if flush_relay:
                self.relay.flush(6)
        finally:
            self.relay.close()
        for thread in self.aux:
            thread.join(1)
