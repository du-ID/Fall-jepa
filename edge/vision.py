"""Low-rate person boxes for preview diagnostics. The risk pipeline does not consume them."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading

import cv2
import numpy as np


Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class PersonTrack:
    track_id: int
    box: Box
    score: float


@dataclass(frozen=True)
class VisionObservation:
    timestamp_seconds: float
    tracks: tuple[PersonTrack, ...] = ()
    error: str | None = None


def _iou(a: Box, b: Box) -> float:
    x1, y1, x2, y2 = a
    u1, v1, u2, v2 = b
    intersection = max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))
    union = (x2 - x1) * (y2 - y1) + (u2 - u1) * (v2 - v1) - intersection
    return intersection / union if union > 0 else 0


class _BoxTracker:
    def __init__(self, expires_after: float):
        self._expires_after = expires_after
        self._active: dict[int, tuple[Box, float]] = {}
        self._next_id = 1

    def update(self, timestamp: float, detections: list[tuple[Box, float]]) -> tuple[PersonTrack, ...]:
        self._active = {key: value for key, value in self._active.items() if timestamp - value[1] <= self._expires_after}
        candidates = sorted(
            ((_iou(box, detection), track_id, index)
             for track_id, (box, _) in self._active.items()
             for index, (detection, _) in enumerate(detections)),
            reverse=True,
        )
        matches: dict[int, int] = {}
        assigned: set[int] = set()
        for similarity, track_id, index in candidates:
            if similarity < .25:
                break
            if index not in matches and track_id not in assigned:
                matches[index] = track_id
                assigned.add(track_id)
        output = []
        for index, (box, score) in enumerate(detections):
            track_id = matches.get(index)
            if track_id is None:
                track_id = self._next_id
                self._next_id += 1
            self._active[track_id] = (box, timestamp)
            output.append(PersonTrack(track_id, box, score))
        return tuple(output)


def _detect(detector: cv2.HOGDescriptor, image: np.ndarray) -> list[tuple[Box, float]]:
    height, width = image.shape[:2]
    if width < 64 or height < 128:
        return []
    boxes, scores = detector.detectMultiScale(image, winStride=(8, 8), padding=(8, 8), scale=1.08)
    output = []
    for rectangle, score in zip(boxes, scores):
        left, top, box_width, box_height = map(int, rectangle)
        box = (max(0, left) / width, max(0, top) / height,
               min(width, left + box_width) / width, min(height, top + box_height) / height)
        if box[2] > box[0] and box[3] > box[1]:
            output.append((box, float(score)))
    return output


class VisionWorker:
    """Recognize upright people on a bounded image, with one pending frame at most."""

    def __init__(self, interval_seconds: float = 1.0):
        if not math.isfinite(interval_seconds) or interval_seconds <= 0:
            raise ValueError("人员检测间隔必须大于 0")
        self._interval = interval_seconds
        self._condition = threading.Condition()
        self._pending = None
        self._latest = None
        self._last_submit = None
        self._generation = 0
        self._closing = False
        self._thread = threading.Thread(target=self._run, name="edge-vision", daemon=True)
        self._thread.start()

    @property
    def latest(self) -> VisionObservation | None:
        with self._condition:
            return self._latest

    def push(self, frame: np.ndarray, timestamp_seconds: float) -> None:
        with self._condition:
            if self._closing:
                return
            if self._last_submit is not None:
                elapsed = timestamp_seconds - self._last_submit
                if elapsed < 0 or elapsed > max(4, self._interval * 4):
                    self._reset()
                elif elapsed + 1e-7 < self._interval:
                    return
            height, width = frame.shape[:2]
            ratio = 480 / max(width, height)
            if ratio < 1:
                preview_size = (max(1, round(width * ratio)), max(1, round(height * ratio)))
                preview = cv2.resize(frame, preview_size, interpolation=cv2.INTER_AREA)
            else:
                preview = frame.copy()
            self._pending = (timestamp_seconds, preview, self._generation)
            self._last_submit = timestamp_seconds
            self._condition.notify()

    def _reset(self) -> None:
        self._pending = None
        self._latest = None
        self._last_submit = None
        self._generation += 1

    def reset(self) -> None:
        with self._condition:
            self._reset()

    def close(self) -> None:
        with self._condition:
            self._closing = True
            self._reset()
            self._condition.notify()
        self._thread.join(1)

    def _run(self) -> None:
        detector = cv2.HOGDescriptor()
        detector.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        active_generation = -1
        tracker = None
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closing or self._pending is not None)
                if self._closing:
                    return
                timestamp, image, generation = self._pending
                self._pending = None
            if generation != active_generation:
                tracker = _BoxTracker(expires_after=self._interval * 3)
                active_generation = generation
            try:
                observation = VisionObservation(timestamp, tracker.update(timestamp, _detect(detector, image)))
            except cv2.error as error:
                observation = VisionObservation(timestamp, error=str(error))
            with self._condition:
                if generation == self._generation:
                    self._latest = observation
