from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import multiprocessing
from multiprocessing.connection import Connection
from pathlib import Path
import sys
import time

import numpy as np


_ALGORITHM = Path(__file__).resolve().parents[1] / "Fall-JEPA-designed for ICT-v1.0-powered by V4.1"
if _ALGORITHM.is_dir() and str(_ALGORITHM) not in sys.path:
    sys.path.insert(0, str(_ALGORITHM))

from fall_jepa.config import default_config
from fall_jepa.inference import EdgePredictor
from fall_jepa.live import OBSERVATION_FIELDS, RollingForecast


MODEL_VERSION = "ICT-v1.0-F42_COMBO_LAST"
MODEL_FILES = ("F42_clip.onnx", "person_ssdlite320.pth")
MAX_RESULT_AGE_SECONDS = .75
CLIP_SIZE = 8


def _person_weights(directory: Path) -> Path:
    for path in (directory / MODEL_FILES[1], directory.parent / "weights" / MODEL_FILES[1]):
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"Missing person detector weights near {directory}")


def resolve_model_dir(model_dir: str | Path | None = None) -> Path:
    if model_dir is not None:
        candidates = (Path(model_dir).expanduser(),)
    elif getattr(sys, "frozen", False):
        candidates = (Path(sys.executable).resolve().parent / "models", Path(__file__).resolve().parent / "models")
    else:
        candidates = (_ALGORITHM / "models", Path(__file__).resolve().parent / "models")
    for directory in candidates:
        if (directory / MODEL_FILES[0]).is_file():
            try:
                _person_weights(directory)
            except FileNotFoundError:
                continue
            return directory.resolve()
    raise FileNotFoundError(f"找不到 F42 主体与人体检测权重（{'、'.join(MODEL_FILES)}）；检测权重可在相邻 weights 目录。已检查：{', '.join(map(str, candidates))}")


@dataclass(frozen=True)
class Prediction:
    risk: float | None
    current_probability: float | None
    future_probability: float | None
    future_risk_curve: tuple[float, ...]
    clip_count: int
    temporal_valid: bool
    model_version: str
    inference_ms: float
    timestamp_seconds: float
    overlay: dict | None = None


def prediction_is_current(prediction: Prediction, source_now: float | None) -> bool:
    latency_ms = max(prediction.inference_ms,
                     float((prediction.overlay or {}).get('latency_ms', 0)))
    return (source_now is not None
            and math.isfinite(source_now) and math.isfinite(prediction.timestamp_seconds)
            and math.isfinite(latency_ms)
            and 0 <= source_now - prediction.timestamp_seconds <= MAX_RESULT_AGE_SECONDS
            and 0 <= latency_ms <= MAX_RESULT_AGE_SECONDS * 1000)


def _validate_forecast(forecast: dict) -> None:
    logit = float(forecast['clip_logit'])
    probabilities = np.asarray([forecast['current_probability'], forecast['future_probability']], dtype=float)
    curve = np.asarray(forecast['future_risk_curve'], dtype=float)
    trajectories = np.asarray(forecast['proposal_trajectory'], dtype=float)
    weights = np.asarray(forecast['proposal_probability'], dtype=float)
    if (not math.isfinite(logit) or not np.isfinite(probabilities).all()
            or not ((0 <= probabilities) & (probabilities <= 1)).all()
            or curve.shape != (CLIP_SIZE,) or not np.isfinite(curve).all()
            or not ((0 <= curve) & (curve <= 1)).all()
            or trajectories.ndim != 3 or trajectories.shape[1:] != (CLIP_SIZE, 8)
            or not np.isfinite(trajectories).all()
            or weights.shape != (len(trajectories),) or not len(weights)
            or not np.isfinite(weights).all() or not ((0 <= weights) & (weights <= 1)).all()
            or not np.isclose(weights.sum(), 1., atol=1e-4)):
        raise ValueError('F42 returned nonfinite or invalid forecast outputs')


@dataclass(frozen=True)
class _Sample:
    frame: np.ndarray
    timestamp: float
    stream: int


class _FrameSampler:
    def __init__(self, sample_fps: float, stride_seconds: float):
        if sample_fps != 8 or not math.isclose(stride_seconds, .25, rel_tol=0, abs_tol=1e-8):
            raise ValueError("F42 需要 8 Hz 采样和 0.25 秒预测步长")
        self._period = 1 / sample_fps
        self._stream = 0
        self.reset()

    def reset(self) -> None:
        self._stream += 1
        self._previous_time = None
        self._shape = None
        self._origin = 0.
        self._next_time = 0.

    def push(self, frame: np.ndarray, timestamp: float) -> list[_Sample]:
        if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
            raise ValueError("输入帧应为非空 uint8 BGR 图像")
        timestamp = float(timestamp)
        if not math.isfinite(timestamp):
            raise ValueError("输入时间戳必须是有限秒数")
        if self._previous_time is not None:
            if timestamp < self._previous_time or timestamp - self._previous_time > 2.5 * self._period or frame.shape != self._shape:
                self.reset()
            elif timestamp == self._previous_time:
                return []
        if self._previous_time is None:
            self._origin = self._next_time = timestamp
        self._previous_time, self._shape = timestamp, frame.shape
        if timestamp + 1e-7 < self._next_time:
            return []
        self._next_time = self._origin + (int((timestamp - self._origin + 1e-7) / self._period) + 1) * self._period
        return [_Sample(np.ascontiguousarray(frame).copy(), timestamp, self._stream)]


def _plain(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


class _LiveModel:
    def __init__(self, model_dir: Path, history_seconds: float, cpu_threads: int, model_version: str,
                 *, predictor=None, detector=None):
        self._model_version = model_version
        cfg = default_config().data
        cfg.human_weights = str(_person_weights(Path(model_dir)))
        cfg.human_device = "cpu"
        if predictor is None:
            import torch
            torch.set_num_threads(cpu_threads)
            predictor = EdgePredictor(model_dir, cpu_threads=cpu_threads, live=True)
        self._engine = RollingForecast(cfg, predictor, detector=detector)
        self._stream = None
        self._last_forecast = None
        self._clip_count = 0

    def predict(self, sample: _Sample) -> Prediction:
        started = time.perf_counter()
        if sample.stream != self._stream:
            self._engine.reset()
            self._stream = sample.stream
            self._last_forecast = None
            self._clip_count = 0
        generation = self._engine.generation
        row, inputs = self._engine.observe(sample.timestamp, sample.frame)
        if generation != self._engine.generation:
            self._last_forecast = None
            self._clip_count = 0
        if inputs is not None:
            forecast = self._engine.forecast(row, inputs)
            _validate_forecast(forecast)
            self._last_forecast = forecast
            self._clip_count += 1
        previous = self._last_forecast
        aligned = (previous is not None and row['body_box'] is not None
                   and previous['body_box'] is not None
                   and row['track_id'] == previous['track_id']
                   and row['generation'] == previous['generation']
                   and 0 <= sample.timestamp - previous['timestamp'] <= MAX_RESULT_AGE_SECONDS)
        elapsed = (time.perf_counter() - started) * 1000
        overlay = {key: _plain(value) for key, value in (previous if aligned else row).items()
                   if key in {'timestamp', 'generation', 'track_id', 'body_box', 'motion8', 'latency_ms',
                              'current_probability', 'future_probability', 'future_risk_curve',
                              'proposal_trajectory', 'proposal_probability', 'forecast_origin',
                              'trend_level', 'trend_reason', 'observation_time'}}
        for key in (*OBSERVATION_FIELDS, 'motion8'):
            if key in row:
                overlay[key] = _plain(row[key])
        overlay['observation_time'] = float(row.get('observation_time', row['timestamp']))
        overlay['trend_level'] = row.get('trend_level', '')
        overlay['trend_reason'] = row.get('trend_reason', '')
        overlay['observation_latency_ms'] = float(row.get('observation_latency_ms', row.get('latency_ms', 0)))
        overlay['latency_ms'] = max(float(overlay.get('latency_ms', 0)), elapsed)
        for key in ('current_probability', 'future_probability'):
            overlay[key] = float(overlay[key]) if overlay.get(key) is not None else None
        for key in ('future_risk_curve', 'proposal_trajectory', 'proposal_probability'):
            overlay.setdefault(key, [])
        risk = None
        if aligned:
            logit = float(previous['clip_logit'])
            risk = float(1 / (1 + math.exp(-max(-80., min(80., logit)))))
        return Prediction(
            risk=risk,
            current_probability=float(previous['current_probability']) if previous is not None else None,
            future_probability=float(previous['future_probability']) if previous is not None else None,
            future_risk_curve=tuple(map(float, previous['future_risk_curve'])) if previous is not None else (),
            clip_count=self._clip_count, temporal_valid=False, model_version=self._model_version,
            inference_ms=overlay['latency_ms'], timestamp_seconds=float(overlay['timestamp']), overlay=overlay,
        )


def _runtime_parameters(history_seconds: float, cpu_threads: int) -> None:
    if not math.isfinite(history_seconds) or history_seconds < .75:
        raise ValueError("历史窗口至少需要 0.75 秒")
    if not isinstance(cpu_threads, int) or cpu_threads < 1:
        raise ValueError("推理线程数至少为 1")


class StreamPredictor:
    def __init__(self, model_dir: str | Path | None = None, sample_fps: float = 8, stride_seconds: float = .25,
                 history_seconds: float = 6, cpu_threads: int = 4, model_version: str = MODEL_VERSION):
        _runtime_parameters(history_seconds, cpu_threads)
        self._sampler = _FrameSampler(sample_fps, stride_seconds)
        self._model = _LiveModel(resolve_model_dir(model_dir), history_seconds, cpu_threads, model_version)

    def push(self, frame: np.ndarray, timestamp_seconds: float) -> Prediction | None:
        latest = None
        for sample in self._sampler.push(frame, timestamp_seconds):
            latest = self._model.predict(sample)
        return latest

    def reset(self) -> None:
        self._sampler.reset()

    clear = reset


def _worker_main(connection: Connection, parameters: tuple) -> None:
    request_id = None
    try:
        model = _LiveModel(*parameters)
        connection.send((request_id, True, None))
        while True:
            request_id, sample = connection.recv()
            connection.send((request_id, True, model.predict(sample)))
    except (BrokenPipeError, EOFError):
        pass
    except Exception as error:
        try:
            connection.send((request_id, False, f"{type(error).__name__}: {error}"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        connection.close()


class InferenceWorker:
    def __init__(self, model_dir: str | Path | None = None, sample_fps: float = 8, stride_seconds: float = .25,
                 history_seconds: float = 6, cpu_threads: int = 4, model_version: str = MODEL_VERSION,
                 startup_timeout: float = 30, inference_timeout: float = 10):
        _runtime_parameters(history_seconds, cpu_threads)
        if any(not math.isfinite(value) or value <= 0 for value in (startup_timeout, inference_timeout)):
            raise ValueError("推理超时必须是正有限秒数")
        self._sampler = _FrameSampler(sample_fps, stride_seconds)
        self._parameters = (resolve_model_dir(model_dir), history_seconds, cpu_threads, model_version)
        self._startup_timeout = startup_timeout
        self._inference_timeout = inference_timeout
        self._context = multiprocessing.get_context("spawn")
        self._process = self._connection = None
        self._request_id = 0

    def _receive(self, timeout: float, request_id=None, cancel_event=None) -> Prediction | None:
        deadline = time.monotonic() + timeout
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("推理子进程启动已取消")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"等待推理子进程响应超过 {timeout:g} 秒")
            if self._connection.poll(min(.1, remaining)):
                break
        received_id, ok, value = self._connection.recv()
        if received_id != request_id:
            raise RuntimeError("推理子进程响应编号不匹配")
        if not ok:
            raise RuntimeError(value)
        return value

    def start(self, cancel_event=None) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self.close()
        parent, child = self._context.Pipe()
        process = self._context.Process(target=_worker_main, args=(child, self._parameters), daemon=True)
        try:
            process.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self._process, self._connection = process, parent
        try:
            self._receive(self._startup_timeout, cancel_event=cancel_event)
        except (EOFError, OSError, RuntimeError) as error:
            self.close()
            raise RuntimeError(f"无法启动推理子进程：{error or type(error).__name__}") from error

    def push(self, frame: np.ndarray, timestamp_seconds: float) -> Prediction | None:
        latest = None
        for sample in self._sampler.push(frame, timestamp_seconds):
            try:
                self.start()
                self._request_id += 1
                self._connection.send((self._request_id, sample))
                latest = self._receive(self._inference_timeout, self._request_id)
            except (EOFError, OSError, RuntimeError) as error:
                self.close()
                raise RuntimeError(f"推理子进程失败：{error or type(error).__name__}") from error
        return latest

    def reset(self) -> None:
        self._sampler.reset()

    clear = reset

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
        if self._process is not None:
            self._process.join(.5)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(1)
            if self._process.is_alive():
                self._process.kill()
                self._process.join()
            self._process.close()
            self._process = None


def self_test(model_dir: str | Path | None = None, *, model_version: str = MODEL_VERSION) -> dict:
    directory = resolve_model_dir(model_dir)
    worker = InferenceWorker(directory, model_version=model_version)
    frame = np.zeros((128, 192, 3), dtype=np.uint8)
    result = None
    try:
        for index in range(14):
            result = worker.push(frame, index / 8) or result
    finally:
        worker.close()
    scores = (result.current_probability, result.future_probability, *result.future_risk_curve) if result else ()
    if (result is None or result.clip_count != 4 or len(result.future_risk_curve) != CLIP_SIZE
            or not all(value is not None and math.isfinite(value) and 0 <= value <= 1 for value in scores)
            or result.temporal_valid or result.model_version != model_version
            or (result.overlay or {}).get('body_box') is not None or result.risk is not None):
        raise RuntimeError("F42 因果片段推理自检输出无效")
    return {"provider": "CPUExecutionProvider", "model_dir": str(directory), "mode": "causal_clip", **asdict(result)}
