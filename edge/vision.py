from __future__ import annotations

from .runtime import MAX_RESULT_AGE_SECONDS
from fall_jepa.overlay import OverlayPolicy, OverlayState, draw_overlay, fresh_display_state


class PreviewOverlay:
    def __init__(self):
        self.policy = OverlayPolicy(max_result_age=MAX_RESULT_AGE_SECONDS,
                                    max_latency_ms=MAX_RESULT_AGE_SECONDS * 1000)
        self._generation = None
        self._last_frame_time = None
        self._runtime_generation = None
        self.state = OverlayState('SEARCHING HUMAN', 'No person locked')

    def reset(self, generation=None):
        self.policy.reset()
        self._generation = generation
        self._last_frame_time = None
        self._runtime_generation = None
        self.state = OverlayState('SEARCHING HUMAN', 'No person locked')

    @property
    def generation(self):
        return self._generation

    def update(self, item, prediction=None, *, source='streaming', inference='waiting',
               generation=None, now=None, policy_state=None, authoritative=False):
        timestamp = item.source_seconds if item is not None else None
        if (generation != self._generation or
                (timestamp is not None and self._last_frame_time is not None
                 and timestamp < self._last_frame_time)):
            self.reset(generation)
        self._last_frame_time = timestamp
        if item is None or source != 'streaming':
            self.policy.reset()
            status, message = ('PREVIEW PAUSED', 'Monitoring continues in the background') if source == 'paused' else (
                ('PLAYBACK FINISHED', 'Playback has reached its end') if source == 'eof' else
                ('SOURCE STOPPED', 'Waiting for a video source'))
            self.state = OverlayState(status, message)
            return self.state
        if inference in {'loading', 'retrying', 'error', 'idle'}:
            self.policy.reset()
            prediction = None
        now = float(timestamp if now is None else now)
        if authoritative:
            self.state = policy_state or OverlayState('WARMING UP', 'Collecting observed history')
            return self.state
        result = prediction.overlay if prediction is not None else None
        if result is not None:
            runtime_generation = result.get('generation')
            if (self._runtime_generation is not None
                    and runtime_generation != self._runtime_generation):
                self.policy.reset()
            self._runtime_generation = runtime_generation
            if float(result.get('observation_time', result['timestamp'])) > now + 1e-6:
                result = None
        self.state = self.policy.update(result, now=now,
                                        warming_up=inference in {'loading', 'waiting', 'warming', 'retrying', 'error', 'idle'} and result is None)
        return self.state

    def draw(self, frame_bgr, *, now=None):
        return draw_overlay(frame_bgr, self.state, now=now)
