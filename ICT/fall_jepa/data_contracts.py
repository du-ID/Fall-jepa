from __future__ import annotations
from pathlib import Path
import numpy as np

def sampling_step(cfg, fps):
    return float(fps) / cfg.sample_fps

def sample_indices(start, num_frames, cfg, fps):
    total = cfg.history_frames + cfg.future_frames
    intended = np.rint(start + np.arange(total) * sampling_step(cfg, fps)).astype(np.int64)
    valid = (intended >= 0) & (intended < num_frames)
    valid[1:] &= intended[1:] != intended[:-1]
    return (intended.clip(0, max(num_frames - 1, 0)).tolist(), intended, valid)

def future_targets(record, sample, now, future_times, frame_valid, cfg, fps):
    if record.label == 0:
        curve = np.zeros(len(future_times), np.float32)
        curve[~np.asarray(frame_valid, bool)] = -1
        return (curve, 0.0 if np.any(frame_valid) else -1.0, 0.0, 1)
    (onset, source) = (float(getattr(record, 'onset_s', -1)), 1)
    if onset < 0 and getattr(record, 'start', -1) >= 0:
        onset = float(record.start)
    if onset < 0 and cfg.weak_event_labels and sample.event_reliable:
        (onset, source) = (sample.event_center / fps, 2)
    if onset < 0:
        return (np.full(len(future_times), -1, np.float32), -1.0, float(sample.label), 0)
    current = float(now >= onset and (record.event_end_s < 0 or now <= record.event_end_s))
    if source == 2:
        current = float(sample.label)
    if now >= onset:
        return (np.full(len(future_times), -1, np.float32), -1.0, current, source)
    curve = (np.asarray(future_times) >= onset).astype(np.float32)
    curve[~np.asarray(frame_valid, bool)] = -1
    valid = curve >= 0
    future_label = float(curve[valid].max()) if valid.any() else -1.0
    return (curve, future_label, current, source)

def assert_disjoint_records(records):
    (paths, groups) = ({}, {})
    for record in records:
        split = 'val' if record.split == 'validation' else record.split
        if split not in {'train', 'val', 'test'}:
            raise ValueError(f'视频缺少合法split：{record.path} -> {split!r}')
        path = str(Path(record.path).resolve())
        if path in paths:
            raise ValueError(f'视频重复或泄漏：{record.path}')
        paths[path] = split
        group = getattr(record, 'group_id', '')
        if group:
            if group in groups and groups[group] != split:
                raise ValueError(f'同一来源组跨集合：{group}')
            groups[group] = split
    return True
