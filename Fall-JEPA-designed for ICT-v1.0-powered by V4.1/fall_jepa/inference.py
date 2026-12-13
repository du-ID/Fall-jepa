from pathlib import Path
import numpy as np

from .config import STRATEGY

ROOT = Path(__file__).resolve().parents[1]


class EdgePredictor:
    def __init__(self, model_dir=ROOT / 'models', threshold=.5, cpu_threads=4, *, live=False):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = cpu_threads
        options.add_session_config_entry('session.intra_op.allow_spinning', '0')
        directory = Path(model_dir)
        self.threshold = float(threshold)
        self.head_session = None
        self.clip_session = ort.InferenceSession(str(directory / 'F42_clip.onnx'),
                                                sess_options=options, providers=['CPUExecutionProvider'])
        if self.clip_session.get_inputs()[1].shape[-1] != 8:
            raise ValueError('F42 需要人体 motion8 输入')
        self.names = [node.name for node in self.clip_session.get_outputs()]
        if not live:
            self.head_session = ort.InferenceSession(str(directory / 'F42_head.onnx'),
                                                     sess_options=options, providers=['CPUExecutionProvider'])
            if 'future_logits' not in {i.name for i in self.head_session.get_inputs()} or 'future_logit' not in self.names:
                raise ValueError('F42 残差头需要与主体逐片段对齐的未来风险 logit')

    def clip(self, frames, motion):
        outputs = self.clip_session.run(None, {'frames': frames[None], 'history_motion': motion[None]})
        return {name: array[0] for name, array in zip(self.names, outputs)}

    def predict(self, frames, history_motion, clip_time, video_duration, temporal_valid=None):
        frames = np.asarray(frames)
        motion = np.asarray(history_motion, dtype=np.float32)
        times = np.asarray(clip_time, dtype=np.float32).reshape(-1)
        count = len(frames)
        if frames.dtype != np.uint8 or frames.shape != (count, 8, 3, 224, 224):
            raise ValueError('frames must be uint8 RGB [clips,8,3,224,224]')
        if count < 1 or motion.shape != (count, 8, 8) or times.shape != (count,):
            raise ValueError('history_motion must be [clips,8,8], with one clip_time per clip')
        duration = float(video_duration)
        if (not np.isfinite(motion).all() or not np.isfinite(times).all() or np.any(np.diff(times) <= 0)
                or not np.isfinite(duration) or duration <= 0):
            raise ValueError('Invalid motion, clip times or video duration')
        clips = [self.clip(x, h) for x, h in zip(frames, motion)]
        logits = np.asarray([c['clip_logit'] for c in clips], dtype=np.float32)
        valid = count >= 3 and float(times[-1] - times[0]) >= .75 and (temporal_valid is None or bool(temporal_valid))
        if self.head_session is None:
            raise RuntimeError('整段视频判定需加载 F42 跨 clip 残差头')
        inputs = {'clip_context': np.stack([c['clip_context'] for c in clips])[None],
                  'clip_logits': logits[None],
                  'future_logits': np.asarray([[c['future_logit'] for c in clips]], dtype=np.float32),
                  'clip_mask': np.ones((1, count), dtype=bool), 'clip_time': times[None],
                  'video_duration': np.array([duration], dtype=np.float32),
                  'temporal_valid': np.array([valid], dtype=bool)}
        probability, enabled = self.head_session.run(['fall_probability', 'temporal_valid_output'], inputs)
        risk, temporal = float(probability[0]), bool(enabled[0])
        positive = risk >= self.threshold
        return {'risk': risk, 'class': 'fall' if positive else 'normal',
                'risk_level': 'critical' if positive else 'normal', 'confidence': risk if positive else 1 - risk,
                'model_version': STRATEGY,
                'aggregation': 'top3_residual' if temporal else 'top3_mean',
                'temporal_valid': temporal, 'clip_count': count,
                'current_probability': float(clips[-1]['current_probability']),
                'future_probability': float(clips[-1]['future_probability'])}
