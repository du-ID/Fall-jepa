from __future__ import annotations
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import csv
import hashlib
import io
import re
from .datasets import VideoRecord, FallVideoDataset
from .data_contracts import assert_disjoint_records


def build_pretrain_records(cfg):
    root = Path(cfg.pretrain.data_root)
    official = Path(cfg.pretrain.split_dir) / f'trainlist{cfg.pretrain.official_split:02d}.txt'
    if not official.is_file():
        raise FileNotFoundError(f'缺少UCF101官方训练划分：{official}')
    records = []
    for line in official.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        path = root / line.split()[0]
        if not path.is_file():
            raise FileNotFoundError(f'UCF101视频不存在：{path}')
        match = re.match(r'^(v_.+)_g(\d+)_c\d+$', path.stem)
        if match is None:
            raise ValueError(f'无法识别UCF101来源组：{path.name}')
        records.append(VideoRecord(str(path.resolve()), 0, dataset='ucf101', group_id=f'{match.group(1)}_g{match.group(2)}'))
    groups = sorted({r.group_id for r in records})
    if len(groups) < 2:
        raise ValueError('UCF101预训练至少需要两个独立来源组')
    def fraction(group):
        return int(hashlib.sha256(f'{cfg.data.split_seed}:{group}'.encode()).hexdigest()[:12], 16) / 16 ** 12
    groups = sorted(groups, key=fraction)
    validation = set(groups[:max(1, min(len(groups)-1, round(len(groups)*.1)))])
    for record in records:
        record.split = 'val' if record.group_id in validation else 'train'
    assert_disjoint_records(records)
    output = Path(cfg.pretrain.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    with io.StringIO(newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(VideoRecord.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(asdict(r) for r in records)
        temporary = output / 'ssl_manifest.csv.tmp'
        temporary.write_text(stream.getvalue(), encoding='utf-8')
        temporary.replace(output / 'ssl_manifest.csv')
    return records


def _pretrain_data(cfg):
    data = deepcopy(cfg.data)
    data.data_root = cfg.pretrain.data_root
    data.cache_namespace = 'pretrain-ucf101-v4'
    data.video_meta_cache = str(Path(cfg.pretrain.output_dir) / 'video_metadata.json')
    data.event_cache_path = str(Path(cfg.pretrain.output_dir) / 'weak_events.json')
    data.weak_event_labels = False
    data.clips_per_video_train = data.clips_per_video_eval = cfg.pretrain.clips_per_video
    return data


class UCF101PretrainDataset(FallVideoDataset):
    def __init__(self, cfg, split='train'):
        if split not in {'train', 'val'}:
            raise ValueError('UCF101预训练只使用train/val')
        super().__init__(build_pretrain_records(cfg), _pretrain_data(cfg), split)


def make_pretrain_datasets(cfg):
    records = build_pretrain_records(cfg)
    data = _pretrain_data(cfg)
    return FallVideoDataset(records, data, 'train'), FallVideoDataset(records, data, 'val'), records
