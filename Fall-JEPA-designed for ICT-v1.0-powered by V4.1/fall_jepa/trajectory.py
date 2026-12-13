from __future__ import annotations
import torch
from torch import nn
from torch.nn import functional as F

def probability_logit(probability):
    value = probability.float().clamp(1e-06, 1 - 1e-06)
    return torch.log(value) - torch.log1p(-value)

class TrajectoryDecoder(nn.Module):

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        (h, d) = (cfg.hidden_dim, cfg.motion_dim)
        self.query = nn.Parameter(torch.randn(cfg.num_proposals, h) * 0.02)
        self.initial = nn.Linear(h * 2, h)
        self.latent_proj = nn.Linear(cfg.feature_dim, h)
        self.cell = nn.GRUCell(h + d, h)
        self.delta_head = nn.Sequential(nn.LayerNorm(h), nn.Linear(h, d))
        self.probability_head = nn.Sequential(nn.Linear(h * 2, h // 2), nn.GELU(), nn.Linear(h // 2, 1))

    def forward(self, context, last_state, future_latent):
        (b, steps, _) = future_latent.shape
        (k, h) = (self.cfg.num_proposals, self.cfg.hidden_dim)
        query = self.query.unsqueeze(0).expand(b, -1, -1)
        joined = torch.cat([context[:, None].expand(-1, k, -1), query], -1)
        hidden = torch.tanh(self.initial(joined)).reshape(b * k, h)
        scores = self.probability_head(joined).squeeze(-1)
        state = last_state[:, None].expand(-1, k, -1).reshape(b * k, -1)
        trajectory = []
        for t in range(steps):
            latent = self.latent_proj(future_latent[:, t])[:, None].expand(-1, k, -1).reshape(b * k, h)
            hidden = self.cell(torch.cat([latent, state], -1), hidden)
            state = state + self.cfg.trajectory_step_scale * torch.tanh(self.delta_head(hidden))
            state = torch.cat([state[..., :6].clamp(0, 1),
                               state[..., 6:].clamp(-self.cfg.velocity_clip, self.cfg.velocity_clip)], dim=-1)
            trajectory.append(state.reshape(b, k, -1))
        return (torch.stack(trajectory, dim=2), scores)

class TrajectoryRiskHead(nn.Module):

    def __init__(self, motion_dim, hidden_dim):
        super().__init__()
        width = max(32, hidden_dim // 2)
        self.encoder = nn.GRU(motion_dim * 2, width, batch_first=True)
        self.head = nn.Sequential(nn.LayerNorm(width), nn.Linear(width, 1))

    def forward(self, trajectories, last_state):
        (b, k, t, d) = trajectories.shape
        initial = last_state[:, None, None].expand(-1, k, 1, -1)
        joined = torch.cat([initial, trajectories], dim=2)
        delta = joined[:, :, 1:] - joined[:, :, :-1]
        (sequence, _) = self.encoder(torch.cat([trajectories, delta], -1).reshape(b * k, t, 2 * d))
        logits = self.head(sequence).reshape(b, k, t)
        return torch.stack([logits[..., :i + 1].amax(-1) for i in range(t)], -1)

def aggregate_trajectory_risk(risk_logits, scores, mode='expected', temperature=1.0):
    probabilities = torch.softmax(scores.float() / max(temperature, 0.0001), dim=1)
    risk_curve = (probabilities[..., None] * risk_logits.float().sigmoid()).sum(1)
    return (probability_logit(risk_curve[:, -1]), risk_curve, probabilities)

def trajectory_training_losses(pred, target, scores, validity, sigma=0.1, temperature=0.05):
    validity = validity.float()
    count = validity.sum((1, 2))
    valid = count > 0
    if not valid.any():
        zero = pred.sum() * 0 + scores.sum() * 0
        return (zero, zero)
    squared = ((pred.float() - target.float()[:, None]) ** 2 * validity[:, None]).sum((2, 3))
    error = squared / count[:, None].clamp_min(1)
    log_prob = F.log_softmax(scores.float(), dim=1)
    nll = -torch.logsumexp(log_prob - error / (2 * sigma ** 2), dim=1)
    responsibility = torch.softmax(-error.detach() / max(temperature, 0.0001), dim=1)
    score_loss = -(responsibility * log_prob).sum(1)
    return (nll[valid].mean(), score_loss[valid].mean())
