from __future__ import annotations

import torch
import torch.nn.functional as F

from .trajectory import trajectory_training_losses


def weighted_bce(logits, labels, weights, pos_weight=1.0, valid_mask=None):
    valid = labels >= 0
    if valid_mask is not None:
        valid &= valid_mask.bool()
    if not valid.any():
        return logits.sum() * 0.0
    logits, labels, weights = logits[valid].float(), labels[valid].float(), weights[valid].float()
    loss = F.binary_cross_entropy_with_logits(
        logits, labels, pos_weight=logits.new_tensor([pos_weight]), reduction="none"
    )
    return (loss * weights).sum() / weights.sum().clamp_min(1e-6)


def smoothness_loss(pred, coordinate_mask):
    if pred.size(2) < 2:
        return pred.sum() * 0.0
    velocity = pred[:, :, 1:] - pred[:, :, :-1]
    valid = coordinate_mask[:, 1:] & coordinate_mask[:, :-1]
    if velocity.size(2) < 2:
        values = velocity.abs()
    else:
        values = (velocity[:, :, 1:] - velocity[:, :, :-1]).abs()
        valid = valid[:, 1:] & valid[:, :-1]
    weights = valid[:, None].expand_as(values).to(values.dtype)
    return (values * weights).sum() / weights.sum().clamp_min(1)


def supervised_loss(outputs, batch, cfg):
    current = batch["current_label"].float().reshape(-1)
    future_label = batch["future_label"].float().reshape(-1)
    weights = batch["sample_weight"].float().reshape(-1)
    both_known = (current >= 0) & (future_label >= 0)
    any_positive = (current > 0.5) | (future_label > 0.5)
    decision = torch.where(
        both_known, torch.maximum(current, future_label),
        torch.where(any_positive, torch.ones_like(current), -torch.ones_like(current)),
    )
    cls = weighted_bce(outputs["fall_logit"].reshape(-1), decision, weights, cfg.pos_weight)
    current_loss = weighted_bce(outputs["current_logit"].reshape(-1), current, weights, cfg.pos_weight)
    future_motion = batch["future_motion"].float()
    validity = batch["future_motion_mask"].bool()
    traj, score = trajectory_training_losses(
        outputs["proposal_traj"], future_motion, outputs["proposal_scores"], validity,
        sigma=cfg.trajectory_sigma, temperature=cfg.trajectory_responsibility_temperature,
    )
    smooth = smoothness_loss(outputs["proposal_traj"], validity)
    curve = batch["future_label_curve"].float()
    curve_valid = curve >= 0
    future_loss = outputs["future_logit"].sum() * 0.0
    teacher_loss = future_loss
    if curve_valid.any():
        probabilities = outputs["future_risk_curve"].reshape_as(curve).float().clamp(1e-6, 1 - 1e-6)
        curve_weights = weights[:, None].expand_as(curve)[curve_valid].float()
        with torch.autocast(device_type=probabilities.device.type, enabled=False):
            terms = F.binary_cross_entropy(probabilities[curve_valid], curve[curve_valid], reduction="none")
            future_loss = (terms * curve_weights).sum() / curve_weights.sum().clamp_min(1.0)
        teacher_valid = curve_valid & validity.any(-1)
        if teacher_valid.any() and "ground_truth_risk_logits" in outputs:
            teacher_loss = F.binary_cross_entropy_with_logits(
                outputs["ground_truth_risk_logits"][teacher_valid].float(), curve[teacher_valid]
            )
    regularization = F.relu(outputs["fall_logit"].abs() - cfg.logit_regularization_limit).square().mean()
    latent = outputs.get("latent_distill_loss", future_loss * 0.0)
    return (
        cfg.loss_cls * cls + cfg.loss_traj * traj + cfg.loss_score * score
        + cfg.loss_smooth * smooth + cfg.loss_current * current_loss
        + cfg.loss_future * future_loss + cfg.loss_future_teacher * teacher_loss
        + cfg.loss_latent_distill * latent + cfg.loss_logit_regularization * regularization
    )


def head_loss(outputs, batch):
    weights = torch.where(
        batch["clip_mask"].bool(), batch["sample_weight"], torch.zeros_like(batch["sample_weight"])
    ).amax(1).clamp_min(1.0)
    return weighted_bce(
        outputs["temporal_logit"], batch["video_label"].float(), weights,
        valid_mask=outputs["temporal_valid"].bool(),
    )
