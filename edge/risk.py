from dataclasses import dataclass
import math

from .config import RiskConfig
from .runtime import MAX_RESULT_AGE_SECONDS, prediction_is_current
from .vision import OverlayState, PreviewOverlay


@dataclass(frozen=True)
class RiskUpdate:
    score: float
    level: str
    critical_entered: bool


@dataclass(frozen=True)
class LocalWarningUpdate:
    level: str = ""
    reason: str = ""
    observation_time: float | None = None
    entered: bool = False
    business_level: str | None = None
    source: str | None = None
    source_time: float | None = None


class LocalWarningGate:
    def __init__(self, max_age_seconds=.75):
        self.max_age_seconds = float(max_age_seconds)
        self.reset()

    def reset(self):
        self._now = None
        self._clear()

    def _clear(self):
        self._identity = None
        self._observation_time = None
        self._source_updates = {}
        self._last_early_time = None
        self._update = LocalWarningUpdate()
        return self._update

    def update(self, overlay, now, source_generation=None, *, policy_state=None):
        now = float(now)
        if not math.isfinite(now):
            self.reset()
            return self._update
        if self._now is not None and (now < self._now or now - self._now > self.max_age_seconds):
            self._clear()
        self._now = now
        if not overlay:
            return self._clear()
        try:
            box = tuple(float(value) for value in overlay.get('body_box', ()))
            observed_at = float(overlay['observation_time'])
            latency = float(overlay.get('observation_latency_ms', 0))
        except (TypeError, ValueError, KeyError):
            return self._clear()
        if (len(box) != 4 or not all(math.isfinite(value) for value in box)
                or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)
                or not math.isfinite(observed_at) or not 0 <= now - observed_at <= self.max_age_seconds
                or not math.isfinite(latency) or not 0 <= latency <= self.max_age_seconds * 1000):
            return self._clear()
        identity = (source_generation, overlay.get('generation'), overlay.get('track_id'))
        if identity != self._identity:
            self._clear()
            self._identity = identity
        if self._observation_time is not None and observed_at < self._observation_time:
            return self._clear()
        self._observation_time = observed_at
        if policy_state is None:
            level = overlay.get('trend_level', '')
            source = 'motion'
            reason = str(overlay.get('trend_reason') or '')
        else:
            level = policy_state.status
            source = policy_state.warning_source
            reason = policy_state.message
        level = level if level in {'PRE-WARNING', 'EARLY WARNING', 'FALL DETECTED'} else ''
        if not level or source not in {'model', 'motion'}:
            self._update = LocalWarningUpdate(observation_time=observed_at)
            return self._update
        source_time = observed_at
        if source == 'model':
            try:
                source_time = float(overlay['timestamp'])
                model_latency = float(overlay.get('latency_ms', 0))
            except (TypeError, ValueError, KeyError):
                return self._clear()
            if (not math.isfinite(source_time) or not 0 <= now - source_time <= self.max_age_seconds
                    or not math.isfinite(model_latency)
                    or not 0 <= model_latency <= self.max_age_seconds * 1000):
                self._update = LocalWarningUpdate(observation_time=observed_at)
                return self._update
        previous = self._source_updates.get(source)
        if previous is not None:
            if source_time < previous.source_time:
                return self._clear()
            if source_time == previous.source_time:
                if previous.level in {'EARLY WARNING', 'FALL DETECTED'}:
                    self._last_early_time = now
                self._update = LocalWarningUpdate(previous.level, previous.reason, observed_at, False,
                                                  previous.business_level, source, source_time)
                return self._update
        entered = (level == 'EARLY WARNING' and
                   (self._last_early_time is None or now - self._last_early_time > self.max_age_seconds))
        if level in {'EARLY WARNING', 'FALL DETECTED'}:
            self._last_early_time = now
        self._update = LocalWarningUpdate(level, reason, observed_at, entered,
                                          'WARNING' if level in {'EARLY WARNING', 'FALL DETECTED'} else None,
                                          source, source_time)
        self._source_updates[source] = self._update
        return self._update


class RiskEngine:
    def __init__(self, config: RiskConfig):
        self.config = config
        self.reset()

    def reset(self):
        self.score = None
        self.level = "SAFE"
        self.candidate = "SAFE"
        self.candidate_since = 0.0
        self._last_time = None

    def push(self, score: float, timestamp: float) -> RiskUpdate:
        if not math.isfinite(score) or not 0 <= score <= 1 or not math.isfinite(timestamp):
            raise ValueError("风险值须在 [0, 1] 范围内，时间戳须为有限秒数")
        if self._last_time is not None and timestamp < self._last_time:
            self.reset()
        self._last_time = timestamp
        cfg = self.config
        self.score = score if self.score is None else cfg.smoothing * score + (1 - cfg.smoothing) * self.score
        candidate = "SAFE"
        if self.score >= cfg.critical:
            candidate = "CRITICAL"
        elif self.score >= cfg.warning:
            candidate = "WARNING"
        if candidate != self.candidate:
            self.candidate = candidate
            self.candidate_since = timestamp
        elevated = {"SAFE": 0, "WARNING": 1, "CRITICAL": 2}
        hold = cfg.hold_seconds if elevated[candidate] > elevated[self.level] else cfg.recovery_seconds
        previous = self.level
        if timestamp - self.candidate_since >= hold:
            self.level = candidate
        return RiskUpdate(self.score, self.level, previous != "CRITICAL" and self.level == "CRITICAL")


@dataclass(frozen=True)
class PredictionUpdate:
    risk: RiskUpdate | None
    warning: LocalWarningUpdate
    display_state: OverlayState
    inference: str
    fps: float | None
    inferred_at: int | None
    new_prediction: bool


class PredictionPolicy:
    """Compute local display and event eligibility once per inference observation."""

    def __init__(self, config: RiskConfig):
        self.risk = RiskEngine(config)
        self.warning_gate = LocalWarningGate(MAX_RESULT_AGE_SECONDS)
        self.preview = PreviewOverlay()
        self.reset()

    def reset(self):
        self.risk.reset()
        self.warning_gate.reset()
        self.preview.reset()
        self._identity = None
        self._last_prediction = None
        self._result = None
        self._fps = self._inferred_at = None

    def observe(self, item, prediction, *, source, generation, now, config):
        overlay = prediction.overlay or {}
        identity = (generation, overlay.get('generation'), overlay.get('track_id'))
        if identity != self._identity:
            self.reset()
            self._identity = identity
        display = self.preview.update(item, prediction, source=source, inference='ready',
                                      generation=generation, now=now)
        warning = self.warning_gate.update(overlay, now, generation, policy_state=display)
        valid = (prediction.risk is not None and math.isfinite(prediction.risk)
                 and 0 <= prediction.risk <= 1 and prediction_is_current(prediction, now))
        if not valid:
            self.risk.reset()
            self._last_prediction = self._result = None
            self._fps = self._inferred_at = None
            return PredictionUpdate(None, warning, display, 'warming', None, None, False)
        timestamp = prediction.timestamp_seconds
        new_prediction = self._last_prediction is None or timestamp > self._last_prediction
        if new_prediction:
            self.risk.config = config
            self._result = self.risk.push(prediction.risk, timestamp)
            elapsed = timestamp - self._last_prediction if self._last_prediction is not None else 0
            self._fps = 1 / elapsed if elapsed > 0 else None
            self._last_prediction = timestamp
            self._inferred_at = round(item.captured_at - (item.source_seconds - timestamp) * 1000)
        return PredictionUpdate(self._result, warning, display, 'ready', self._fps, self._inferred_at, new_prediction)
