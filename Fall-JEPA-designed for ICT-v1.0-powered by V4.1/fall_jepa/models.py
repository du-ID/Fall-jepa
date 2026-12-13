from __future__ import annotations
from typing import Dict
import copy
import torch
import torch.nn as nn
from .jepa import VideoTokenEncoder, LatentPredictor, ema_update
from .temporal import build_temporal
from .trajectory import TrajectoryDecoder, TrajectoryRiskHead, aggregate_trajectory_risk, probability_logit
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence

class FallJEPANet(nn.Module):

    def __init__(self, cfg_model):
        super().__init__()
        self.cfg_model = cfg_model
        self.motion_dim = int(cfg_model.motion_dim)
        self.num_proposals = int(cfg_model.num_proposals)
        self.hidden_dim = int(cfg_model.hidden_dim)
        self.use_cross_clip_temporal = bool(getattr(cfg_model, 'use_cross_clip_temporal', False))
        self.use_risk_residual = self.use_cross_clip_temporal
        self.use_transition_features = bool(getattr(cfg_model, 'cross_clip_use_transition_features', True))
        self.use_real_time = bool(getattr(cfg_model, 'cross_clip_use_real_time', True))
        self.backbone = VideoTokenEncoder(cfg_model)
        self.motion_mlp = nn.Sequential(nn.Linear(cfg_model.motion_dim, cfg_model.hidden_dim // 2), nn.ReLU(inplace=True), nn.Linear(cfg_model.hidden_dim // 2, cfg_model.hidden_dim // 2))
        self.fusion = nn.Sequential(nn.Linear(cfg_model.feature_dim + cfg_model.hidden_dim // 2, cfg_model.hidden_dim), nn.LayerNorm(cfg_model.hidden_dim), nn.ReLU(inplace=True), nn.Dropout(cfg_model.dropout))
        self.temporal = build_temporal(cfg_model)
        self.context_norm = nn.LayerNorm(cfg_model.hidden_dim)
        self.cls_head = nn.Sequential(nn.Linear(cfg_model.hidden_dim, cfg_model.hidden_dim // 2), nn.ReLU(inplace=True), nn.Dropout(cfg_model.dropout), nn.Linear(cfg_model.hidden_dim // 2, 1))
        self.spatial_tokens = getattr(self.backbone, 'spatial_tokens', 1)
        grid = getattr(self.backbone, 'grid', 1)
        self.latent_predictor = LatentPredictor(cfg_model, grid)
        self.trajectory_decoder = TrajectoryDecoder(cfg_model)
        self.trajectory_risk = TrajectoryRiskHead(cfg_model.motion_dim, cfg_model.hidden_dim)
        self.cross_clip_input_proj = None
        self.cross_clip_temporal = None
        self.cross_clip_attention = None
        self.temporal_pool_proj = None
        self.video_cls_head = None
        if self.use_cross_clip_temporal:
            cross_layers = int(getattr(cfg_model, 'cross_clip_layers', 1))
            cross_dropout = float(getattr(cfg_model, 'cross_clip_dropout', 0.1))
            input_dim = self.hidden_dim * (2 if self.use_transition_features else 1)
            if self.use_real_time:
                input_dim += 3
            input_dim += 2
            self.cross_clip_input_proj = nn.Sequential(nn.Linear(input_dim, self.hidden_dim), nn.LayerNorm(self.hidden_dim), nn.GELU(), nn.Dropout(cross_dropout))
            self.cross_clip_temporal = nn.GRU(input_size=self.hidden_dim, hidden_size=self.hidden_dim, num_layers=cross_layers, batch_first=True, dropout=cross_dropout if cross_layers > 1 else 0.0)
            self.cross_clip_attention = nn.Linear(self.hidden_dim, 1)
            self.temporal_pool_proj = nn.Sequential(nn.Linear(self.hidden_dim * 3, self.hidden_dim), nn.LayerNorm(self.hidden_dim), nn.GELU(), nn.Dropout(cross_dropout))
            self.video_cls_head = nn.Sequential(nn.LayerNorm(self.hidden_dim), nn.Linear(self.hidden_dim, self.hidden_dim // 2), nn.ReLU(inplace=True), nn.Dropout(cross_dropout), nn.Linear(self.hidden_dim // 2, 1))
            nn.init.zeros_(self.video_cls_head[-1].weight)
            nn.init.zeros_(self.video_cls_head[-1].bias)

    def encode_clip(self, frames: torch.Tensor, history_motion: torch.Tensor) -> torch.Tensor:
        (context, _) = self.encode_inputs(frames, history_motion)
        return context

    def encode_inputs(self, frames, history_motion, projected=None):
        tokens = self.backbone.forward_tokens(frames) if projected is None else self.backbone.encode_projected(projected)
        visual = tokens.reshape(frames.shape[0], frames.shape[1], self.spatial_tokens, -1).mean(2)
        motion = self.motion_mlp(history_motion)
        fused = self.fusion(torch.cat([visual, motion], dim=-1))
        (sequence, _) = self.temporal(fused)
        return (self.context_norm(sequence[:, -1]), tokens)

    def _predict_from_context(self, context: torch.Tensor, history_motion: torch.Tensor, future_frames: int, memory: torch.Tensor | None=None) -> Dict[str, torch.Tensor]:
        b = context.size(0)
        if memory is None:
            raise ValueError('未来预测需要真实历史编码token，禁止用任意占位上下文代替')
        current_logit = self.cls_head(context).squeeze(-1)
        n = memory.shape[1]
        visible_ids = torch.arange(n, device=context.device).expand(b, -1)
        target_ids = torch.arange(n, n + future_frames * self.spatial_tokens, device=context.device).expand(b, -1)
        future_tokens = self.latent_predictor(memory, visible_ids, target_ids, context, mask_index=2)
        latent = future_tokens.reshape(b, future_frames, self.spatial_tokens, -1).mean(2)
        (proposal_traj, proposal_scores) = self.trajectory_decoder(context, history_motion[:, -1], latent)
        risk_logits = self.trajectory_risk(proposal_traj, history_motion[:, -1])
        cfg = self.cfg_model
        (future_logit, risk_curve, probabilities) = aggregate_trajectory_risk(risk_logits, proposal_scores, cfg.trajectory_aggregation, cfg.trajectory_temperature)
        alpha = float(cfg.future_risk_weight)
        fall_logit = probability_logit(alpha * future_logit.sigmoid() + (1 - alpha) * current_logit.float().sigmoid())
        raw_fall_logit = fall_logit
        person_present = (history_motion[:, -1, 2:4] > 0).all(-1)
        return {'fall_logit': fall_logit, 'raw_fall_logit': raw_fall_logit, 'person_present': person_present, 'proposal_traj': proposal_traj, 'proposal_scores': proposal_scores, 'proposal_probabilities': probabilities, 'proposal_risk_logits': risk_logits, 'future_risk_curve': risk_curve, 'future_logit': future_logit, 'current_logit': current_logit, 'future_latent': future_tokens, 'context': context}

    def forward(self, frames: torch.Tensor, history_motion: torch.Tensor, future_frames: int | None=None) -> Dict[str, torch.Tensor]:
        future = int(future_frames or frames.shape[1])
        (context, memory) = self.encode_inputs(frames, history_motion)
        return self._predict_from_context(context, history_motion, future, memory)

    @staticmethod
    def _topk_mil_logits(clip_logits: torch.Tensor, clip_mask: torch.Tensor, topk: int) -> torch.Tensor:
        outputs = []
        for (row_logits, row_mask) in zip(clip_logits, clip_mask):
            valid = row_logits[row_mask]
            if valid.numel() == 0:
                outputs.append(row_logits.sum() * 0.0)
                continue
            k = max(1, min(int(topk), int(valid.numel())))
            outputs.append(torch.topk(valid, k=k, dim=0).values.mean())
        return torch.stack(outputs, dim=0)

    def _encode_valid_video_clips(self, frames: torch.Tensor, history_motion: torch.Tensor, clip_mask: torch.Tensor, future_frames: int) -> Dict[str, torch.Tensor]:
        (b, k, t, c, h, w) = frames.shape
        flat_mask = clip_mask.reshape(-1).bool()
        valid_indices = flat_mask.nonzero(as_tuple=True)[0]
        valid_frames = frames.reshape(b * k, t, c, h, w).index_select(0, valid_indices)
        valid_motion = history_motion.reshape(b * k, t, -1).index_select(0, valid_indices)
        if valid_frames.shape[0] == 0:
            raise ValueError('视频 bag 中没有有效 clip')
        chunks = [self.forward(valid_frames[start:start + 16], valid_motion[start:start + 16], future_frames)
                  for start in range(0, len(valid_frames), 16)]
        valid_outputs = {key: torch.cat([chunk[key] for chunk in chunks], dim=0) for key in chunks[0]}
        valid_context = valid_outputs['context']
        dtype = valid_context.dtype
        device = valid_context.device
        flat_context = torch.zeros(b * k, self.hidden_dim, device=device, dtype=dtype)
        flat_logits = torch.zeros(b * k, device=device, dtype=dtype)
        flat_traj = torch.zeros(b * k, self.num_proposals, int(future_frames), self.motion_dim, device=device, dtype=dtype)
        flat_scores = torch.zeros(b * k, self.num_proposals, device=device, dtype=dtype)
        flat_context.index_copy_(0, valid_indices, valid_context)
        flat_logits.index_copy_(0, valid_indices, valid_outputs['fall_logit'])
        flat_traj.index_copy_(0, valid_indices, valid_outputs['proposal_traj'])
        flat_scores.index_copy_(0, valid_indices, valid_outputs['proposal_scores'].to(flat_scores.dtype))
        result = {'flat_mask': flat_mask, 'valid_clip_indices': valid_indices, 'context': flat_context, 'fall_logit': flat_logits, 'proposal_traj': flat_traj, 'proposal_scores': flat_scores, 'future_latent': valid_outputs['future_latent']}
        for (key, value) in valid_outputs.items():
            if key in result:
                continue
            padded = value.new_zeros((b * k, *value.shape[1:]))
            padded.index_copy_(0, valid_indices, value)
            result[key] = padded
        return result

    def _time_features(self, clip_start: torch.Tensor, clip_mask: torch.Tensor, clip_time: torch.Tensor | None, video_duration: torch.Tensor | None) -> torch.Tensor:
        (b, _) = clip_start.shape
        if clip_time is None:
            clip_time = clip_start.float().clamp_min(0.0)
        else:
            clip_time = clip_time.float().clamp_min(0.0)
        if video_duration is None:
            duration = torch.where(clip_mask, clip_time, torch.zeros_like(clip_time)).amax(dim=1).clamp_min(1.0)
        else:
            duration = video_duration.float().reshape(b).clamp_min(0.001)
        progress = (clip_time / duration.unsqueeze(1)).clamp(0.0, 1.0)
        delta = torch.zeros_like(clip_time)
        if clip_time.shape[1] > 1:
            delta[:, 1:] = (clip_time[:, 1:] - clip_time[:, :-1]).clamp_min(0.0)
        delta = (delta / duration.unsqueeze(1)).clamp(0.0, 1.0)
        duration_feature = (torch.log1p(duration).clamp(max=torch.log1p(torch.tensor(60.0, device=duration.device))) / torch.log1p(torch.tensor(60.0, device=duration.device))).unsqueeze(1).expand_as(progress)
        return torch.stack([progress, delta, duration_feature], dim=-1)

    def forward_video(self, frames: torch.Tensor, history_motion: torch.Tensor, clip_mask: torch.Tensor, clip_start: torch.Tensor, future_frames: int, mil_topk: int=3, clip_time: torch.Tensor | None=None, video_duration: torch.Tensor | None=None, temporal_valid: torch.Tensor | None=None) -> Dict[str, torch.Tensor]:
        (b, k, _, _, _, _) = frames.shape
        mask = clip_mask.bool()
        encoded = self._encode_valid_video_clips(frames, history_motion, mask, int(future_frames))
        clip_context = encoded['context'].reshape(b, k, self.hidden_dim)
        clip_logits = encoded['fall_logit'].reshape(b, k)
        future_logits = encoded['future_logit'].reshape(b, k)
        return self.aggregate_video_context(clip_context, clip_logits, mask, clip_start, mil_topk, clip_time, video_duration, temporal_valid, encoded, future_logits=future_logits)

    def aggregate_video_context(self, clip_context, clip_logits, mask, clip_start, mil_topk=3, clip_time=None, video_duration=None, temporal_valid=None, encoded=None, *, future_logits=None):
        (b, k) = clip_logits.shape
        mask = mask.bool()
        if (mask.sum(1) == 0).any():
            raise ValueError('视频表征聚合不能包含全空bag')
        mil_logit = self.aggregate_mil(clip_logits, clip_context, mask, mil_topk)
        lengths = mask.long().sum(dim=1).clamp_min(1)
        if temporal_valid is None:
            temporal_valid = lengths >= 3
        else:
            temporal_valid = temporal_valid.bool() & (lengths >= 2)
        temporal_logit = mil_logit.clone()
        temporal_context = torch.zeros_like(clip_context[:, 0])
        attention = torch.zeros(b, k, device=clip_context.device, dtype=clip_context.dtype)
        if self.use_cross_clip_temporal:
            features = [clip_context]
            if future_logits is None or future_logits.shape != clip_logits.shape:
                raise ValueError('F42 残差头需要逐 clip 对齐的 future_logits')
            features.append(torch.stack((clip_logits, future_logits), dim=-1).to(clip_context.dtype))
            if self.use_transition_features:
                delta_context = torch.zeros_like(clip_context)
                if k > 1:
                    delta_context[:, 1:] = clip_context[:, 1:] - clip_context[:, :-1]
                features.append(delta_context)
            if self.use_real_time:
                features.append(self._time_features(clip_start, mask, clip_time=clip_time, video_duration=video_duration))
            cross_input = self.cross_clip_input_proj(torch.cat(features, dim=-1))
            cross_input = cross_input * mask.unsqueeze(-1)
            packed = pack_padded_sequence(cross_input, lengths.cpu(), batch_first=True, enforce_sorted=False)
            (packed_out, _) = self.cross_clip_temporal(packed)
            (sequence, _) = pad_packed_sequence(packed_out, batch_first=True, total_length=k)
            attn_logits = self.cross_clip_attention(sequence).squeeze(-1)
            attn_logits = attn_logits.masked_fill(~mask, torch.finfo(attn_logits.dtype).min)
            attention = torch.softmax(attn_logits, dim=1)
            attn_pool = torch.sum(sequence * attention.unsqueeze(-1), dim=1)
            last_indices = (lengths - 1).to(sequence.device)
            last_pool = sequence[torch.arange(b, device=sequence.device), last_indices]
            masked_sequence = sequence.masked_fill(~mask.unsqueeze(-1), -10000.0)
            max_pool = masked_sequence.amax(dim=1)
            temporal_context = self.temporal_pool_proj(torch.cat([attn_pool, last_pool, max_pool], dim=-1))
            temporal_raw = mil_logit + self.video_cls_head(temporal_context).squeeze(-1)
            temporal_logit = torch.where(temporal_valid, temporal_raw, mil_logit)
        video_logit = temporal_logit
        return {**{key: value for (key, value) in (encoded or {}).items() if key != 'flat_mask'}, 'clip_logits': clip_logits, 'clip_context': clip_context, 'video_logit': video_logit, 'mil_logit': mil_logit, 'temporal_logit': temporal_logit, 'temporal_context': temporal_context, 'clip_attention': attention, 'temporal_valid': temporal_valid, 'clip_mask': mask, 'temporal_enabled': bool(self.use_cross_clip_temporal)}

    def aggregate_mil(self, logits, context, mask, topk=3):
        return self._topk_mil_logits(logits, mask, topk)

    def temporal_parameters(self):
        for module in [self.cross_clip_input_proj, self.cross_clip_temporal, self.cross_clip_attention, self.temporal_pool_proj, self.video_cls_head]:
            yield from module.parameters()

    @torch.no_grad()
    def selected_trajectory(self, outputs: Dict[str, torch.Tensor]) -> torch.Tensor:
        index = outputs['proposal_scores'].argmax(dim=1)
        batch = index.numel()
        return outputs['proposal_traj'][torch.arange(batch, device=index.device), index]

class FallJEPAPretrainModel(nn.Module):
    SHARED_PREFIXES = ('backbone.', 'motion_mlp.', 'fusion.', 'temporal.', 'context_norm.', 'latent_predictor.', 'trajectory_decoder.')

    def __init__(self, cfg_model, pred_steps: int=8, ema_decay: float=0.996, cfg_pretrain=None):
        super().__init__()
        from .config import default_config
        self.cfg = cfg_pretrain or default_config().pretrain
        self.student = FallJEPANet(cfg_model)
        for (name, parameter) in self.student.named_parameters():
            parameter.requires_grad_(name.startswith(self.SHARED_PREFIXES))
        self.target = copy.deepcopy(self.student.backbone).requires_grad_(False).eval()
        (self.pred_steps, self.ema_decay) = (int(pred_steps), float(ema_decay))

    def train(self, mode=True):
        super().train(mode)
        self.target.eval()
        return self

    def forward(self, batch, generator=None):
        from .jepa import fixed_tube_masks, gather_tokens, masked_feature_loss
        history, future = batch['frames'], batch['future_frames']
        all_frames = torch.cat([history, future], dim=1)
        b, total = all_frames.shape[:2]
        n_history = history.shape[1]
        valid = batch.get('frame_valid', torch.ones(b, total, device=history.device, dtype=torch.bool))
        generator = generator or torch.Generator().manual_seed(0)
        outputs = self.student(history, batch['history_motion'], future_frames=future.shape[1])
        spatial = self.student.spatial_tokens
        with torch.no_grad():
            targets = self.target.forward_tokens(all_frames)
        target_ids = torch.arange(n_history * spatial, total * spatial, device=history.device).expand(b, -1)
        future_loss = masked_feature_loss(outputs['future_latent'], gather_tokens(targets, target_ids), target_ids, valid, spatial)
        masked_losses = []
        for index in range(2):
            visible_ids, masked_ids = fixed_tube_masks(
                b, total, self.student.backbone.grid, self.cfg.mask_visible_fraction, generator, history.device)
            memory = self.student.backbone.forward_tokens(all_frames, visible_ids)
            predicted = self.student.latent_predictor(memory, visible_ids, masked_ids, mask_index=index)
            masked_losses.append(masked_feature_loss(predicted, gather_tokens(targets, masked_ids), masked_ids, valid, spatial))
        masked = torch.stack(masked_losses).mean()
        loss = self.cfg.loss_future * future_loss + self.cfg.loss_masked * masked
        return {'loss': loss, 'loss_future': future_loss, 'loss_masked': masked}

    @torch.no_grad()
    def update_target(self, momentum=None):
        ema_update(self.student.backbone, self.target, self.ema_decay if momentum is None else momentum)


def _verify_config(model, checkpoint, data_contract=None):
    source = checkpoint.get('config', {})
    keys = ('feature_dim', 'hidden_dim', 'encoder_depth', 'encoder_heads', 'patch_size',
            'predictor_dim', 'predictor_depth', 'predictor_heads', 'tcn_channels', 'tcn_dilations',
            'tcn_kernel_size', 'num_proposals', 'state_source', 'motion_dim', 'input_size',
            'history_frames', 'future_frames')
    differences = [f'model.{key}' for key in keys
                   if source.get('model', {}).get(key) != getattr(model.cfg_model, key)]
    if data_contract is not None:
        keys = ('sampling_mode', 'sample_fps', 'sample_stride', 'state_source', 'velocity_clip',
                'human_enabled', 'human_backend', 'human_weights_sha256', 'human_detect_seconds',
                'human_hold_seconds', 'human_score', 'human_low_score', 'human_match_iou', 'human_min_hits')
        differences += [f'data.{key}' for key in keys
                        if source.get('data', {}).get(key) != getattr(data_contract, key)]
    if differences:
        raise ValueError(f'F42 初始化协议不一致：{differences}')


def load_encoder_from_pretrain(model, checkpoint_path, strict=True, data_contract=None, **kwargs):
    checkpoint = torch.load(checkpoint_path, map_location='cpu', weights_only=True)
    _verify_config(model, checkpoint, data_contract)
    pretrain = checkpoint['config']['pretrain']
    if (checkpoint.get('updates') != 6000 or checkpoint.get('stage') != 'pretrain'
            or pretrain.get('mask_sampling') != 'fixed_tube' or pretrain.get('loss_dynamics') != 0
            or pretrain.get('mask_visible_fraction') != .15):
        raise ValueError('F42 监督初始化必须使用本组完成 6000 次更新的 tube SSL Last')
    source = checkpoint['model']
    shared = {key: value for key, value in model.state_dict().items()
              if key.startswith(FallJEPAPretrainModel.SHARED_PREFIXES) and not key.startswith('trajectory_decoder.')}
    mapped = {key: source['student.' + key] for key in shared}
    for key, value in mapped.items():
        if value.shape != shared[key].shape:
            raise ValueError('预训练权重形状不一致: ' + key)
    model.load_state_dict(mapped, strict=False)
    return {'loaded_keys': list(mapped)}


def load_model_weights(model, checkpoint_path, data_contract=None):
    checkpoint = torch.load(checkpoint_path, map_location='cpu', weights_only=True)
    _verify_config(model, checkpoint, data_contract)
    source = checkpoint['model']
    expected = model.state_dict()
    temporal = ('cross_clip_', 'temporal_pool_proj.', 'video_cls_head.')
    obsolete = ('mil_attention_', 'temporal_next_predictor.', 'fusion_gate_head.')
    missing = [key for key in expected if key not in source and not key.startswith(temporal)]
    extra = [key for key in source if key not in expected and not key.startswith(obsolete)]
    if missing or extra:
        raise ValueError(f'主体权重结构不兼容：missing={missing[:5]}, extra={extra[:5]}')
    source = {key: value for key, value in source.items() if key in expected}
    missing, unexpected = model.load_state_dict(source, strict=False)
    return {'checkpoint': checkpoint, 'missing': list(missing), 'unexpected': list(unexpected)}
