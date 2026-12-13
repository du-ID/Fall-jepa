from collections import deque
from dataclasses import asdict, dataclass, replace
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class OverlayState:
    status: str
    message: str
    alarm: bool = False
    prediction_visible: bool = False
    warning_source: str | None = None
    observation_time: float | None = None
    descent_rate: float | None = None
    relative_drop: float | None = None
    track_id: object = None
    body_box: tuple | None = None
    current_probability: float | None = None
    future_probability: float | None = None
    current_display: float | None = None
    future_display: float | None = None
    future_risk_curve: tuple = ()
    trajectory: tuple = ()
    eta_seconds: float | None = None
    horizon_seconds: float = 1.0
    timestamp: float | None = None
    result_age_ms: float | None = None
    latency_ms: float | None = None
    display_score: float | None = None
    motion_evidence: float = 0.
    motion_display: float = 0.
    posture_support: float = 0.
    trajectory_support: float = 0.
    reason_zh: str = ''
    trajectory_source: str | None = None
    trajectory_origin: tuple | None = None
    trajectory_index: int | None = None
    trajectory_count: int = 0

    def to_dict(self):
        return asdict(self)


def fresh_display_state(state, now, max_age_seconds=.75):
    if state is None or now is None:
        return None
    observed = state.observation_time if state.observation_time is not None else state.timestamp
    if observed is None:
        return state
    if not 0 <= now - observed <= max_age_seconds:
        return OverlayState('RESULT DELAYED', 'Waiting for a fresh observation', reason_zh='等待最新人体观测')
    if state.prediction_visible and (state.timestamp is None or not 0 <= now - state.timestamp <= max_age_seconds):
        if state.warning_source == 'motion':
            return replace(state, prediction_visible=False, current_probability=None, future_probability=None,
                           current_display=None, future_display=None, trajectory=(), future_risk_curve=(),
                           eta_seconds=None, trajectory_source=None, trajectory_origin=None,
                           trajectory_index=None, trajectory_count=0, display_score=100 * state.motion_display)
        return OverlayState('RESULT DELAYED', 'Waiting for a fresh prediction', reason_zh='等待最新模型结果')
    return state


class OverlayPolicy:
    def __init__(self, sample_fps=8.0, prewarning_threshold=.30,
                 warning_threshold=.50, fall_threshold=.50,
                 max_result_age=.75, max_latency_ms=750., risk_ema_alpha=.50,
                 prewarning_hold=.60, warning_hold=.80, fall_hold=4.0):
        self.sample_fps = float(sample_fps)
        self.prewarning_threshold = float(prewarning_threshold)
        self.warning_threshold = float(warning_threshold)
        self.fall_threshold = float(fall_threshold)
        self.max_result_age = float(max_result_age)
        self.max_latency_ms = float(max_latency_ms)
        self.alpha = float(risk_ema_alpha)
        self.holds = (float(prewarning_hold), float(warning_hold), float(fall_hold))
        self.reset()

    def reset(self):
        self._result = None
        self._observed = None
        self._generation = None
        self._track_id = None
        self._last_processed = None
        self._motion_history = deque(maxlen=4)
        self._risk_history = deque(maxlen=3)
        self._baseline_y = None
        self._current_display = None
        self._future_display = None
        self._until = [-math.inf, -math.inf, -math.inf]
        self._score_track = None
        self._motion_peak = self._model_peak = 0.
        self._motion_time = self._model_time = None
        self._model_reasons = ['', '', '']
        self._last_now = None

    def _clear_prediction(self):
        self._last_processed = None
        self._motion_history.clear()
        self._risk_history.clear()
        self._baseline_y = None
        self._current_display = None
        self._future_display = None
        self._until = [-math.inf, -math.inf, -math.inf]
        self._model_reasons = ['', '', '']

    @staticmethod
    def _peak(value, timestamp, previous, previous_time):
        if previous_time is None or timestamp < previous_time:
            return value
        return max(value, previous * 2 ** (-(timestamp - previous_time) / .35))

    def _score(self, state, row):
        if not state.prediction_visible and state.warning_source != 'motion':
            self._score_track = None
            self._motion_time = self._model_time = None
            self._motion_peak = self._model_peak = 0.
            return state
        if state.track_id != self._score_track:
            self._score_track = state.track_id
            self._motion_time = self._model_time = None
        evidence = self._probability(row.get('motion_evidence', 0.)) or 0.
        self._motion_peak = self._peak(evidence, state.observation_time, self._motion_peak, self._motion_time)
        self._motion_time = state.observation_time
        if state.prediction_visible:
            current = state.current_probability * (.25 + .75 * state.posture_support)
            future = state.future_probability * (.25 + .75 * max(state.posture_support, state.trajectory_support))
            model = max(current, future)
            self._model_peak = self._peak(model, state.timestamp, self._model_peak, self._model_time)
            self._model_time = state.timestamp
        else:
            self._model_peak, self._model_time = 0., None
        return replace(state, display_score=100 * max(self._model_peak, self._motion_peak),
                       motion_evidence=evidence, motion_display=self._motion_peak)

    def _smooth(self, value, previous):
        if previous is None or value >= previous:
            return value
        return previous + self.alpha * (value - previous)

    @staticmethod
    def _box(value):
        if value is None:
            return None
        box = np.asarray(value, dtype=np.float32).reshape(-1)
        if box.shape != (4,) or not np.isfinite(box).all():
            return None
        box = np.clip(box, 0, 1)
        return tuple(float(x) for x in box) if box[2] > box[0] and box[3] > box[1] else None

    @staticmethod
    def _probability(value):
        if value is None:
            return None
        value = float(value)
        return float(np.clip(value, 0, 1)) if math.isfinite(value) else None

    def update(self, result=None, now=0., warming_up=False):
        now = float(now)
        if self._last_now is not None and now < self._last_now:
            self.reset()
        self._last_now = now
        if result is not None:
            observed_at = float(result.get('observation_time', result['timestamp']))
            generation = result.get('generation')
            if generation != self._generation:
                self.reset()
                self._generation = generation
            if observed_at <= now + 1e-6 and (self._observed is None or observed_at >= self._observed):
                self._observed = observed_at
                self._result = dict(result)
        state = self._model_state(now, warming_up)
        if self._result is None:
            return state
        row = self._result
        observed_at = self._observed
        level = row.get('trend_level')
        fresh = (0 <= now - observed_at <= self.max_result_age and
                 0 <= float(row.get('observation_latency_ms', row.get('latency_ms', 0))) <= self.max_latency_ms)
        if not fresh:
            self._clear_prediction()
            return self._score(OverlayState('RESULT DELAYED', 'Waiting for a fresh observation',
                                            reason_zh='等待最新人体观测'), row)
        tracked = row.get('track_id') is not None and self._box(row.get('body_box')) is not None
        if tracked and not state.trajectory and row.get('track_forecast') is not None:
            points = np.asarray(row['track_forecast'])
            origin = np.asarray(row.get('track_origin', ()))
            if points.shape == (8, 2) and origin.shape == (2,) and np.isfinite(points).all() and np.isfinite(origin).all():
                state = replace(state, trajectory=tuple(map(tuple, points.tolist())), trajectory_source='track',
                                trajectory_origin=tuple(map(float, origin)), track_id=row['track_id'],
                                body_box=self._box(row['body_box']))
        active = state.status in {'EARLY WARNING', 'PRE-WARNING', 'FALL DETECTED'}
        state = replace(state, observation_time=observed_at, descent_rate=row.get('descent_rate'),
                        relative_drop=row.get('relative_drop'), warning_source='model' if active else None)
        model_has_priority = state.status == 'FALL DETECTED' or (state.status == 'EARLY WARNING' and level == 'PRE-WARNING')
        if tracked and level in {'PRE-WARNING', 'EARLY WARNING'} and not model_has_priority:
            state = replace(state, status=level, alarm=level == 'EARLY WARNING', warning_source='motion',
                            track_id=row['track_id'], body_box=self._box(row['body_box']),
                            reason_zh='人体快速下沉，出现失衡迹象' if level == 'PRE-WARNING' else '下坠趋势持续，身体失衡',
                            message=row.get('trend_reason') or 'Sustained upper-body descent')
        return self._score(state, row)

    def _model_state(self, now, warming_up):
        if self._result is None:
            self._clear_prediction()
            return OverlayState('WARMING UP' if warming_up else 'SEARCHING HUMAN',
                                'Collecting observed history' if warming_up else 'No person locked',
                                reason_zh='正在收集历史帧' if warming_up else '等待锁定人体')
        result = self._result
        timestamp = float(result['timestamp'])
        age = max(0., now - timestamp)
        latency = float(result['latency_ms']) if result.get('latency_ms') is not None else None
        track_id = result.get('track_id')
        box = self._box(result.get('body_box'))
        base = dict(track_id=track_id, body_box=box, timestamp=timestamp,
                    result_age_ms=age * 1000, latency_ms=latency,
                    horizon_seconds=8 / self.sample_fps)
        if age > self.max_result_age or (latency is not None and latency > self.max_latency_ms):
            self._clear_prediction()
            base['body_box'] = None
            return OverlayState('RESULT DELAYED', 'Waiting for a fresh prediction', reason_zh='等待最新模型结果', **base)
        if box is None:
            self._clear_prediction()
            self._track_id = None
            return OverlayState('SEARCHING HUMAN', 'No person locked', reason_zh='等待锁定人体', **base)
        if track_id != self._track_id:
            self._clear_prediction()
            self._track_id = track_id
        current = self._probability(result.get('current_probability'))
        future = self._probability(result.get('future_probability'))
        if warming_up or current is None or future is None:
            self._clear_prediction()
            return OverlayState('MODEL PENDING', 'Collecting observed history', reason_zh='正在收集历史帧', **base)
        bx, by, ex, ey = box
        width, height = ex - bx, ey - by
        center = (by + ey) * .5
        curve = np.asarray(result.get('future_risk_curve', []), dtype=np.float32).reshape(-1)
        curve = np.clip(curve, 0, 1) if np.isfinite(curve).all() else np.empty(0)
        proposals = np.asarray(result.get('proposal_trajectory', []), dtype=np.float32)
        weights = np.asarray(result.get('proposal_probability', []), dtype=np.float32).reshape(-1)
        trajectory = np.empty((0, 8), dtype=np.float32)
        index = None
        origin = np.asarray(result.get('forecast_origin', ()), dtype=np.float32)
        if (proposals.ndim == 3 and proposals.shape[1:] == (8, 8)
                and proposals.shape[0] == weights.size and weights.size > 0
                and np.isfinite(proposals).all() and np.isfinite(weights).all()):
            index = int(weights.argmax())
            trajectory = proposals[index]
        eta = None
        forecast_drop = 0.
        if trajectory.size:
            forecast_drop = float(trajectory[:, 1].max() - trajectory[0, 1]) / max(height, .01)
            risks = np.clip(2 * np.maximum(trajectory[:, 1] - trajectory[0, 1], 0)
                            + np.maximum(trajectory[:, 4] - trajectory[0, 4], 0)
                            + .5 * np.abs(trajectory[:, 5] - trajectory[0, 5]), 0, 1)
            hits = np.flatnonzero(risks >= .08)
            if hits.size:
                eta = float(hits[0] + 1) / self.sample_fps
        if self._last_processed != timestamp:
            self._last_processed = timestamp
            self._motion_history.append((center, width, height))
            self._risk_history.append(future)
            if self._baseline_y is None:
                self._baseline_y = center
            human_trend = False
            if len(self._motion_history) >= 4:
                first, last = self._motion_history[0], self._motion_history[-1]
                lowered = (last[0] - first[0]) / max(first[2], .01)
                aspect_delta = last[1] / last[2] - first[1] / first[2]
                human_trend = lowered >= .06 and aspect_delta >= .12
            posture = (width / height >= .75 and (center - self._baseline_y) / height >= .14)
            supported_forecast = forecast_drop >= .1 and current >= self.fall_threshold
            trend_delta = self._risk_history[-1] - self._risk_history[0] if len(self._risk_history) >= 3 else 0.
            conditions = (future >= self.prewarning_threshold and human_trend
                          and (trend_delta >= .02 or current >= .20),
                          future >= self.warning_threshold and (human_trend or posture or supported_forecast),
                          current >= self.fall_threshold and posture)
            reasons = ('未来风险升高，人体姿态正在变化',
                       '未来风险升高，预测轨迹支持下坠' if supported_forecast else '未来风险升高，人体姿态支持',
                       '当前风险升高且姿态支持跌倒')
            for index, active in enumerate(conditions):
                if active:
                    self._until[index] = now + self.holds[index]
                    self._model_reasons[index] = reasons[index]
            self._current_display = self._smooth(current, self._current_display)
            self._future_display = self._smooth(future, self._future_display)
        if now <= self._until[2]:
            status, message, reason = 'FALL DETECTED', 'Current risk confirmed by body posture', self._model_reasons[2]
        elif now <= self._until[1]:
            status, message, reason = 'EARLY WARNING', 'Predicted risk with a supported body trend', self._model_reasons[1]
        elif now <= self._until[0]:
            status, message, reason = 'PRE-WARNING', 'Body motion is moving toward a risk pattern', self._model_reasons[0]
        else:
            status, message, reason = 'MONITORING', 'Person locked / observing motion', '人体已锁定，持续观察姿态'
        posture_support = min(1., width / (.75 * height),
                              max(0., (center - self._baseline_y) / (.14 * height)))
        return OverlayState(status, message, reason_zh=reason, alarm=status in {'FALL DETECTED', 'EARLY WARNING'},
                            posture_support=posture_support, trajectory_support=min(1., forecast_drop / .10),
                            prediction_visible=True, current_probability=current,
                            future_probability=future, current_display=self._current_display,
                            future_display=self._future_display,
                            future_risk_curve=tuple(float(x) for x in curve),
                            trajectory=tuple(tuple(float(x) for x in row) for row in trajectory),
                            trajectory_source='model' if index is not None else None,
                            trajectory_origin=tuple(map(float, origin)) if index is not None and origin.shape == (2,) and np.isfinite(origin).all() else None,
                            trajectory_index=index, trajectory_count=len(weights) if index is not None else 0,
                            eta_seconds=eta if status in {'PRE-WARNING', 'EARLY WARNING'} else None, **base)


COLORS = {'MONITORING': (178, 206, 94), 'MODEL PENDING': (197, 169, 110),
          'WARMING UP': (197, 169, 110), 'SEARCHING HUMAN': (168, 155, 145),
          'RESULT DELAYED': (168, 155, 145), 'PRE-WARNING': (82, 206, 242),
          'EARLY WARNING': (62, 160, 248), 'FALL DETECTED': (92, 91, 239)}


def status_text(status):
    return {'MONITORING': 'Monitoring', 'MODEL PENDING': 'Collecting history',
            'WARMING UP': 'Warming up', 'SEARCHING HUMAN': 'Searching for a person',
            'RESULT DELAYED': 'Waiting for a fresh result', 'PRE-WARNING': 'Pre-warning',
            'EARLY WARNING': 'Early warning', 'FALL DETECTED': 'Fall detected',
            'SOURCE STOPPED': 'Monitoring stopped', 'PLAYBACK FINISHED': 'Playback finished',
            'PREVIEW PAUSED': 'Preview paused'}.get(status, str(status))


def reason_text(state):
    translations = {
        '人体快速下沉，出现失衡迹象': 'Rapid descent with signs of imbalance',
        '下坠趋势持续，身体失衡': 'Sustained descent and loss of balance',
        '未来风险升高，人体姿态正在变化': 'Future risk is rising as posture changes',
        '未来风险升高，预测轨迹支持下坠': 'Elevated future risk and a downward forecast',
        '未来风险升高，人体姿态支持': 'Elevated future risk with matching posture',
        '当前风险升高且姿态支持跌倒': 'High current risk and a fall-like posture',
        '人体已锁定，持续观察姿态': 'Tracking posture and motion',
        '等待锁定人体': 'Waiting for a confirmed person track',
        '正在收集历史帧': 'Collecting eight observed frames',
        '等待最新人体观测': 'Waiting for a fresh person observation',
        '等待最新模型结果': 'Waiting for a fresh model prediction',
    }
    if state.reason_zh in translations:
        return translations[state.reason_zh]
    if state.message and state.message.isascii():
        return state.message
    return status_text(state.status)


def draw_overlay(frame_bgr, state, now=None, copy=True):
    from .forecast_path import draw_forecast_path
    from .hud_text import hud_tile
    frame = frame_bgr.copy() if copy else frame_bgr
    height, width = frame.shape[:2]
    scale = min(width / 1280., height / 720.)
    margin = max(8, round(20 * scale))
    mode = 'compact' if width < 600 or height < 320 else 'medium' if width < 900 or height < 500 else 'large'
    panel_width = min(width - margin * 2, 226 if mode == 'compact' else 286 if mode == 'medium' else round(min(410, width * .34)))
    color = COLORS.get(state.status, COLORS['SEARCHING HUMAN'])
    if state.body_box is not None:
        box = np.clip(np.asarray(state.body_box), 0, 1) * np.array([width - 1, height - 1, width - 1, height - 1])
        x1, y1, x2, y2 = np.rint(box).astype(int)
        length = max(7, min(x2 - x1, y2 - y1) // 5)
        thickness = max(1, round(3 * scale))
        for x, y, dx, dy in [(x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)]:
            cv2.line(frame, (x, y), (x + dx * length, y), color, thickness, cv2.LINE_AA)
            cv2.line(frame, (x, y), (x, y + dy * length), color, thickness, cv2.LINE_AA)
    waiting = state.status in {'SEARCHING HUMAN', 'RESULT DELAYED', 'WARMING UP', 'MODEL PENDING',
                               'SOURCE STOPPED', 'PLAYBACK FINISHED', 'PREVIEW PAUSED'}
    score = None if waiting else getattr(state, 'display_score', None)
    score = round(float(np.clip(score, 0, 100))) if score is not None and math.isfinite(float(score)) else None
    model_visible = state.prediction_visible and not waiting
    current = round(float(state.current_probability) * 100, 1) if model_visible and state.current_probability is not None else None
    future = round(float(state.future_probability) * 100, 1) if model_visible and state.future_probability is not None else None
    curve = tuple(float(x) for x in np.clip(state.future_risk_curve, 0, 1)) if model_visible else ()
    path_visible = state.body_box is not None and state.trajectory_source in ('model', 'track') and bool(state.trajectory)
    if path_visible:
        draw_forecast_path(frame, state.trajectory, origin=state.trajectory_origin, color=color)
    eta = (float(state.eta_seconds) if model_visible and state.trajectory_source == 'model' and state.eta_seconds is not None
           and state.status in {'PRE-WARNING', 'EARLY WARNING'} else None)
    details = None
    if path_visible:
        xy = np.asarray(state.trajectory, dtype=float)[:, :2]
        observed = state.trajectory_origin is not None
        if observed:
            xy = np.vstack((state.trajectory_origin, xy))
        offsets = np.round((xy[-8:] - xy[0]) * 100, 1)
        relative = np.rint((xy - xy[0]) * (width - 1, height - 1)).astype(int)
        details = (state.trajectory_source, state.trajectory_index, state.trajectory_count, observed,
                   tuple(map(tuple, relative.tolist())), tuple(map(tuple, offsets.tolist())))
    tile, mask, telemetry_y, age_x, latency_x, foot_size = hud_tile(
        panel_width, mode, status_text(state.status), reason_text(state), score, current, future, curve,
        eta, round(float(state.horizon_seconds), 3), str(state.track_id) if state.track_id is not None else '', color[::-1], details)
    if tile.shape[0] > height - margin * 2:
        available = max(1, height - margin * 2)
        ratio = available / tile.shape[0]
        panel_width = max(1, round(panel_width * ratio))
        tile = cv2.resize(tile, (panel_width, available), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (panel_width, available), interpolation=cv2.INTER_NEAREST)
        telemetry_y, age_x, latency_x, foot_size = (round(v * ratio) for v in (telemetry_y, age_x, latency_x, foot_size))
    tile_height = tile.shape[0]
    region = frame[margin:margin + tile_height, margin:margin + panel_width]
    blended = cv2.addWeighted(tile[:tile_height], .94, region, .06, 0)
    cv2.copyTo(blended, mask[:tile_height], region)
    age = state.result_age_ms if now is None or state.timestamp is None else max(0., float(now) - state.timestamp) * 1000
    age_text = '--' if age is None else f'{age:.0f} ms'
    latency_text = '--' if state.latency_ms is None else f'{state.latency_ms:.0f} ms'
    baseline = margin + telemetry_y + foot_size - 1
    if baseline < height - margin:
        font_scale = max(.28, foot_size / 24.)
        for text, x in [(age_text, age_x), (latency_text, latency_x)]:
            cv2.putText(frame, text, (margin + x, baseline), cv2.FONT_HERSHEY_SIMPLEX,
                        font_scale, (188, 184, 166), 1, cv2.LINE_AA)
    return frame
