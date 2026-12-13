from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence
import cv2
import numpy as np
DECODE_PROTOCOL = 'sequential-prefix-v1'

@dataclass
class VideoMeta:
    path: str
    num_frames: int
    fps: float
    width: int
    height: int
    decode_protocol: str = ''


def read_video_meta(path: str | Path) -> VideoMeta:
    capture = cv2.VideoCapture(str(path))
    num_frames = width = height = 0
    try:
        if not capture.isOpened():
            raise RuntimeError(f'无法打开视频：{path}')
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        if not np.isfinite(fps) or fps <= 0:
            raise ValueError(f'视频缺少可信FPS：{path}。请修复时间元数据，不能默认25FPS计算提前量')
        while True:
            (ok, frame) = capture.read()
            if not ok or frame is None or frame.size == 0:
                break
            (current_height, current_width) = frame.shape[:2]
            if num_frames and (current_width, current_height) != (width, height):
                raise ValueError(f'视频解码分辨率在第{num_frames}帧变化：{path}')
            (width, height) = (current_width, current_height)
            num_frames += 1
    finally:
        capture.release()
    if num_frames < 1:
        raise ValueError(f'视频没有可解码画面：{path}')
    return VideoMeta(path=str(path), num_frames=num_frames, fps=fps, width=width, height=height, decode_protocol=DECODE_PROTOCOL)

def _convert_frame(frame: np.ndarray, rgb: bool) -> np.ndarray:
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if rgb else frame


def iter_selected_frames(path: str | Path, frame_indices: Sequence[int], *, rgb: bool=True):
    indices = [int(x) for x in frame_indices]
    if not indices or indices != sorted(set(indices)) or indices[0] < 0:
        raise ValueError('流式选帧需要非空、非负、严格递增索引')
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise RuntimeError(f'无法打开视频：{path}')
        current = 0
        for target in indices:
            while current <= target:
                (ok, frame) = capture.read()
                if not ok or frame is None or frame.size == 0:
                    raise RuntimeError(f'视频实际解码在第{current}帧结束，目标帧为{target}：{path}。若源文件已改变，请重新构建该数据集缓存')
                current += 1
            yield _convert_frame(frame, rgb)
    finally:
        capture.release()

def motion_state_update(frame, min_area_ratio: float=0.001, carry=None):
    if carry is None:
        previous = np.array([0.5, 0.5, 0.25, 0.5, 0.5, 0.125], dtype=np.float32)
        previous_gray = None
    else:
        (previous, previous_gray) = carry
    (height, width) = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY) if frame.ndim == 3 else frame
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    min_area = max(1, int(height * width * min_area_ratio))
    if previous_gray is None:
        return (previous.copy(), (previous, gray))
    diff = cv2.absdiff(gray, previous_gray)
    previous_gray = gray
    (_, mask) = cv2.threshold(diff, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=2)
    (contours, _) = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = [contour for contour in contours if cv2.contourArea(contour) >= min_area]
    if contours:
        (x, y, box_width, box_height) = cv2.boundingRect(max(contours, key=cv2.contourArea))
        cx = (x + box_width * 0.5) / max(width, 1)
        cy = (y + box_height * 0.5) / max(height, 1)
        norm_width = box_width / max(width, 1)
        norm_height = box_height / max(height, 1)
        aspect = norm_width / max(norm_height, 1e-06)
        area = norm_width * norm_height
        current = np.array([cx, cy, norm_width, norm_height, min(aspect, 4.0) / 4.0, min(area, 1.0)], dtype=np.float32)
        previous = 0.7 * previous + 0.3 * current
    return (previous.copy(), (previous, gray))

def estimate_motion_states_iter(frames, min_area_ratio: float=0.001) -> np.ndarray:
    (states, carry) = ([], None)
    for frame in frames:
        (state, carry) = motion_state_update(frame, min_area_ratio, carry)
        states.append(state)
    return np.stack(states, axis=0).astype(np.float32)


def samples_for_inference(path, cfg=None, *, person_weights=None, person_device=None, detector=None, detection_cache=None):
    import math
    from copy import copy
    from .human import HumanMotion
    if cfg is None:
        from .config import default_config
        cfg = default_config().data
    cfg = copy(getattr(cfg, 'data', cfg))
    if person_weights is not None:
        cfg.human_weights = str(person_weights)
    if person_device is not None:
        cfg.human_device = str(person_device)
    if cfg.state_source != 'motion8' or not cfg.human_enabled:
        raise ValueError('F42 requires human_enabled=True and state_source=motion8')
    meta = read_video_meta(path)
    stride = meta.fps / cfg.sample_fps
    hi = max(0, meta.num_frames - (int(math.ceil((cfg.history_frames-1) * stride)) + 1))
    if hi <= 0:
        starts = [0]
    else:
        starts = list(range(0, hi + 1, max(1, round(.25 * meta.fps))))
        if starts[-1] != hi:
            starts.append(hi)
        if len(starts) > 64:
            starts = [starts[i] for i in np.linspace(0, len(starts) - 1, 64).astype(int)]
        starts = sorted(set(starts))
    clips, motions = [None] * len(starts), [None] * len(starts)
    cache = {} if detection_cache is None else detection_cache
    events = {}
    last_frames = {}
    for clip_index, start in enumerate(starts):
        indices = np.rint(start + np.arange(cfg.history_frames) * stride).astype(np.int64).clip(0, meta.num_frames - 1)
        unique, counts = np.unique(indices, return_counts=True)
        last_frames[clip_index] = int(unique[-1])
        for frame_index, copies in zip(unique, counts, strict=True):
            events.setdefault(int(frame_index), []).append((clip_index, int(copies)))
    active = {}
    ordered = sorted(events)
    iterator = iter_selected_frames(path, ordered, rgb=True)
    try:
        for frame_index, rgb in zip(ordered, iterator, strict=True):
            resized = cv2.resize(rgb, (cfg.input_size, cfg.input_size), interpolation=cv2.INTER_AREA).transpose(2, 0, 1).copy()
            for clip_index, copies in events.pop(frame_index):
                if clip_index not in active:
                    active[clip_index] = (HumanMotion(cfg, detector=detector, detection_cache=cache), [], [])
                extractor, images, states = active[clip_index]
                for _ in range(copies):
                    state, _, _ = extractor.update(rgb, frame_index/meta.fps, frame_index=frame_index)
                    states.append(state)
                    images.append(resized)
                if frame_index == last_frames[clip_index]:
                    clips[clip_index] = np.stack(images)
                    motions[clip_index] = np.stack(states)
                    del active[clip_index]
            del rgb
    finally:
        iterator.close()
    times = np.asarray(starts, dtype=np.float32) / meta.fps
    return {'frames': np.stack(clips), 'history_motion': np.stack(motions), 'clip_time': times,
            'video_duration': np.asarray(max(meta.num_frames/meta.fps, 1/meta.fps), dtype=np.float32),
            'temporal_valid': np.asarray(len(starts) >= 3 and times[-1]-times[0] >= .75, dtype=bool)}
