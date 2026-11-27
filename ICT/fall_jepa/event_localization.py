from __future__ import annotations
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict
import hashlib, json, math
import numpy as np
from .video_io import read_video_meta, iter_selected_frames, estimate_motion_states_iter

@dataclass
class EventLocalizationResult:
    center_frame: int
    confidence: float
    peak_score: float
    scan_frames: int
    algorithm_version: str
    reliable: bool
    reason: str

def _moving_average(x: np.ndarray, window: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    window = max(1, int(window))
    if window <= 1 or x.size <= 1:
        return x.copy()
    pad_left = window // 2
    pad_right = window - 1 - pad_left
    padded = np.pad(x, (pad_left, pad_right), mode='edge')
    kernel = np.ones(window, dtype=np.float32) / float(window)
    return np.convolve(padded, kernel, mode='valid').astype(np.float32)

def _smooth_states(states: np.ndarray, window: int) -> np.ndarray:
    if states.ndim != 2 or states.shape[0] == 0:
        return states
    out = np.empty_like(states, dtype=np.float32)
    for dim in range(states.shape[1]):
        out[:, dim] = _moving_average(states[:, dim], window)
    return out

def _positive_normalize(x: np.ndarray) -> np.ndarray:
    x = np.maximum(np.asarray(x, dtype=np.float32), 0.0)
    if x.size == 0:
        return x
    scale = float(np.percentile(x, 90))
    if not math.isfinite(scale) or scale <= 1e-08:
        scale = float(np.max(x))
    if not math.isfinite(scale) or scale <= 1e-08:
        return np.zeros_like(x)
    return np.clip(x / scale, 0.0, 2.0)

def _build_scan_indices(num_frames: int, fps: float, scan_fps: float, max_scan_frames: int) -> list[int]:
    if num_frames <= 0:
        return [0]
    scan_fps = max(float(scan_fps), 0.25)
    fps = max(float(fps), 1e-06)
    step = max(1, int(round(fps / scan_fps)))
    indices = list(range(0, num_frames, step))
    if indices[-1] != num_frames - 1:
        indices.append(num_frames - 1)
    max_scan_frames = int(max_scan_frames)
    if max_scan_frames > 0 and len(indices) > max_scan_frames:
        pick = np.linspace(0, len(indices) - 1, num=max_scan_frames).astype(int)
        indices = [indices[i] for i in pick]
    return sorted(set((int(x) for x in indices)))

def _event_score(states: np.ndarray, frame_indices: list[int], temporal_window: int, smooth_window: int) -> tuple[np.ndarray, Dict[str, np.ndarray]]:
    n = int(states.shape[0])
    if n == 0:
        return (np.zeros(0, dtype=np.float32), {})
    states_s = _smooth_states(states, max(1, smooth_window))
    cy = states_s[:, 1]
    height = states_s[:, 3]
    aspect = states_s[:, 4]
    area = states_s[:, 5]
    w = max(1, int(temporal_window))
    idx_arr = np.asarray(frame_indices, dtype=np.float32)
    down = np.zeros(n, dtype=np.float32)
    aspect_inc = np.zeros(n, dtype=np.float32)
    height_dec = np.zeros(n, dtype=np.float32)
    area_change = np.zeros(n, dtype=np.float32)
    stillness = np.zeros(n, dtype=np.float32)
    state_delta = np.linalg.norm(np.diff(states_s[:, :4], axis=0, prepend=states_s[:1, :4]), axis=1)
    for i in range(n):
        j = max(0, i - w)
        dt = max(float(idx_arr[i] - idx_arr[j]), 1.0)
        down[i] = max(0.0, float(cy[i] - cy[j])) / dt
        aspect_inc[i] = max(0.0, float(aspect[i] - aspect[j])) / dt
        height_dec[i] = max(0.0, float(height[j] - height[i])) / dt
        area_change[i] = abs(float(area[i] - area[j])) / dt
        pre_lo = max(0, i - w)
        post_hi = min(n, i + w + 1)
        pre_motion = float(np.mean(state_delta[pre_lo:i + 1])) if i >= pre_lo else 0.0
        post_motion = float(np.mean(state_delta[i + 1:post_hi])) if post_hi > i + 1 else pre_motion
        stillness[i] = max(0.0, pre_motion - post_motion)
    components = {'down': _positive_normalize(down), 'aspect_inc': _positive_normalize(aspect_inc), 'height_dec': _positive_normalize(height_dec), 'stillness': _positive_normalize(stillness), 'area_change': _positive_normalize(area_change)}
    score = 1.0 * components['down'] + 0.8 * components['aspect_inc'] + 0.8 * components['height_dec'] + 0.6 * components['stillness'] + 0.2 * components['area_change']
    score = _moving_average(score, max(1, smooth_window))
    return (score.astype(np.float32), components)

def _confidence_from_score(score: np.ndarray) -> float:
    if score.size == 0 or not np.isfinite(score).any():
        return 0.0
    finite = score[np.isfinite(score)]
    peak = float(np.max(finite))
    median = float(np.median(finite))
    mad = float(np.median(np.abs(finite - median)))
    prominence = max(0.0, peak - median) / max(1.4826 * mad, 1e-06)
    prominence_term = 1.0 - math.exp(-prominence / 3.0)
    amplitude_term = min(max(peak / 2.5, 0.0), 1.0)
    return float(np.clip(0.7 * prominence_term + 0.3 * amplitude_term, 0.0, 1.0))

def localize_fall_event(video_path, cfg_data):
    meta = read_video_meta(video_path)
    indices = _build_scan_indices(meta.num_frames, meta.fps, 5.0, 256)
    states = estimate_motion_states_iter(iter_selected_frames(video_path, indices), cfg_data.min_motion_area)
    score, _ = _event_score(states, indices, 3, 5)
    if score.size == 0 or not np.isfinite(score).any():
        center, confidence, peak = meta.num_frames // 2, 0.0, 0.0
    else:
        peak_index = int(np.nanargmax(score))
        center = indices[peak_index]
        confidence = _confidence_from_score(score)
        peak = float(score[peak_index])
    return EventLocalizationResult(center, confidence, peak, len(indices), 'v4_directional_causal_motion', confidence >= 0.4, 'directional_motion')


class EventLocalizationCache:
    def __init__(self, path, cfg_data):
        self.path = Path(path)
        self.cfg = cfg_data
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.is_file() else {}
        self.dirty = False

    def _key(self, path):
        p = Path(path)
        stat = p.stat()
        payload = f'{p.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|B41-motion6-event-v1|{self.cfg.min_motion_area}'
        return hashlib.sha256(payload.encode()).hexdigest()

    def get_or_compute(self, path):
        key = self._key(path)
        if key not in self.data:
            self.data[key] = asdict(localize_fall_event(path, self.cfg))
            self.dirty = True
            self.flush()
        return EventLocalizationResult(**self.data[key])

    def flush(self):
        if self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + '.tmp')
            temporary.write_text(json.dumps(self.data, ensure_ascii=False), encoding='utf-8')
            temporary.replace(self.path)
            self.dirty = False
