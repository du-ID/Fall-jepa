from pathlib import Path
import numpy as np


class EdgePredictor:
    def __init__(self, model_dir='models', threshold=.5, cpu_threads=4):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = cpu_threads
        model_dir = Path(model_dir)
        self.clip_session = ort.InferenceSession(str(model_dir / 'B41_clip.onnx'), sess_options=options, providers=['CPUExecutionProvider'])
        self.head_session = ort.InferenceSession(str(model_dir / 'B41_head.onnx'), sess_options=options, providers=['CPUExecutionProvider'])
        self.threshold = float(threshold)

    def predict(self, frames, history_motion, clip_time, video_duration, temporal_valid=None):
        frames = np.asarray(frames)
        motion = np.asarray(history_motion, dtype=np.float32)
        times = np.asarray(clip_time, dtype=np.float32).reshape(-1)
        count = len(frames)
        if frames.dtype != np.uint8 or frames.shape != (count, 8, 3, 224, 224):
            raise ValueError('frames must be uint8 RGB [clips,8,3,224,224]')
        if count < 1 or motion.shape != (count, 8, 6) or times.shape != (count,):
            raise ValueError('history_motion must be [clips,8,6], with one clip_time per clip')
        duration = float(video_duration)
        if not np.isfinite(motion).all() or not np.isfinite(times).all() or np.any(np.diff(times) < 0) or not np.isfinite(duration) or duration <= 0:
            raise ValueError('motion, times and duration must be finite; times must be ordered; duration must be positive')
        outputs = []
        for frame, state in zip(frames, motion):
            outputs.append(self.clip_session.run(None, {'frames': frame[None], 'history_motion': state[None]}))
        context = np.concatenate([output[0] for output in outputs], 0)
        logits = np.concatenate([output[1] for output in outputs], 0)
        if temporal_valid is None:
            temporal_valid = len(np.unique(times)) >= 3 and float(times[-1] - times[0]) >= .75
        head = self.head_session.run(None, {'clip_context': context[None], 'clip_logits': logits[None], 'clip_mask': np.ones((1, count), dtype=bool), 'clip_time': times[None], 'video_duration': np.array([duration], dtype=np.float32), 'temporal_valid': np.array([temporal_valid], dtype=bool)})
        risk = float(head[0][0])
        return {'risk': risk, 'class': 'fall' if risk >= self.threshold else 'normal', 'risk_level': 'critical' if risk >= self.threshold else 'normal', 'confidence': risk if risk >= self.threshold else 1 - risk, 'model_version': 'ICT-v1.0-B41_HEAD', 'temporal_valid': bool(head[3][0]), 'current_probability': float(outputs[-1][2][0]), 'future_probability': float(outputs[-1][3][0]), 'clip_count': count}
