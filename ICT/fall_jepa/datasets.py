from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple
import csv, hashlib, json, math, random, re
import cv2
import numpy as np
import torch
from torch.utils.data import Dataset
from .event_localization import EventLocalizationCache, EventLocalizationResult
from .data_contracts import sample_indices, sampling_step, future_targets, assert_disjoint_records
from .video_io import list_videos, read_video_meta, iter_selected_frames, motion_state_update, VideoMeta, DECODE_PROTOCOL
FALL_KEYWORDS = ['fall', 'fallen', 'falling', '跌倒', '摔倒']
NONFALL_KEYWORDS = ['nonfall', 'non_fall', 'no_fall', 'nofall', 'normal', 'adl', 'walk', 'walking', 'sit', 'sitting', 'sit_down', 'bend', 'bending', 'stand', 'standing', 'squat', 'squatting', 'kneel', 'pickup', 'other', 'daily', 'lie', 'lay', 'rest', 'notfall', 'not_fall']

@dataclass
class VideoRecord:
    path: str
    label: int
    start: float = -1.0
    end: float = -1.0
    dataset: str = 'custom'
    split: str = ''
    action_prefix: str = ''
    group_id: str = ''
    onset_s: float = -1.0
    impact_s: float = -1.0
    event_end_s: float = -1.0
    annotation_source: str = ''

@dataclass
class ClipSampleMeta:
    video_index: int
    start: int
    label: float
    sample_weight: float
    event_center: int = -1
    event_confidence: float = 0.0
    event_reliable: bool = False

def infer_action_prefix(path: str | Path) -> str:
    stem = Path(path).stem
    parts = re.split('[_\\-\\s]+', stem)
    if len(parts) >= 2 and parts[0].isalpha() and parts[1].isalpha():
        return f'{parts[0].upper()}_{parts[1].upper()}'
    return parts[0].upper() if parts and parts[0] else ''

def infer_label_from_path(path: str | Path, root: str | Path | None=None) -> int:
    path_obj = Path(path)
    if root is not None:
        try:
            label_text = str(path_obj.relative_to(Path(root)))
        except Exception:
            label_text = '/'.join(path_obj.parts[-4:])
    else:
        label_text = '/'.join(path_obj.parts[-4:])
    text = label_text.lower().replace('-', '_').replace(' ', '_')
    if any((k in text for k in NONFALL_KEYWORDS)):
        return 0
    if any((k in text for k in FALL_KEYWORDS)):
        return 1
    return 0

def _stable_rand(path: str, seed: int) -> float:
    digest = hashlib.md5((str(seed) + path).encode('utf-8')).hexdigest()
    return int(digest[:8], 16) / 4294967295

def _safe_float(value: Any, default: float=-1.0) -> float:
    try:
        return default if value is None or value == '' else float(value)
    except Exception:
        return default

def _split_from_random_key(key: str, seed: int, train_split: float, val_split: float) -> str:
    r = _stable_rand(key, seed)
    if r < train_split:
        return 'train'
    if r < train_split + val_split:
        return 'val'
    return 'test'

def scan_folder_dataset(root: str | Path, dataset_name: str, seed: int=42, train_split: float=0.8, val_split: float=0.1) -> List[VideoRecord]:
    root = Path(root)
    records: List[VideoRecord] = []
    for path in list_videos(root):
        records.append(VideoRecord(path=str(path), label=infer_label_from_path(path, root=root), dataset=dataset_name, split=_split_from_random_key(str(Path(path).relative_to(root)).replace('\\', '/'), seed, train_split, val_split), action_prefix=infer_action_prefix(path)))
    return records

def read_metadata_csv(path: str | Path, root: str | Path='') -> List[VideoRecord]:
    root_obj = Path(root) if root else None
    records: List[VideoRecord] = []
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw = row.get('path') or row.get('video') or row.get('video_path') or row.get('file') or row.get('filename')
            if raw is None:
                raise ValueError('metadata CSV 必须包含 path/video/video_path/file/filename 列')
            vp = Path(raw)
            if not vp.is_absolute() and root_obj is not None:
                vp = root_obj / vp
            raw_label = str(row.get('label', row.get('class', infer_label_from_path(vp)))).lower()
            if raw_label in {'1', '2', 'fall', 'falling', 'fallen', 'true', 'yes'}:
                label = 1
            elif raw_label in {'0', 'nonfall', 'non_fall', 'no_fall', 'non-fall', 'no-fall', 'normal', 'adl', 'other', 'false', 'no'}:
                label = 0
            else:
                raise ValueError(f'metadata存在未知标签{raw_label!r}：{vp}；请明确映射到0/1')
            split = str(row.get('split', '')).strip().lower()
            records.append(VideoRecord(path=str(vp), label=label, start=_safe_float(row.get('start', -1), -1.0), end=_safe_float(row.get('end', -1), -1.0), dataset=str(row.get('dataset', 'custom')), split='val' if split == 'validation' else split, action_prefix=str(row.get('action_prefix', infer_action_prefix(vp))), group_id=str(row.get('group_id', '')), onset_s=_safe_float(row.get('onset_s'), -1), impact_s=_safe_float(row.get('impact_s'), -1), event_end_s=_safe_float(row.get('event_end_s'), -1), annotation_source=str(row.get('annotation_source', ''))))
    return records

def _unique_clamped_starts(candidates: List[int], lo: int, hi: int, required: int, min_gap: int=1) -> List[int]:
    (lo, hi) = (int(lo), int(max(lo, hi)))
    required = max(1, int(required))
    min_gap = max(1, int(min_gap))
    ordered: List[int] = []
    for raw in candidates:
        value = int(np.clip(raw, lo, hi))
        if value not in ordered:
            ordered.append(value)
    selected: List[int] = []
    for value in sorted(ordered):
        if not selected or value - selected[-1] >= min_gap:
            selected.append(value)
        if len(selected) >= required:
            return selected
    pool_size = max(required * 8, hi - lo + 1)
    pool = np.linspace(lo, hi, num=max(pool_size, 1)).round().astype(int).tolist()
    for value in sorted(set(pool)):
        if value in selected:
            continue
        if all((abs(value - existing) >= min_gap for existing in selected)):
            selected.append(value)
        if len(selected) >= required:
            break
    return sorted(selected)

def _adaptive_train_starts(lo: int, hi: int, fps: float, cfg_data, rng: random.Random) -> List[int]:
    (lo, hi) = (int(lo), int(max(lo, hi)))
    if hi <= lo:
        return [lo]
    fps = max(float(fps), 1e-06)
    min_count = max(1, int(getattr(cfg_data, 'train_min_clips_per_video', 1)))
    max_count = max(min_count, int(getattr(cfg_data, 'train_max_clips_per_video', 6)))
    target_spacing = max(float(getattr(cfg_data, 'train_target_clip_spacing_seconds', 0.5)), 1.0 / fps)
    min_gap = max(1, int(round(float(getattr(cfg_data, 'train_min_start_gap_seconds', 0.25)) * fps)))
    available_seconds = (hi - lo) / fps
    desired = 1 + int(np.floor(available_seconds / target_spacing))
    desired = max(min_count, min(max_count, desired))
    capacity = 1 + (hi - lo) // min_gap
    desired = max(1, min(desired, capacity, hi - lo + 1))
    base = np.linspace(lo, hi, num=desired).round().astype(int).tolist()
    jitter_ratio = max(0.0, min(0.45, float(getattr(cfg_data, 'train_sampling_jitter_ratio', 0.1))))
    if desired > 2 and jitter_ratio > 0:
        nominal_gap = max(1, int(round((hi - lo) / max(desired - 1, 1))))
        jitter = max(0, int(round(nominal_gap * jitter_ratio)))
        for index in range(1, len(base) - 1):
            base[index] += rng.randint(-jitter, jitter) if jitter > 0 else 0
    return _unique_clamped_starts(base, lo, hi, desired, min_gap=min_gap)

def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def build_records(cfg_data):
    manifest = getattr(cfg_data, 'metadata_csv', '') or getattr(cfg_data, 'split_manifest', '')
    if manifest:
        records = read_metadata_csv(manifest, cfg_data.data_root)
    else:
        records = scan_folder_dataset(cfg_data.data_root, 'kaggle', cfg_data.split_seed, .8, .1)
    assert_disjoint_records(records)
    return records


def _dense_eval_starts(lo, hi, cfg, fps):
    if hi <= lo:
        return [lo]
    starts = list(range(lo, hi + 1, max(1, round(.25 * fps))))
    if starts[-1] != hi:
        starts.append(hi)
    if len(starts) > 64:
        picks = np.linspace(0, len(starts) - 1, 64).astype(int)
        starts = [starts[i] for i in picks]
    return sorted(set(starts))


class FallVideoDataset(Dataset):
    def __init__(self, records, cfg_data, split='train'):
        self.records = [r for r in records if r.split == split]
        self.cfg = cfg_data
        self.split = split
        self.pretraining = cfg_data.cache_namespace.startswith('pretrain')
        self.use_cache = getattr(cfg_data, 'cache_clips', True)
        self.cache_dir = Path(cfg_data.clip_cache_dir) / cfg_data.cache_namespace / split
        self.rng = random.Random(cfg_data.seed + {'train': 0, 'val': 1, 'test': 2}[split])
        self.samples = []
        self.video_meta = {}
        meta_path = Path(cfg_data.video_meta_cache)
        registry = json.loads(meta_path.read_text(encoding='utf-8')) if meta_path.is_file() else {}
        store = EventLocalizationCache(cfg_data.event_cache_path, cfg_data)
        for vi, rec in enumerate(self.records):
            path = Path(rec.path)
            stat = path.stat()
            key = hashlib.sha256(f'{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}'.encode()).hexdigest()
            item = registry.get(key)
            if item and item.get('decode_protocol') == DECODE_PROTOCOL:
                meta = VideoMeta(**item)
                meta.path = rec.path
            else:
                meta = read_video_meta(rec.path)
                registry[key] = asdict(meta)
                _write_json(meta_path, registry)
            self.video_meta[vi] = meta
            stride = sampling_step(cfg_data, meta.fps)
            steps = cfg_data.history_frames + cfg_data.future_frames if self.pretraining else cfg_data.history_frames
            hi = max(0, meta.num_frames - (int(math.ceil((steps - 1) * stride)) + 1))
            event = None
            weak = cfg_data.weak_event_labels and split == 'train'
            if weak and rec.label == 1 and rec.start < 0 and rec.end < 0 and rec.onset_s < 0:
                event = store.get_or_compute(rec.path)
            if rec.label == 1 and rec.onset_s >= 0:
                event = EventLocalizationResult(int(round(rec.onset_s * meta.fps)), 1., 1., 0, 'human', True, 'human')
            if split == 'train':
                if self.pretraining:
                    count = cfg_data.clips_per_video_train
                    candidates = [self.rng.randint(0, hi) if hi > 0 else 0 for _ in range(count)]
                    starts = _unique_clamped_starts(candidates, 0, hi, count)
                else:
                    starts = _adaptive_train_starts(0, hi, meta.fps, cfg_data, self.rng)
            elif self.pretraining:
                count = cfg_data.clips_per_video_eval
                starts = [0] if count <= 1 or hi <= 0 else np.linspace(0, hi, count).astype(int).tolist()
            else:
                starts = _dense_eval_starts(0, hi, cfg_data, meta.fps)
            for start in sorted(int(x) for x in starts):
                if rec.onset_s >= 0:
                    now = (start + (cfg_data.history_frames - 1) * stride) / meta.fps
                    label = float(now >= rec.onset_s and (rec.event_end_s < 0 or now <= rec.event_end_s))
                elif rec.start >= 0 and rec.end >= 0:
                    future_start = (start + cfg_data.history_frames * stride) / meta.fps
                    future_end = (start + (cfg_data.history_frames + cfg_data.future_frames) * stride) / meta.fps
                    label = float(rec.label == 1 and max(future_start, rec.start) <= min(future_end, rec.end))
                elif weak and rec.label == 1 and event and event.reliable:
                    center = round(start + .5 * (cfg_data.history_frames + cfg_data.future_frames - 1) * stride)
                    positive = max(1, round(.75 * meta.fps))
                    distance = abs(center - event.center_frame)
                    label = 1. if distance <= positive else -1.
                else:
                    label = float(rec.label)
                self.samples.append(ClipSampleMeta(vi, start, label, 1., event.center_frame if event else -1,
                    event.confidence if event else 0., event.reliable if event else False))
        store.flush()

    def __len__(self):
        return len(self.samples)

    def cache_path(self, idx):
        sample = self.samples[idx]
        rec = self.records[sample.video_index]
        stat = Path(rec.path).stat()
        payload = ['B41-motion6-uint8-v1', str(Path(rec.path).resolve()), stat.st_size, stat.st_mtime_ns,
            asdict(rec), asdict(sample), self.cfg.input_size, self.cfg.history_frames, self.cfg.future_frames,
            self.cfg.sample_fps, self.cfg.min_motion_area, self.cfg.weak_event_labels]
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return self.cache_dir / (key + '.pt')

    def __getitem__(self, idx):
        path = self.cache_path(idx)
        sample = self.samples[idx]
        rec = self.records[sample.video_index]
        if self.use_cache and path.is_file():
            result = torch.load(path, map_location='cpu', weights_only=True)
            result['video_index'] = torch.tensor(sample.video_index, dtype=torch.long)
            result['video_path'] = rec.path
            return result
        meta = self.video_meta[sample.video_index]
        indices, intended, valid = sample_indices(sample.start, meta.num_frames, self.cfg, meta.fps)
        unique, counts = np.unique(indices, return_counts=True)
        images, states, carry = [], [], None
        iterator = iter_selected_frames(rec.path, unique, rgb=True)
        try:
            for copies, frame in zip(counts, iterator):
                for _ in range(int(copies)):
                    state, carry = motion_state_update(frame, self.cfg.min_motion_area, carry)
                    states.append(state)
                resized = cv2.resize(frame, (self.cfg.input_size, self.cfg.input_size), interpolation=cv2.INTER_AREA)
                images.extend([resized.transpose(2, 0, 1).copy()] * int(copies))
        finally:
            iterator.close()
        images = np.stack(images)
        states = np.stack(states).astype(np.float32)
        h = self.cfg.history_frames
        state_mask = np.ones_like(states, dtype=bool) & valid[:, None]
        now = indices[h - 1] / meta.fps
        future_times = intended[h:] / meta.fps
        curve, future_label, current_label, source = future_targets(rec, sample, now, future_times, valid[h:], self.cfg, meta.fps)
        result = {
            'frames': torch.from_numpy(images[:h]), 'future_frames': torch.from_numpy(images[h:]),
            'frame_valid': torch.from_numpy(valid), 'history_motion': torch.from_numpy(states[:h]),
            'future_motion': torch.from_numpy(states[h:]), 'history_motion_mask': torch.from_numpy(state_mask[:h]),
            'future_motion_mask': torch.from_numpy(state_mask[h:]), 'future_label': torch.tensor(future_label),
            'current_label': torch.tensor(current_label), 'future_label_curve': torch.from_numpy(curve),
            'future_label_source': torch.tensor(source), 'timestamp': torch.tensor(now, dtype=torch.float64),
            'future_times': torch.from_numpy(future_times), 'clip_time': torch.tensor(sample.start / meta.fps),
            'label': torch.tensor(sample.label, dtype=torch.float32), 'sample_weight': torch.tensor(1.),
            'video_label': torch.tensor(float(rec.label)), 'clip_start': torch.tensor(sample.start, dtype=torch.long),
            'video_index': torch.tensor(sample.video_index, dtype=torch.long),
            'event_center': torch.tensor(sample.event_center, dtype=torch.long),
            'event_confidence': torch.tensor(sample.event_confidence), 'event_reliable': torch.tensor(sample.event_reliable),
            'video_path': rec.path, 'action_prefix': rec.action_prefix or infer_action_prefix(rec.path)}
        if self.use_cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            torch.save(result, temporary)
            temporary.replace(path)
        return result

class VideoBagDataset(Dataset):

    def __init__(self, clip_dataset: FallVideoDataset):
        self.clip_dataset = clip_dataset
        grouped: Dict[int, Dict[int, int]] = {}
        for (clip_index, sample) in enumerate(clip_dataset.samples):
            grouped.setdefault(sample.video_index, {}).setdefault(int(sample.start), clip_index)
        self.groups: List[Tuple[int, List[int]]] = []
        for (video_index, start_to_index) in grouped.items():
            indices = [start_to_index[start] for start in sorted(start_to_index)]
            self.groups.append((video_index, indices))
        self.groups.sort(key=lambda item: item[0])

    def __len__(self) -> int:
        return len(self.groups)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        (video_index, clip_indices) = self.groups[idx]
        clips = [self.clip_dataset[i] for i in clip_indices]
        rec = self.clip_dataset.records[video_index]
        starts = torch.stack([x['clip_start'] for x in clips], dim=0)
        meta = self.clip_dataset.video_meta.get(video_index)
        fps = max(float(getattr(meta, 'fps', 25.0) or 25.0), 1e-06)
        num_frames = int(getattr(meta, 'num_frames', 1) or 1)
        duration = max(num_frames / fps, 1.0 / fps)
        clip_time = starts.float() / fps
        span = float((clip_time[-1] - clip_time[0]).item()) if len(clips) >= 2 else 0.0
        min_unique = max(2, int(getattr(self.clip_dataset.cfg, 'temporal_min_unique_clips', 3)))
        min_span = float(getattr(self.clip_dataset.cfg, 'temporal_min_span_seconds', 0.75))
        temporal_valid = len(clips) >= min_unique and span >= min_span
        return {**{key: torch.stack([c[key] for c in clips]) for key in ('future_frames', 'frame_valid', 'future_motion_mask', 'history_motion_mask', 'future_label', 'current_label', 'future_label_curve', 'future_label_source', 'timestamp', 'future_times')}, 'frames': torch.stack([x['frames'] for x in clips], dim=0), 'history_motion': torch.stack([x['history_motion'] for x in clips], dim=0), 'future_motion': torch.stack([x['future_motion'] for x in clips], dim=0), 'label': torch.stack([x['label'] for x in clips], dim=0), 'sample_weight': torch.stack([x['sample_weight'] for x in clips], dim=0), 'video_label': torch.tensor(float(rec.label), dtype=torch.float32), 'clip_start': starts, 'clip_time': clip_time, 'clip_mask': torch.ones(len(clips), dtype=torch.bool), 'video_duration': torch.tensor(duration, dtype=torch.float32), 'temporal_valid': torch.tensor(temporal_valid, dtype=torch.bool), 'event_confidence': torch.stack([x['event_confidence'] for x in clips], dim=0), 'event_reliable': torch.stack([x['event_reliable'] for x in clips], dim=0), 'video_path': rec.path, 'action_prefix': rec.action_prefix or infer_action_prefix(rec.path)}

def video_bag_collate(batch: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not batch:
        raise ValueError('video_bag_collate 收到空 batch')
    batch_size = len(batch)
    max_clips = max((int(item['frames'].shape[0]) for item in batch))
    (_, t, c, h, w) = batch[0]['frames'].shape
    motion_dim = int(batch[0]['history_motion'].shape[-1])
    future_t = int(batch[0]['future_motion'].shape[1])
    frames = torch.zeros(batch_size, max_clips, t, c, h, w, dtype=batch[0]['frames'].dtype)
    history = torch.zeros(batch_size, max_clips, t, motion_dim, dtype=batch[0]['history_motion'].dtype)
    future = torch.zeros(batch_size, max_clips, future_t, motion_dim, dtype=batch[0]['future_motion'].dtype)
    labels = torch.full((batch_size, max_clips), -1.0, dtype=torch.float32)
    weights = torch.zeros(batch_size, max_clips, dtype=torch.float32)
    starts = torch.full((batch_size, max_clips), -1, dtype=torch.long)
    clip_times = torch.zeros(batch_size, max_clips, dtype=torch.float32)
    mask = torch.zeros(batch_size, max_clips, dtype=torch.bool)
    event_conf = torch.zeros(batch_size, max_clips, dtype=torch.float32)
    event_reliable = torch.zeros(batch_size, max_clips, dtype=torch.bool)
    video_labels = torch.zeros(batch_size, dtype=torch.float32)
    video_durations = torch.zeros(batch_size, dtype=torch.float32)
    temporal_valid = torch.zeros(batch_size, dtype=torch.bool)
    paths: List[str] = []
    prefixes: List[str] = []
    for (i, item) in enumerate(batch):
        k = int(item['frames'].shape[0])
        frames[i, :k] = item['frames']
        history[i, :k] = item['history_motion']
        future[i, :k] = item['future_motion']
        labels[i, :k] = item['label']
        weights[i, :k] = item['sample_weight']
        starts[i, :k] = item['clip_start']
        clip_times[i, :k] = item['clip_time']
        mask[i, :k] = True
        event_conf[i, :k] = item['event_confidence']
        event_reliable[i, :k] = item['event_reliable']
        video_labels[i] = item['video_label']
        video_durations[i] = item['video_duration']
        temporal_valid[i] = item['temporal_valid']
        paths.append(str(item['video_path']))
        prefixes.append(str(item['action_prefix']))
    extras = {}
    for key in ('future_frames', 'frame_valid', 'future_motion_mask', 'history_motion_mask', 'future_label', 'current_label', 'future_label_curve', 'future_label_source', 'timestamp', 'future_times'):
        if key in batch[0]:
            first = batch[0][key]
            fill = -1 if key in {'future_label', 'current_label', 'future_label_curve'} else 0
            padded = torch.full((batch_size, max_clips, *first.shape[1:]), fill, dtype=first.dtype)
            for (i, item) in enumerate(batch):
                padded[i, :item[key].shape[0]] = item[key]
            extras[key] = padded
    return {**extras, 'frames': frames, 'history_motion': history, 'future_motion': future, 'label': labels, 'sample_weight': weights, 'video_label': video_labels, 'video_duration': video_durations, 'temporal_valid': temporal_valid, 'clip_start': starts, 'clip_time': clip_times, 'clip_mask': mask, 'event_confidence': event_conf, 'event_reliable': event_reliable, 'video_path': paths, 'action_prefix': prefixes}


def make_datasets(cfg_data):
    records = build_records(cfg_data)
    if not records:
        raise ValueError('没有找到监督训练视频')
    datasets = tuple(FallVideoDataset(records, cfg_data, split) for split in ('train', 'val', 'test'))
    if not len(datasets[0]) or not len(datasets[1]):
        raise ValueError('训练集和验证集均不能为空')
    return datasets


def make_video_bag_datasets(cfg_data):
    return tuple(VideoBagDataset(ds) for ds in make_datasets(cfg_data))


def cache_dataset(dataset):
    clips = getattr(dataset, 'clip_dataset', dataset)
    for index in range(len(clips)):
        clips[index]

