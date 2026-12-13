"""Causal input windows and isolated ONNX inference for the supplied F42 package."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
import multiprocessing
from multiprocessing.connection import Connection
from pathlib import Path
import sys
import time

import cv2
import numpy as np


_ALGORITHM = Path(__file__).resolve().parents[1] / "Fall-JEPA-designed for ICT-v1.0-powered by V4.1"
if _ALGORITHM.is_dir():
    sys.path.insert(0, str(_ALGORITHM))

from fall_jepa.config import default_config
from fall_jepa.human import HumanMotion


MODEL_VERSION = "ICT-v1.0-F42"
MODEL_FILES = ("F42_clip.onnx", "F42_head.onnx")
CLIP_SIZE = 8
_FRAME_SHAPE = (CLIP_SIZE, 3, 224, 224)
_MOTION_SHAPE = (CLIP_SIZE, 8)


def resolve_model_dir(model_dir: str | Path | None = None) -> Path:
    if model_dir is not None:
        candidates = (Path(model_dir).expanduser(),)
    elif getattr(sys, "frozen", False):
        candidates = (Path(sys.executable).resolve().parent / "models", Path(__file__).resolve().parent / "models")
    else:
        candidates = (_ALGORITHM / "models", Path(__file__).resolve().parent / "models")
    for directory in candidates:
        if all((directory / filename).is_file() for filename in MODEL_FILES):
            return directory.resolve()
    raise FileNotFoundError(f"找不到 F42 模型（{'、'.join(MODEL_FILES)}），已检查：{', '.join(map(str, candidates))}")


@dataclass(frozen=True)
class Prediction:
    risk: float
    current_probability: float
    future_probability: float
    future_risk_curve: tuple[float, ...]
    clip_count: int
    temporal_valid: bool
    model_version: str
    inference_ms: float
    timestamp_seconds: float


@dataclass(frozen=True)
class _Clip:
    frames: np.ndarray
    motion: np.ndarray
    start: float
    observed_until: float
    frame_interval: float
    stream: int


class _FrameSampler:
    def __init__(self, sample_fps: float, stride_seconds: float, cfg=None):
        steps = float(sample_fps * stride_seconds)
        if sample_fps != 8 or not math.isfinite(steps) or steps < 1 or not steps.is_integer():
            raise ValueError("F42 需要以 8 Hz 采样，clip 步长必须为采样间隔的整数倍")
        self._period = 1 / sample_fps
        self._stride = int(steps)
        self._stream = 0
        self._cfg = cfg if cfg is not None else default_config().data
        self.reset()

    def reset(self) -> None:
        self._stream += 1
        self._previous = None
        self._previous_time = None
        self._origin = 0.0
        self._source_index = 0
        self._sample_index = 0
        self._next_clip = CLIP_SIZE - 1
        self._sampled = deque(maxlen=CLIP_SIZE)
        self._motion = HumanMotion(self._cfg)

    def push(self, frame: np.ndarray, timestamp: float) -> list[_Clip]:
        if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
            raise ValueError("输入帧应为非空 uint8 BGR 图像")
        timestamp = float(timestamp)
        if not math.isfinite(timestamp):
            raise ValueError("输入时间戳必须是有限秒数")
        if self._previous is not None:
            if timestamp < self._previous_time or timestamp - self._previous_time > 2 or frame.shape != self._previous.shape:
                self.reset()
            elif timestamp == self._previous_time:
                return []
        if self._previous is None:
            self._origin = timestamp
            self._previous = frame
            self._previous_time = timestamp
        else:
            self._source_index += 1

        clips = []
        frame_interval = timestamp - self._previous_time or self._period
        target = self._origin + self._sample_index * self._period
        while target <= timestamp + 1e-7:
            # Match the batch sampler's round-to-even choice at half a source frame.
            distance = (target - self._previous_time) - (timestamp - target)
            if abs(distance) <= 1e-7:
                distance = 1 if self._source_index % 2 == 0 else -1
            nearest = self._previous if distance < 0 else frame
            rgb = cv2.cvtColor(nearest, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA).transpose(2, 0, 1)
            state, _mask, _row = self._motion.update(rgb, target, frame_index=self._sample_index)
            self._sampled.append((target, rgb, resized, state))
            if self._sample_index == self._next_clip:
                times, _rgbs, tensors, states = zip(*self._sampled)
                clips.append(_Clip(np.stack(tensors), np.stack(states), times[0], timestamp,
                                   frame_interval, self._stream))
                self._next_clip += self._stride
            self._sample_index += 1
            target = self._origin + self._sample_index * self._period
        self._previous = frame.copy()
        self._previous_time = timestamp
        return clips


class _OnnxModel:
    def __init__(self, model_dir: Path, history_seconds: float, cpu_threads: int, model_version: str):
        import onnxruntime as ort

        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = cpu_threads
        providers = ["CPUExecutionProvider"]
        self._clip = ort.InferenceSession(str(model_dir / MODEL_FILES[0]), sess_options=options, providers=providers)
        self._head = ort.InferenceSession(str(model_dir / MODEL_FILES[1]), sess_options=options, providers=providers)
        self._history_seconds = history_seconds
        self._model_version = model_version
        self._history = deque(maxlen=64)
        self._stream = None

    def predict(self, clip: _Clip) -> Prediction:
        started = time.perf_counter()
        if clip.stream != self._stream:
            self._history.clear()
            self._stream = clip.stream
        context, logit, current, future, curve, future_logit = self._clip.run(
            ["clip_context", "clip_logit", "current_probability", "future_probability",
             "future_risk_curve", "future_logit"],
            {"frames": clip.frames[None], "history_motion": clip.motion[None]},
        )
        self._history.append((clip.start, context[0], logit[0], future_logit[0]))
        while clip.start - self._history[0][0] > self._history_seconds:
            self._history.popleft()
        starts, contexts, logits, future_logits = zip(*self._history)
        times = np.asarray([start - starts[0] for start in starts], dtype=np.float32)
        duration = max(1 / 8, clip.observed_until + clip.frame_interval - starts[0])
        count = len(times)
        head_risk, temporal_valid = self._head.run(
            ["fall_probability", "temporal_valid_output"],
            {
                "clip_context": np.stack(contexts)[None],
                "clip_logits": np.asarray(logits, dtype=np.float32)[None],
                "future_logits": np.asarray(future_logits, dtype=np.float32)[None],
                "clip_mask": np.ones((1, count), dtype=bool),
                "clip_time": times[None],
                "video_duration": np.asarray([duration], dtype=np.float32),
                "temporal_valid": np.asarray([count >= 3 and times[-1] >= .75], dtype=bool),
            },
        )
        return Prediction(
            risk=float(head_risk[0]), current_probability=float(current[0]), future_probability=float(future[0]),
            future_risk_curve=tuple(map(float, curve.reshape(-1))), clip_count=count,
            temporal_valid=bool(temporal_valid[0]), model_version=self._model_version,
            inference_ms=(time.perf_counter() - started) * 1000, timestamp_seconds=clip.observed_until,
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
        self._model = _OnnxModel(resolve_model_dir(model_dir), history_seconds, cpu_threads, model_version)

    def push(self, frame: np.ndarray, timestamp_seconds: float) -> Prediction | None:
        latest = None
        for clip in self._sampler.push(frame, timestamp_seconds):
            latest = self._model.predict(clip)
        return latest

    def reset(self) -> None:
        self._sampler.reset()


def _tensor_views(frame_buffer, motion_buffer) -> tuple[np.ndarray, np.ndarray]:
    frames = np.frombuffer(frame_buffer, dtype=np.uint8).reshape(_FRAME_SHAPE)
    motion = np.frombuffer(motion_buffer, dtype=np.float32).reshape(_MOTION_SHAPE)
    return frames, motion


def _worker_main(connection: Connection, parameters: tuple, frame_buffer, motion_buffer) -> None:
    try:
        model = _OnnxModel(*parameters)
        frames, motion = _tensor_views(frame_buffer, motion_buffer)
        connection.send((True, None))
        while True:
            timing = connection.recv()
            connection.send((True, model.predict(_Clip(frames, motion, *timing))))
    except (BrokenPipeError, EOFError):
        pass
    except Exception as error:
        try:
            connection.send((False, f"{type(error).__name__}: {error}"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        connection.close()


class InferenceWorker:
    """Owner-thread API. Each failed ONNX process can be replaced on the next clip."""

    def __init__(self, model_dir: str | Path | None = None, sample_fps: float = 8, stride_seconds: float = .25,
                 history_seconds: float = 6, cpu_threads: int = 4, model_version: str = MODEL_VERSION,
                 startup_timeout: float = 30, inference_timeout: float = 10):
        _runtime_parameters(history_seconds, cpu_threads)
        self._sampler = _FrameSampler(sample_fps, stride_seconds)
        self._parameters = (resolve_model_dir(model_dir), history_seconds, cpu_threads, model_version)
        self._startup_timeout = startup_timeout
        self._inference_timeout = inference_timeout
        self._context = multiprocessing.get_context("spawn")
        self._frame_buffer = self._context.RawArray("B", math.prod(_FRAME_SHAPE))
        self._motion_buffer = self._context.RawArray("f", math.prod(_MOTION_SHAPE))
        self._frames, self._motion = _tensor_views(self._frame_buffer, self._motion_buffer)
        self._process = None
        self._connection = None

    def _receive(self, timeout: float) -> Prediction | None:
        if not self._connection.poll(timeout):
            raise TimeoutError(f"等待推理子进程响应超过 {timeout:g} 秒")
        ok, value = self._connection.recv()
        if not ok:
            raise RuntimeError(value)
        return value

    def start(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self.close()
        parent, child = self._context.Pipe()
        process = self._context.Process(target=_worker_main,
                                        args=(child, self._parameters, self._frame_buffer, self._motion_buffer),
                                        daemon=True)
        try:
            process.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self._process, self._connection = process, parent
        try:
            self._receive(self._startup_timeout)
        except (EOFError, OSError, RuntimeError) as error:
            self.close()
            raise RuntimeError(f"无法启动推理子进程：{error or type(error).__name__}") from error

    def push(self, frame: np.ndarray, timestamp_seconds: float) -> Prediction | None:
        latest = None
        for clip in self._sampler.push(frame, timestamp_seconds):
            try:
                self.start()
                # Only one request can be in flight, so a reply releases both shared tensors.
                np.copyto(self._frames, clip.frames)
                np.copyto(self._motion, clip.motion)
                self._connection.send((clip.start, clip.observed_until, clip.frame_interval, clip.stream))
                latest = self._receive(self._inference_timeout)
            except (EOFError, OSError, RuntimeError) as error:
                self.close()
                raise RuntimeError(f"推理子进程失败：{error or type(error).__name__}") from error
        return latest

    def reset(self) -> None:
        self._sampler.reset()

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


def self_test(model_dir: str | Path | None = None) -> dict:
    directory = resolve_model_dir(model_dir)
    predictor = StreamPredictor(directory)
    frame = np.zeros((128, 192, 3), dtype=np.uint8)
    result = None
    for index in range(14):
        result = predictor.push(frame, index / 8) or result
    scores = (result.risk, result.current_probability, result.future_probability, *result.future_risk_curve) if result else ()
    if result is None or result.clip_count != 4 or not result.temporal_valid or not all(0 <= value <= 1 for value in scores):
        raise RuntimeError("F42 推理自检输出无效")
    return {"provider": "CPUExecutionProvider", "model_dir": str(directory), **asdict(result)}
