from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import math
import numpy as np
import torch
from torch import nn
from .models import FallJEPANet
from .config import PACKAGE_NAME, STRATEGY, default_config

ROOT = Path(__file__).resolve().parents[1]
HEAD_RUN = 'F42_COMBO_LAST_HEAD_s42_r2'


CLIP_OUTPUTS = ['clip_context', 'clip_logit', 'current_probability', 'future_probability', 'proposal_trajectory', 'proposal_probability', 'future_risk_curve', 'future_logit']
HEAD_INPUTS = ['clip_context', 'clip_logits', 'future_logits', 'clip_mask', 'clip_time', 'video_duration', 'temporal_valid']
HEAD_OUTPUTS = ['fall_probability', 'video_logit', 'clip_attention', 'temporal_valid_output']


def load_model(checkpoint, device='cpu'):
    path = Path(checkpoint)
    if not path.is_file():
        raise FileNotFoundError(f'缺少 F42 权重 {path}')
    payload = torch.load(path, map_location='cpu', weights_only=True)
    source = payload.get('config', {})
    model_cfg = source.get('model', {})
    data_cfg = source.get('data', {})
    expected = STRATEGY
    profile = payload.get('strategy') or source.get('train', {}).get('experiment_profile')
    if (profile != expected or model_cfg.get('motion_dim') != 8
            or not data_cfg.get('human_enabled') or data_cfg.get('state_source') != 'motion8'
            or model_cfg.get('human_gate', False)
            or model_cfg.get('use_cross_clip_temporal') is not True
            or model_cfg.get('cross_clip_risk_residual', False) is not True):
        raise ValueError(f'需要 {expected} 人体 motion8 权重，收到 {profile!r}')
    cfg = default_config()
    model = FallJEPANet(cfg.model)
    keys = model.state_dict().keys()
    ignored = ('mil_attention_', 'temporal_next_predictor.', 'fusion_gate_head.')
    unexpected = [k for k in payload['model'] if k not in keys and not k.startswith(ignored)]
    if unexpected:
        raise ValueError(f'F42 权重结构不匹配 {unexpected[:3]}')
    state = {key: value for key, value in payload['model'].items() if key in keys}
    model.load_state_dict(state, strict=True)
    return model.to(device).eval(), cfg


def publish_checkpoint(source, destination):
    model, cfg = load_model(source)
    data = {k: getattr(cfg.data, k) for k in ('human_enabled', 'state_source', 'sample_fps',
            'input_size', 'history_frames', 'future_frames', 'human_weights_sha256', 'seed', 'split_seed',
            'human_backend', 'human_min_hits', 'human_score', 'human_low_score', 'human_match_iou',
            'human_hold_seconds', 'human_detect_seconds', 'velocity_clip', 'min_motion_area')}
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    torch.save({'format_version': 4, 'package': PACKAGE_NAME, 'strategy': STRATEGY,
                'model': model.state_dict(), 'config': {'model': vars(cfg.model), 'data': data}}, destination)
    return destination


class ClipExport(nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, frames, history_motion):
        output = self.model(frames, history_motion, 8)
        return (output['context'], output['fall_logit'], output['current_logit'].sigmoid(), output['future_logit'].sigmoid(), output['proposal_traj'], output['proposal_probabilities'], output['future_risk_curve'], output['future_logit'])


class HeadExport(nn.Module):
    def __init__(self, model):
        super().__init__()
        self.input_proj = model.cross_clip_input_proj
        self.gru = model.cross_clip_temporal
        self.attention = model.cross_clip_attention
        self.pool_proj = model.temporal_pool_proj
        self.classifier = model.video_cls_head

    def forward(self, clip_context, clip_logits, future_logits, clip_mask, clip_time, video_duration, temporal_valid):
        mask = clip_mask.bool()
        lengths = mask.long().sum(1).clamp_min(1)
        valid = temporal_valid.bool() & (lengths >= 2)
        duration = video_duration.float().reshape(-1).clamp_min(1e-3)
        clip_time = clip_time.float().clamp_min(0)
        progress = (clip_time / duration[:, None]).clamp(0, 1)
        delta_time = torch.cat([torch.zeros_like(clip_time[:, :1]), (clip_time[:, 1:] - clip_time[:, :-1]).clamp_min(0)], 1)
        delta_time = (delta_time / duration[:, None]).clamp(0, 1)
        duration_feature = (torch.log1p(duration).clamp(max=math.log1p(60)) / math.log1p(60))[:, None].expand_as(clip_time)
        time_features = torch.stack([progress, delta_time, duration_feature], -1)
        transition = torch.cat([torch.zeros_like(clip_context[:, :1]), clip_context[:, 1:] - clip_context[:, :-1]], 1)
        risk_pair = torch.stack((clip_logits, future_logits), dim=-1)
        inputs = self.input_proj(torch.cat([clip_context, risk_pair, transition, time_features], -1)) * mask[:, :, None]
        sequence, _ = self.gru(inputs)
        attention = self.attention(sequence).squeeze(-1).masked_fill(~mask, torch.finfo(sequence.dtype).min).softmax(1)
        pooled = (sequence * attention[:, :, None]).sum(1)
        last = sequence.gather(1, (lengths - 1)[:, None, None].expand(-1, 1, sequence.shape[-1])).squeeze(1)
        maximum = sequence.masked_fill(~mask[:, :, None], -1e4).amax(1)
        context = self.pool_proj(torch.cat([pooled, last, maximum], -1))
        temporal_logit = self.classifier(context).squeeze(-1)
        ranked = clip_logits.masked_fill(~mask, -1e4).sort(descending=True, dim=1).values
        count = lengths.clamp(max=3)
        selected = torch.arange(clip_logits.shape[1], device=clip_logits.device)[None] < count[:, None]
        mil_logit = torch.where(selected, ranked, torch.zeros_like(ranked)).sum(1) / count
        video_logit = torch.where(valid, mil_logit + temporal_logit, mil_logit)
        return video_logit.sigmoid(), video_logit, attention, valid


def export_models(checkpoint, output_dir, verify=True):
    import onnx
    import onnxruntime as ort
    torch.set_num_threads(4)
    model, _ = load_model(checkpoint)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    clip = ClipExport(model).eval()
    head = HeadExport(model).eval()
    generator = torch.Generator().manual_seed(42)
    frames = torch.randint(0, 256, (1, 8, 3, 224, 224), dtype=torch.uint8, generator=generator)
    motion = torch.rand(1, 8, 8, generator=generator)
    motion[..., 6:] = motion[..., 6:] * 2 - 1
    clip_path, head_path = output_dir / 'F42_clip.onnx', output_dir / 'F42_head.onnx'
    with torch.no_grad():
        torch.onnx.export(clip, (frames, motion), str(clip_path), input_names=['frames', 'history_motion'], output_names=CLIP_OUTPUTS, dynamic_axes={name: {0: 'clips'} for name in ['frames', 'history_motion', *CLIP_OUTPUTS]}, opset_version=18, dynamo=False)
        args = (torch.rand(2, 5, 384, generator=generator), torch.rand(2, 5, generator=generator), torch.randn(2, 5, generator=generator), torch.tensor([[1, 1, 1, 1, 1], [1, 1, 0, 0, 0]], dtype=torch.bool), torch.arange(5).float()[None].expand(2, -1), torch.tensor([5., 3.]), torch.tensor([True, False]))
        axes = {name: {0: 'batch', 1: 'clips'} for name in HEAD_INPUTS[:5]}
        axes.update({name: {0: 'batch'} for name in [*HEAD_INPUTS[5:], *HEAD_OUTPUTS]})
        axes['clip_attention'] = {0: 'batch', 1: 'clips'}
        torch.onnx.export(head, args, str(head_path), input_names=HEAD_INPUTS, output_names=HEAD_OUTPUTS, dynamic_axes=axes, opset_version=18, dynamo=False)
    for path in (clip_path, head_path):
        onnx.checker.check_model(onnx.load(str(path)))
    if verify:
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        clip_session = ort.InferenceSession(str(clip_path), sess_options=options, providers=['CPUExecutionProvider'])
        head_session = ort.InferenceSession(str(head_path), sess_options=options, providers=['CPUExecutionProvider'])
        maximum_error = 0.
        with torch.no_grad():
            for count in [1, 2]:
                x = frames.expand(count, -1, -1, -1, -1).clone()
                h = motion.expand(count, -1, -1).clone()
                if count == 2:
                    x[1].zero_()
                    h[1].zero_()
                expected = clip(x, h)
                actual = clip_session.run(None, {'frames': x.numpy(), 'history_motion': h.numpy()})
                for a, b in zip(expected, actual):
                    np.testing.assert_allclose(a.numpy(), b, rtol=2e-4, atol=2e-5)
                    maximum_error = max(maximum_error, float(np.abs(a.numpy() - b).max()))
            for batch, count, lengths in [(1, 1, [1]), (2, 3, [3, 2]), (2, 7, [7, 1]), (1, 24, [24]), (1, 64, [64])]:
                context = torch.randn(batch, count, 384, generator=generator)
                logits = torch.randn(batch, count, generator=generator)
                mask = torch.arange(count)[None] < torch.tensor(lengths)[:, None]
                times = torch.arange(count).float()[None].expand(batch, -1) * .25
                durations = torch.full((batch,), max(count * .25, 1.))
                valid = (torch.tensor(lengths) >= 3) & ((torch.tensor(lengths) - 1) * .25 >= .75)
                future = torch.randn(batch, count, generator=generator)
                inputs = (context, logits, future, mask, times, durations, valid)
                expected = head(*inputs)
                actual = head_session.run(None, {key: value.numpy() for key, value in zip(HEAD_INPUTS, inputs)})
                reference = model.aggregate_video_context(context, logits, mask, torch.arange(count)[None].expand(batch, -1), clip_time=times, video_duration=durations, temporal_valid=valid, future_logits=future)
                torch.testing.assert_close(expected[1], reference['video_logit'], rtol=2e-4, atol=2e-5)
                for a, b in zip(expected, actual):
                    if a.dtype == torch.bool:
                        np.testing.assert_array_equal(a.numpy(), b)
                    else:
                        np.testing.assert_allclose(a.numpy(), b, rtol=2e-4, atol=2e-5)
                        maximum_error = max(maximum_error, float(np.abs(a.numpy() - b).max()))
        print(f'ONNX verified: maximum absolute error {maximum_error:.8g}')
    return clip_path, head_path


def publish_f42(source, output_dir=ROOT / 'models'):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    weights = ROOT / 'weights'
    weights.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=weights) as temp, TemporaryDirectory(dir=output_dir) as staging:
        checkpoint = publish_checkpoint(source, Path(temp) / 'F42_head.pt')
        clip, head = export_models(checkpoint, staging)
        clip.replace(output_dir / clip.name)
        head.replace(output_dir / head.name)
        checkpoint.replace(weights / checkpoint.name)
    return weights / 'F42_head.pt'


def main():
    parser = argparse.ArgumentParser(description='导入 V4.1 F42 残差头并导出两段 ONNX')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--v41-root', type=Path)
    source.add_argument('--checkpoint', type=Path)
    parser.add_argument('--output', type=Path, default=ROOT / 'models')
    args = parser.parse_args()
    checkpoint = args.checkpoint or ROOT / 'weights' / 'F42_head.pt'
    if args.v41_root:
        source = args.v41_root / 'outputs' / 'experiments_v41' / HEAD_RUN / 'best.pt'
        if not source.is_file():
            parser.error(f'残差头尚未就绪，缺少 {source}')
        publish_f42(source, args.output)
        return
    export_models(checkpoint, args.output)


if __name__ == '__main__':
    main()
