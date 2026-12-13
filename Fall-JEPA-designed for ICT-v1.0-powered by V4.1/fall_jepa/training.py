from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from pathlib import Path
from statistics import median
import hashlib
import json
import math
import random

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset

from .datasets import make_datasets, make_video_bag_datasets, video_bag_collate
from .pretraining_data import make_pretrain_datasets
from .jepa import ema_update, gather_tokens, masked_feature_loss
from .losses import head_loss, supervised_loss
from .models import FallJEPANet, FallJEPAPretrainModel, load_encoder_from_pretrain, load_model_weights


HEAD_MODULES = (
    "cross_clip_input_proj", "cross_clip_temporal", "cross_clip_attention",
    "temporal_pool_proj", "video_cls_head",
)


def _plain(value):
    if is_dataclass(value):
        return _plain(asdict(value))
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "__dict__"):
        return _plain(vars(value))
    return value


def _seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _rng():
    numpy_state = np.random.get_state()
    return {
        "python": random.getstate(),
        "numpy": (numpy_state[0], numpy_state[1].tolist(), numpy_state[2], numpy_state[3], numpy_state[4]),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else [],
    }


def _restore_rng(state):
    random.setstate(state["python"])
    numpy_state = state["numpy"]
    np.random.set_state((numpy_state[0], np.asarray(numpy_state[1], dtype=np.uint32), *numpy_state[2:]))
    torch.set_rng_state(state["torch"])
    if state["cuda"] and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(state["cuda"])


def _load(path):
    return torch.load(path, map_location="cpu", weights_only=True)


def _save(path, payload):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    torch.save(payload, temporary)
    temporary.replace(path)


def _prepare(cfg, work_dir, stage, resume):
    folder = Path(work_dir).resolve() / stage
    folder.mkdir(parents=True, exist_ok=True)
    last = folder / "last.pt"
    if last.exists() and not resume:
        raise FileExistsError(f"训练状态已存在，请使用 --resume 或另选 --work-dir：{folder}")
    state = _load(last) if last.exists() else None
    if state and (state["config"] != _plain(cfg) or state["stage"] != stage):
        raise ValueError(f"续训参数与已有 {stage} 状态不一致")
    _seed(cfg.data.seed)
    return folder, state


def _move(batch, device):
    return {key: value.to(device, non_blocking=True) if torch.is_tensor(value) else value
            for key, value in batch.items()}


def _loader(dataset, cfg, batch_size, train, bag=False):
    if not len(dataset):
        raise ValueError("训练或验证数据集为空")
    return DataLoader(
        dataset, batch_size=batch_size, shuffle=train, drop_last=False,
        num_workers=int(getattr(cfg.data, "num_workers", 0)),
        pin_memory=torch.cuda.is_available(), collate_fn=video_bag_collate if bag else None,
    )


def _autocast(device, enabled):
    return torch.autocast(device_type=device.type, dtype=torch.bfloat16, enabled=enabled and device.type == "cuda")


def _clip_gradients(model, optimizer, units, limit):
    for parameter in model.parameters():
        if parameter.grad is not None:
            parameter.grad.div_(max(1, units))
    if limit > 0:
        torch.nn.utils.clip_grad_norm_(
            [parameter for parameter in model.parameters() if parameter.requires_grad], limit,
            error_if_nonfinite=True,
        )
    optimizer.step()
    optimizer.zero_grad(set_to_none=True)


def _augment(batch, generator):
    batch = dict(batch)
    flip = bool(torch.rand((), generator=generator) < 0.5)
    brightness = float(torch.empty(1).uniform_(0.85, 1.15, generator=generator))
    contrast = float(torch.empty(1).uniform_(0.85, 1.15, generator=generator))
    for key in ("frames", "future_frames"):
        frames = batch[key].flip(-1) if flip else batch[key]
        if frames.dtype == torch.uint8:
            frames = (((frames.float() - 127.5) * contrast + 127.5) * brightness).clamp(0, 255).to(torch.uint8)
        batch[key] = frames
    if flip:
        for key in ("history_motion", "future_motion"):
            motion = batch[key].clone()
            motion[..., 0] = 1 - motion[..., 0]
            motion[..., 6] = -motion[..., 6]
            mask = batch.get(key.replace("motion", "motion_mask"))
            batch[key] = torch.where(mask.bool(), motion, torch.zeros_like(motion)) if mask is not None else motion
    return batch


def _pretrain_schedule(update, budget, cfg):
    if update < cfg.warmup_updates:
        lr = cfg.lr * (update + 1) / max(1, cfg.warmup_updates)
    else:
        progress = min(1.0, (update - cfg.warmup_updates) / max(1, budget - cfg.warmup_updates))
        lr = cfg.min_lr + (cfg.lr - cfg.min_lr) * 0.5 * (1 + math.cos(math.pi * progress))
    progress = min(1.0, update / max(1, budget - 1))
    momentum = cfg.ema_decay + (cfg.ema_final - cfg.ema_decay) * progress
    decay = cfg.weight_decay + (cfg.weight_decay_final - cfg.weight_decay) * 0.5 * (1 - math.cos(math.pi * progress))
    return lr, momentum, decay


@torch.no_grad()
def _pretrain_validate(model, loader, cfg, device):
    model.eval()
    generator = torch.Generator().manual_seed(cfg.pretrain.validation_seed)
    totals, samples = defaultdict(float), 0
    limit = cfg.pretrain.val_batches
    for index, raw in enumerate(loader):
        if limit > 0 and index >= limit:
            break
        batch = _move(raw, device)
        with _autocast(device, cfg.pretrain.amp):
            values = model(batch, generator=generator)
        n = len(batch["frames"])
        for key in ("loss", "loss_future", "loss_masked"):
            totals[key] += float(values[key]) * n
        samples += n
    if not samples or not math.isfinite(totals["loss"]):
        raise RuntimeError("自监督验证数据为空或损失非有限")
    return {key: total / samples for key, total in totals.items()}


def run_pretraining(cfg, work_dir, device, resume=False):
    cfg = deepcopy(cfg)
    cfg.model.use_cross_clip_temporal = cfg.model.cross_clip_risk_residual = False
    cfg.train.experiment_profile = 'F42_COMBO_SSL'
    device = torch.device(device)
    folder, state = _prepare(cfg, work_dir, "pretrain", resume)
    train_ds, val_ds, _ = make_pretrain_datasets(cfg)
    train = _loader(train_ds, cfg, cfg.pretrain.batch_size, True)
    val = _loader(val_ds, cfg, cfg.pretrain.batch_size, False)
    model = FallJEPAPretrainModel(cfg.model, cfg.data.future_frames, cfg.pretrain.ema_decay, cfg.pretrain).to(device)
    decay, no_decay = [], []
    for name, parameter in model.named_parameters():
        if parameter.requires_grad:
            (decay if parameter.ndim > 1 and "mask_tokens" not in name else no_decay).append(parameter)
    optimizer = torch.optim.AdamW([
        {"params": decay, "decay": True}, {"params": no_decay, "weight_decay": 0.0, "decay": False},
    ], lr=cfg.pretrain.lr)
    accumulation = max(1, cfg.pretrain.gradient_accumulation_steps)
    budget = cfg.pretrain.max_updates
    update, epoch, best, anchor = 0, 0, float("inf"), None
    generator = torch.Generator().manual_seed(cfg.data.seed + 101)
    if state:
        if state["budget"] != budget:
            raise ValueError("续训不能改变自监督更新预算")
        model.load_state_dict(state["model"], strict=True)
        optimizer.load_state_dict(state["optimizer"])
        update, epoch, best = state["updates"], state["epoch"] + 1, state["best"]
        anchor = state["validation_anchor"]
        generator.set_state(state["mask_rng"])
        _restore_rng(state["rng"])
    while update < budget:
        model.train()
        optimizer.zero_grad(set_to_none=True)
        units, total, seen = 0, 0.0, 0
        for step, raw in enumerate(train, 1):
            batch = _move(raw, device)
            if cfg.pretrain.spatial_augmentation:
                batch = _augment(batch, generator)
            lr, momentum, weight_decay = _pretrain_schedule(update, budget, cfg.pretrain)
            for group in optimizer.param_groups:
                group["lr"] = lr
                group["weight_decay"] = weight_decay if group["decay"] else 0.0
            n = len(batch["frames"])
            with _autocast(device, cfg.pretrain.amp):
                loss = model(batch, generator=generator)["loss"]
            if not torch.isfinite(loss):
                raise FloatingPointError("自监督损失非有限")
            (loss * n).backward()
            units += n
            seen += n
            total += float(loss.detach()) * n
            if step % accumulation == 0 or step == len(train):
                _clip_gradients(model, optimizer, units, cfg.train.grad_clip_norm)
                model.update_target(momentum)
                update += 1
                units = 0
            if update >= budget:
                break
        validation = _pretrain_validate(model, val, cfg, device)
        selection = float('inf')
        if update >= cfg.pretrain.anchor_start_updates:
            if anchor is None:
                anchor = {key: value.detach().cpu().clone() for key, value in model.target.state_dict().items()}
                best = float('inf')
            moving_teacher = model.target
            model.target = deepcopy(moving_teacher)
            model.target.load_state_dict(anchor, strict=True)
            anchor_cfg = deepcopy(cfg)
            anchor_cfg.pretrain.val_batches = cfg.pretrain.anchor_validation_batches
            try:
                anchored = _pretrain_validate(model, val, anchor_cfg, device)
            finally:
                model.target = moving_teacher
            selection = anchored['loss_future'] * cfg.pretrain.loss_future + anchored['loss_masked'] * cfg.pretrain.loss_masked
        improved = selection < best
        best = min(best, selection)
        payload = {
            "format_version": 4, "stage": "pretrain", "model": model.state_dict(),
            "optimizer": optimizer.state_dict(), "config": _plain(cfg), "epoch": epoch,
            "updates": update, "budget": budget, "best": best, "rng": _rng(),
            "mask_rng": generator.get_state(), "shared_prefixes": list(model.SHARED_PREFIXES),
            "validation_anchor": anchor, "selection_metric": 'fixed_anchor_loss',
        }
        if improved:
            _save(folder / "best.pt", payload)
        _save(folder / "last.pt", payload)
        print(f"[F42 SSL] epoch={epoch + 1} updates={update}/{budget} loss={total / seen:.5f} val={validation['loss']:.5f} anchor={selection:.5f}", flush=True)
        epoch += 1
    if not (folder / "best.pt").is_file():
        raise RuntimeError("自监督训练未产生有效最佳权重")
    return folder / "last.pt"


def _targets(model, outputs, batch, cfg, teacher):
    risks = model.trajectory_risk(batch["future_motion"][:, None], batch["history_motion"][:, -1]).squeeze(1)
    outputs["ground_truth_risk_logits"] = risks
    with torch.no_grad():
        all_frames = torch.cat([batch["frames"], batch["future_frames"]], dim=1)
        target = teacher.forward_tokens(all_frames)
    spatial = model.spatial_tokens
    ids = torch.arange(
        cfg.data.history_frames * spatial, (cfg.data.history_frames + cfg.data.future_frames) * spatial,
        device=all_frames.device,
    ).expand(len(all_frames), -1)
    outputs["latent_distill_loss"] = masked_feature_loss(
        outputs["future_latent"], gather_tokens(target, ids), ids, batch["frame_valid"], spatial,
    )
    return outputs


def _metrics(scores, labels):
    scores, labels = np.asarray(scores, dtype=np.float64), np.asarray(labels, dtype=int)
    valid = (labels >= 0) & np.isfinite(scores)
    scores, labels = scores[valid], labels[valid]
    if not len(scores):
        raise RuntimeError("验证集没有可用样本")
    if not (labels == 1).any() or not (labels == 0).any():
        raise RuntimeError("验证集必须同时包含跌倒与非跌倒视频")
    order = np.argsort(-scores, kind="mergesort")
    ordered, positives = scores[order], labels[order] == 1
    ends = np.r_[np.where(ordered[:-1] != ordered[1:])[0], len(ordered) - 1]
    tp = positives.cumsum()[ends]
    recall = tp / positives.sum()
    precision = tp / (ends + 1)
    p = [float(precision[recall >= target].max()) if (recall >= target).any() else 0.0
         for target in (0.90, 0.95)]
    predictions = scores >= 0.0
    return {"MAP_90_95": 50 * sum(p), "accuracy": float((predictions == labels).mean()),
            "positive_rate": float(predictions.mean()), "unique_scores": len(np.unique(scores))}


def _video_forward(model, batch, cfg):
    if 'clip_context' in batch:
        return model.aggregate_video_context(
            batch['clip_context'], batch['clip_logits'], batch['clip_mask'], batch['clip_start'], 3,
            batch['clip_time'], batch['video_duration'], batch['temporal_valid'],
            future_logits=batch['clip_future_logits'],
        )
    return model.forward_video(
        batch["frames"], batch["history_motion"], batch["clip_mask"], batch["clip_start"],
        cfg.data.future_frames, mil_topk=3, clip_time=batch["clip_time"],
        video_duration=batch["video_duration"], temporal_valid=batch["temporal_valid"],
    )


def _checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


class _FeatureDataset(Dataset):
    def __init__(self, files):
        self.files = files

    def __len__(self):
        return len(self.files)

    def __getitem__(self, index):
        return _load(self.files[index])['item']


def _feature_collate(items):
    result = {}
    max_clips = max(len(item['clip_start']) for item in items)
    for key in items[0]:
        values = [item[key] for item in items]
        if not torch.is_tensor(values[0]):
            result[key] = values
        elif values[0].ndim == 0:
            result[key] = torch.stack(values)
        else:
            padded = values[0].new_zeros((len(items), max_clips, *values[0].shape[1:]))
            for index, value in enumerate(values):
                padded[index, :len(value)] = value
            result[key] = padded
    return result


@torch.no_grad()
def _cache_features(model, dataset, cfg, device, folder, checkpoint_sha):
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    for record in dataset.clip_dataset.records:
        file = Path(record.path)
        info = file.stat()
        records.append((_plain(record), info.st_size, info.st_mtime_ns))
    signature = hashlib.sha256(json.dumps({
        'version': 'F42-frozen-risk-residual-v1', 'checkpoint': checkpoint_sha,
        'config': _plain(cfg.data), 'records': records, 'samples': _plain(dataset.clip_dataset.samples),
    }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    model.eval()
    files = []
    for index in range(len(dataset)):
        path = folder / f'{index:06d}.pt'
        if path.is_file() and _load(path).get('signature') == signature:
            files.append(path)
            continue
        batch = _move(video_bag_collate([dataset[index]]), device)
        encoded = model._encode_valid_video_clips(
            batch['frames'], batch['history_motion'], batch['clip_mask'], cfg.data.future_frames)
        clips = batch['clip_mask'].shape[1]
        item = {key: batch[key][0].cpu() for key in
                ('clip_mask', 'clip_start', 'clip_time', 'video_duration', 'temporal_valid',
                 'video_label', 'sample_weight')}
        item['clip_context'] = encoded['context'].reshape(clips, model.hidden_dim).float().cpu()
        item['clip_logits'] = encoded['fall_logit'].reshape(clips).float().cpu()
        item['clip_future_logits'] = encoded['future_logit'].reshape(clips).float().cpu()
        _save(path, {'signature': signature, 'item': item})
        files.append(path)
    return _FeatureDataset(files)


@torch.no_grad()
def _validate(model, loader, cfg, device, head):
    model.eval()
    scores, labels, groups = [], [], defaultdict(list)
    for raw in loader:
        batch = _move(raw, device)
        if head:
            outputs = _video_forward(model, batch, cfg)
            valid = outputs["temporal_valid"].bool()
            scores.extend(outputs["temporal_logit"][valid].float().cpu().tolist())
            labels.extend(batch["video_label"][valid].int().cpu().tolist())
        else:
            with _autocast(device, cfg.train.amp):
                outputs = model(batch["frames"], batch["history_motion"], cfg.data.future_frames)
            for path, logit, label in zip(raw["video_path"], outputs["fall_logit"].float().cpu().tolist(), raw["video_label"].tolist()):
                groups[path].append((logit, label))
    if not head:
        for rows in groups.values():
            scores.append(float(np.mean(sorted((row[0] for row in rows), reverse=True)[:3])))
            labels.append(int(any(row[1] == 1 for row in rows)))
    return _metrics(scores, labels)


def _freeze_head(model):
    model.eval()
    for name, parameter in model.named_parameters():
        parameter.requires_grad_(name.split(".")[0] in HEAD_MODULES)
        if not parameter.requires_grad:
            parameter.grad = None
    for name in HEAD_MODULES:
        getattr(model, name).train()


def _frozen_state(model):
    names = {name for name, parameter in model.named_parameters() if not parameter.requires_grad}
    names.update(name for name, _ in model.named_buffers())
    return {name: value.detach().cpu().clone() for name, value in model.state_dict().items() if name in names}


def _assert_frozen(model, reference):
    current = model.state_dict()
    changed = [name for name, value in reference.items() if not torch.equal(current[name].detach().cpu(), value)]
    if changed:
        raise RuntimeError(f"F42 主体冻结失效：{changed[:5]}")


def _supervised(cfg, work_dir, device, initialization, head, resume):
    cfg = deepcopy(cfg)
    cfg.model.use_cross_clip_temporal = cfg.model.cross_clip_risk_residual = head
    cfg.data.dense_train_bags = head
    cfg.train.experiment_profile = 'F42_COMBO_LAST_HEAD_R2' if head else 'F42_COMBO_LAST'
    if head:
        cfg.train.epochs = cfg.train.head_epochs
        cfg.train.gradient_accumulation_steps = max(1, round(16 / cfg.train.video_batch_size))
        cfg.train.amp = False
        cfg.runtime.precision = 'fp32'
        cfg.train.monitor_metric = 'temporal_video_MAP_90_95'
        cfg.train.diagnostic_mode = 'cached_feature'
        cfg.train.use_video_bag = True
        cfg.train.loss_video_temporal = 1.
        cfg.train.base_lr_scale = 0.
        for name in ('cls', 'traj', 'score', 'smooth', 'current', 'future',
                     'future_teacher', 'latent_distill', 'logit_regularization'):
            setattr(cfg.train, 'loss_' + name, 0.)
    device = torch.device(device)
    stage = "head" if head else "backbone"
    folder, state = _prepare(cfg, work_dir, stage, resume)
    source_sha = _checksum(initialization)
    if state and state['initialization_sha256'] != source_sha:
        raise ValueError(f'{stage} 续训初始化权重身份发生变化')
    datasets = make_video_bag_datasets(cfg.data) if head else make_datasets(cfg.data)
    batch_size = cfg.train.video_batch_size if head else cfg.train.batch_size
    val_batch = cfg.train.eval_video_batch_size if head else cfg.train.batch_size
    model_cfg = deepcopy(cfg.model)
    model_cfg.use_cross_clip_temporal = head
    model = FallJEPANet(model_cfg).to(device)
    if head:
        parent = _load(initialization)
        if parent.get('stage') != 'backbone' or parent['config']['train']['experiment_profile'] != 'F42_COMBO_LAST':
            raise ValueError('F42 冻结头必须从本组监督主体 best 初始化')
        del parent
        load_model_weights(model, str(initialization), cfg.data)
        _freeze_head(model)
        frozen = _frozen_state(model)
        feature_train = _cache_features(model, datasets[0], cfg, device, folder / 'features' / 'train', source_sha)
        feature_val = _cache_features(model, datasets[1], cfg, device, folder / 'features' / 'val', source_sha)
        train = DataLoader(feature_train, batch_size=batch_size, shuffle=True, collate_fn=_feature_collate)
        val = DataLoader(feature_val, batch_size=val_batch, shuffle=False, collate_fn=_feature_collate)
        optimizer = torch.optim.AdamW(
            [parameter for parameter in model.parameters() if parameter.requires_grad],
            lr=cfg.train.lr, weight_decay=cfg.train.weight_decay,
        )
        teacher = None
    else:
        load_encoder_from_pretrain(model, str(initialization), data_contract=cfg.data)
        train = _loader(datasets[0], cfg, batch_size, True)
        val = _loader(datasets[1], cfg, val_batch, False)
        teacher = deepcopy(model.backbone).requires_grad_(False).eval()
        encoder_ids = {id(parameter) for parameter in model.backbone.parameters()}
        scale = getattr(cfg.train, "base_lr_scale", 0.1)
        optimizer = torch.optim.AdamW([
            {"params": list(model.backbone.parameters()), "lr_scale": cfg.train.encoder_lr_scale * scale},
            {"params": [parameter for parameter in model.parameters() if id(parameter) not in encoder_ids], "lr_scale": scale},
        ], lr=cfg.train.lr, weight_decay=cfg.train.weight_decay)
    epochs = cfg.train.epochs
    start, best, history = 0, -1.0, []
    if state:
        model.load_state_dict(state["model"], strict=True)
        optimizer.load_state_dict(state["optimizer"])
        start, best, history = state["epoch"] + 1, state["best"], state["history"]
        if teacher is not None:
            teacher.load_state_dict(state["ema_teacher"], strict=True)
        if head:
            _assert_frozen(model, frozen)
        _restore_rng(state["rng"])
    accumulation = max(1, cfg.train.gradient_accumulation_steps)
    for epoch in range(start, epochs):
        if head:
            _freeze_head(model)
        else:
            model.train()
            warmup = cfg.train.warmup_epochs
            if epoch < warmup:
                lr = cfg.train.lr * (epoch + 1) / max(1, warmup)
            else:
                progress = min(max(epoch - warmup, 0), max(1, epochs - warmup)) / max(1, epochs - warmup)
                lr = cfg.train.min_lr + (cfg.train.lr - cfg.train.min_lr) * 0.5 * (1 + math.cos(math.pi * progress))
            for group in optimizer.param_groups:
                group["lr"] = lr * group["lr_scale"]
        optimizer.zero_grad(set_to_none=True)
        limit = len(train)
        units, seen, total, updates, head_gradient = 0, 0, 0.0, 0, 0.0
        head_before = {name: parameter.detach().cpu().clone() for name, parameter in model.named_parameters() if parameter.requires_grad} if head else {}
        for step, raw in enumerate(train, 1):
            batch = _move(raw, device)
            with _autocast(device, cfg.train.amp and not head):
                if head:
                    outputs = _video_forward(model, batch, cfg)
                    n = int(outputs["temporal_valid"].sum())
                    loss = head_loss(outputs, batch)
                else:
                    outputs = model(batch["frames"], batch["history_motion"], cfg.data.future_frames)
                    outputs = _targets(model, outputs, batch, cfg, teacher)
                    loss = supervised_loss(outputs, batch, cfg.train)
                    n = len(batch["frames"])
            if not torch.isfinite(loss):
                raise FloatingPointError(f"{stage} 损失非有限")
            if n and loss.requires_grad:
                (loss * n).backward()
            units += n
            seen += n
            total += float(loss.detach()) * n
            if step % accumulation == 0 or step == limit:
                if units:
                    if head:
                        head_gradient = max(head_gradient, sum(
                            float(parameter.grad.detach().float().square().sum())
                            for parameter in model.parameters() if parameter.grad is not None))
                    _clip_gradients(model, optimizer, units, cfg.train.grad_clip_norm)
                    updates += 1
                    if teacher is not None:
                        ema_update(model.backbone, teacher, 0.996)
                else:
                    optimizer.zero_grad(set_to_none=True)
                units = 0
        if not updates:
            raise RuntimeError(f"{stage} 没有可用训练样本或实际参数更新")
        if head:
            _assert_frozen(model, frozen)
            if head_gradient == 0 or not any(not torch.equal(parameter.detach().cpu(), head_before[name]) for name, parameter in model.named_parameters() if name in head_before):
                raise RuntimeError("F42 残差跨 clip 头未发生参数更新")
        metrics = _validate(model, val, cfg, device, head)
        current = metrics["MAP_90_95"]
        history.append(current)
        window = cfg.train.checkpoint_stability_window
        stable = float(median(history[-window:]))
        ready = epoch + 1 >= max(window, cfg.train.checkpoint_min_epoch)
        guard = (
            metrics["accuracy"] >= cfg.train.checkpoint_min_accuracy
            and metrics["positive_rate"] <= cfg.train.checkpoint_max_positive_rate
            and metrics["unique_scores"] >= cfg.train.checkpoint_min_unique_scores
        )
        improved = ready and guard and stable > best and current >= stable
        best = stable if improved else best
        payload = {
            "format_version": 4, "stage": stage, "model": model.state_dict(),
            "config": _plain(cfg), "optimizer": optimizer.state_dict(), "epoch": epoch,
            "best": best, "history": history, "metrics": metrics, "rng": _rng(),
            "strategy": 'F42_COMBO_LAST_HEAD_R2' if head else 'F42_COMBO_LAST',
            "initialization_sha256": source_sha,
            "ema_teacher": teacher.state_dict() if teacher is not None else {},
        }
        if improved:
            _save(folder / "best.pt", payload)
        _save(folder / "last.pt", payload)
        print(f"[F42 {stage}] epoch={epoch + 1}/{epochs} loss={total / max(1, seen):.5f} MAP90/95={current:.3f} best={best:.3f}", flush=True)
    if not (folder / "best.pt").is_file():
        raise RuntimeError(f"{stage} 未产生满足 F42 验证门槛的最佳权重；检查 {folder / 'last.pt'} 后继续训练")
    return folder / "best.pt"


def run_backbone_training(cfg, work_dir, device, pretrain_checkpoint, resume=False):
    return _supervised(cfg, work_dir, device, pretrain_checkpoint, False, resume)


def run_head_training(cfg, work_dir, device, backbone_checkpoint, resume=False):
    return _supervised(cfg, work_dir, device, backbone_checkpoint, True, resume)
