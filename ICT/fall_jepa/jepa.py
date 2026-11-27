from __future__ import annotations
import math
import torch
from torch import nn
from torch.nn import functional as F

def normalize_images(frames: torch.Tensor) -> torch.Tensor:
    if frames.dtype != torch.uint8:
        return frames
    x = frames.float().div(255.0)
    shape = [1] * x.ndim
    shape[-3] = 3
    mean = x.new_tensor([0.485, 0.456, 0.406]).reshape(shape)
    std = x.new_tensor([0.229, 0.224, 0.225]).reshape(shape)
    return (x - mean) / std

def positions_3d(frames: int, grid: int, dim: int) -> torch.Tensor:
    axis_dim = 2 * (dim // 6)
    if axis_dim < 2:
        raise ValueError('位置编码维度至少为6')
    axes = torch.meshgrid(torch.arange(frames), torch.arange(grid), torch.arange(grid), indexing='ij')
    frequency = torch.exp(-math.log(10000.0) * torch.arange(axis_dim // 2) / (axis_dim // 2))
    chunks = []
    for axis in axes:
        phase = axis.flatten().float()[:, None] * frequency[None, :]
        chunks.append(torch.cat([phase.sin(), phase.cos()], dim=-1))
    result = torch.cat(chunks, dim=-1)
    return F.pad(result, (0, dim - result.shape[-1])).unsqueeze(0)

def gather_tokens(tokens: torch.Tensor, ids: torch.Tensor) -> torch.Tensor:
    if ids.ndim == 1:
        ids = ids.unsqueeze(0).expand(tokens.shape[0], -1)
    return tokens.gather(1, ids.unsqueeze(-1).expand(-1, -1, tokens.shape[-1]))

class AttentionBlock(nn.Module):

    def __init__(self, dim: int, heads: int, dropout: float=0.0):
        super().__init__()
        (self.heads, self.head_dim, self.dropout) = (heads, dim // heads, dropout)
        (self.norm1, self.norm2) = (nn.LayerNorm(dim), nn.LayerNorm(dim))
        self.qkv = nn.Linear(dim, 3 * dim)
        self.projection = nn.Linear(dim, dim)
        self.mlp = nn.Sequential(nn.Linear(dim, 4 * dim), nn.GELU(), nn.Dropout(dropout), nn.Linear(4 * dim, dim))

    def forward(self, x: torch.Tensor, allowed: torch.Tensor | None=None):
        (b, n, d) = x.shape
        qkv = self.qkv(self.norm1(x)).reshape(b, n, 3, self.heads, self.head_dim).permute(2, 0, 3, 1, 4)
        mask = allowed[:, None] if allowed is not None else None
        attended = F.scaled_dot_product_attention(qkv[0], qkv[1], qkv[2], attn_mask=mask, dropout_p=self.dropout if self.training else 0.0)
        x = x + self.projection(attended.transpose(1, 2).reshape(b, n, d))
        return x + self.mlp(self.norm2(x))

class VideoTokenEncoder(nn.Module):

    def __init__(self, cfg):
        super().__init__()
        self.grid = int(cfg.input_size) // int(cfg.patch_size)
        self.spatial_tokens = self.grid ** 2
        self.max_frames = int(cfg.history_frames + cfg.future_frames)
        self.out_dim = int(cfg.feature_dim)
        self.causal = bool(cfg.encoder_causal)
        self.patch_embed = nn.Conv2d(3, self.out_dim, kernel_size=cfg.patch_size, stride=cfg.patch_size)
        self.register_buffer('position', positions_3d(self.max_frames, self.grid, self.out_dim))
        self.blocks = nn.ModuleList([AttentionBlock(self.out_dim, cfg.encoder_heads, cfg.dropout) for _ in range(cfg.encoder_depth)])
        self.norm = nn.LayerNorm(self.out_dim)

    def tokenize(self, frames: torch.Tensor):
        frames = normalize_images(frames)
        (b, t, c, h, w) = frames.shape
        x = self.patch_embed(frames.reshape(b * t, c, h, w)).flatten(2).transpose(1, 2)
        return x.reshape(b, t * self.spatial_tokens, self.out_dim)

    def encode_projected(self, projected: torch.Tensor, visible_ids: torch.Tensor | None=None):
        (b, n, _) = projected.shape
        x = projected + self.position[:, :n].to(projected.dtype)
        ids = torch.arange(n, device=x.device).expand(b, -1)
        if visible_ids is not None:
            ids = visible_ids.expand(b, -1) if visible_ids.ndim == 1 else visible_ids
            x = gather_tokens(x, ids)
        allowed = None
        if self.causal:
            times = ids // self.spatial_tokens
            allowed = times[:, :, None] >= times[:, None, :]
        for block in self.blocks:
            x = block(x, allowed)
        return self.norm(x)

    def forward_tokens(self, frames: torch.Tensor, visible_ids: torch.Tensor | None=None):
        return self.encode_projected(self.tokenize(frames), visible_ids)

    def forward(self, frames: torch.Tensor):
        tokens = self.forward_tokens(frames)
        return tokens.reshape(frames.shape[0], frames.shape[1], self.spatial_tokens, self.out_dim).mean(2)

class LatentPredictor(nn.Module):

    def __init__(self, cfg, spatial_grid: int):
        super().__init__()
        d = int(cfg.predictor_dim)
        self.input_proj = nn.Linear(cfg.feature_dim, d)
        self.context_proj = nn.Linear(cfg.hidden_dim, d)
        self.mask_tokens = nn.Parameter(torch.zeros(3, 1, d))
        self.register_buffer('position', positions_3d(cfg.history_frames + cfg.future_frames, spatial_grid, d))
        self.blocks = nn.ModuleList([AttentionBlock(d, cfg.predictor_heads, cfg.dropout) for _ in range(cfg.predictor_depth)])
        self.norm = nn.LayerNorm(d)
        self.output_proj = nn.Linear(d, cfg.feature_dim)

    def forward(self, memory, visible_ids, target_ids, context=None, mask_index=2):
        b = memory.shape[0]
        position = self.position.expand(b, -1, -1).to(memory.dtype)
        visible = self.input_proj(memory) + gather_tokens(position, visible_ids)
        if context is not None:
            visible = torch.cat([visible, self.context_proj(context).unsqueeze(1)], dim=1)
        query = gather_tokens(position, target_ids) + self.mask_tokens[mask_index].unsqueeze(0)
        n = visible.shape[1]
        sequence = torch.cat([visible, query], dim=1)
        for block in self.blocks:
            sequence = block(sequence)
        return self.output_proj(self.norm(sequence[:, n:]))

def multiblock_masks(batch: int, frames: int, grid: int, spatial_scale: float, temporal_scale: float, blocks: int, min_visible: int, generator: torch.Generator, device, sampling='legacy_prefix'):
    total = frames * grid * grid
    if total <= min_visible:
        raise ValueError('token总数不足以生成有效掩码')
    temporal = min(frames, max(1, round(frames * temporal_scale)))
    (visible_rows, target_rows) = ([], [])
    for _ in range(batch):
        mask = torch.zeros((frames, grid, grid), dtype=torch.bool)
        for _ in range(max(1, blocks)):
            aspect = float(torch.empty(1).uniform_(0.75, 1.5, generator=generator))
            area = grid * grid * spatial_scale
            height = min(grid, max(1, round(math.sqrt(area * aspect))))
            width = min(grid, max(1, round(math.sqrt(area / aspect))))
            t0 = int(torch.randint(frames - temporal + 1, (1,), generator=generator))
            y0 = int(torch.randint(grid - height + 1, (1,), generator=generator))
            x0 = int(torch.randint(grid - width + 1, (1,), generator=generator))
            mask[t0:t0 + temporal, y0:y0 + height, x0:x0 + width] = True
        flat = mask.flatten()
        if int((~flat).sum()) < min_visible:
            restore = torch.randperm(total, generator=generator)[:min_visible]
            flat[restore] = False
        if not flat.any():
            flat[-1] = True
        visible_rows.append(torch.where(~flat)[0])
        target_rows.append(torch.where(flat)[0])
    nv = min((len(x) for x in visible_rows))
    nt = min((len(x) for x in target_rows))

    def select(ids, count):
        return ids[:count]
    return (torch.stack([select(x, nv) for x in visible_rows]).to(device), torch.stack([select(x, nt) for x in target_rows]).to(device))

def masked_feature_loss(prediction, target, target_ids, frame_valid, spatial_tokens):
    valid = frame_valid.gather(1, target_ids // spatial_tokens).float()
    error = (prediction.float() - F.layer_norm(target.float().detach(), (target.shape[-1],))).abs().mean(-1)
    return (error * valid).sum() / valid.sum().clamp_min(1.0)

def ema_update(student: nn.Module, teacher: nn.Module, momentum: float):
    with torch.no_grad():
        source = student.state_dict()
        for (key, value) in teacher.state_dict().items():
            if value.is_floating_point():
                value.mul_(momentum).add_(source[key].detach(), alpha=1 - momentum)
            else:
                value.copy_(source[key])
    teacher.eval()
