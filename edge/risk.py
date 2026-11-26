from dataclasses import dataclass

from .config import RiskConfig


@dataclass(frozen=True)
class RiskUpdate:
    score: float
    level: str
    critical_entered: bool


class RiskEngine:
    def __init__(self, config: RiskConfig):
        self.config = config
        self.score = None
        self.level = "SAFE"
        self.candidate = "SAFE"
        self.candidate_since = 0.0

    def push(self, score: float, timestamp: float) -> RiskUpdate:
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
