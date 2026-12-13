from __future__ import annotations
from pathlib import Path
import hashlib
from functools import lru_cache
from threading import Lock
import cv2
import numpy as np

def iou(a, b):
    left = np.maximum(a[:2], b[:2])
    right = np.minimum(a[2:], b[2:])
    area = float(np.maximum(right - left, 0).prod())
    return area / max(float((a[2:] - a[:2]).prod() + (b[2:] - b[:2]).prod()) - area, 1e-08)

class PersonDetector:

    def __init__(self, cfg):
        self.cfg = cfg
        self.params = 0
        if cfg.human_backend != 'ssdlite':
            raise ValueError('Only the F42 SSDLite person detector is supported')
        expected = getattr(cfg, 'human_weights_sha256', '')
        if expected and detector_checksum(cfg.human_weights) != expected:
            raise ValueError('Person detector weights checksum does not match the fixed model')
        import torch
        from torchvision.models.detection import ssdlite320_mobilenet_v3_large
        if not Path(cfg.human_weights).is_file():
            raise FileNotFoundError('缺少人体检测权重；请通过human_weights指定外置SSDLite320权重')
        self.device = torch.device(cfg.human_device)
        self.net = ssdlite320_mobilenet_v3_large(weights=None, weights_backbone=None)
        weights = torch.load(cfg.human_weights, map_location='cpu', weights_only=True)
        self.net.load_state_dict(weights, strict=True)
        self.net.to(self.device).eval()
        self.params = sum((p.numel() for p in self.net.parameters()))

    def __call__(self, rgb):
        import torch
        with torch.inference_mode():
            x = torch.from_numpy(np.ascontiguousarray(rgb.transpose(2, 0, 1))).to(self.device).float() / 255
            result = self.net([x])[0]
        (h, w) = rgb.shape[:2]
        return [(box.cpu().numpy() / np.array([w, h, w, h]), float(score)) for (box, score, label) in zip(result['boxes'], result['scores'], result['labels']) if int(label) == 1 and float(score) >= self.cfg.human_low_score]

class PersonTracker:

    def __init__(self, cfg, detector=None, *, detection_cache=None):
        self.cfg = cfg
        self.detector = detector
        self.detection_cache = detection_cache
        self.box = None
        self.gray = None
        self.last_detection = -10000000000.0
        self.last_run = -10000000000.0
        self.score = 0.0
        self.hits = 0
        self.identity = 0

    def _detect(self, rgb, frame_index):
        if self.detection_cache is not None and frame_index is not None and frame_index in self.detection_cache:
            return self.detection_cache[frame_index]
        if self.detector is None:
            self.detector = get_person_detector(self.cfg)
        if self.detection_cache is None or frame_index is None:
            return self.detector(rgb)
        if frame_index not in self.detection_cache:
            self.detection_cache[frame_index] = self.detector(rgb)
        return self.detection_cache[frame_index]

    def update(self, rgb, timestamp, *, frame_index=None, detections=None):
        t = float(timestamp)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        (h, w) = gray.shape
        if self.box is not None and self.gray is not None:
            mask = np.zeros_like(gray)
            (x1, y1, x2, y2) = np.rint(self.box * np.array([w, h, w, h])).astype(int)
            mask[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = 255
            points = cv2.goodFeaturesToTrack(self.gray, maxCorners=40, qualityLevel=0.02, minDistance=5, mask=mask)
            if points is not None and len(points) >= 4:
                (nxt, status, _) = cv2.calcOpticalFlowPyrLK(self.gray, gray, points, None)
                if nxt is not None and status.sum() >= 4:
                    delta = np.median((nxt - points)[status[:, 0] > 0, 0], axis=0) / np.array([w, h])
                    delta = np.clip(delta, -0.1, 0.1)
                    self.box = np.clip(self.box + np.tile(delta, 2), 0, 1)
        if t - self.last_detection > self.cfg.human_hold_seconds:
            self.box = None
            self.hits = 0
        if t - self.last_run >= self.cfg.human_detect_seconds - 1e-08:
            candidates = [(np.clip(np.asarray(b, np.float32), 0, 1), float(s)) for (b, s) in (self._detect(rgb, frame_index) if detections is None else detections) if s >= self.cfg.human_low_score and b[2] > b[0] and (b[3] > b[1])]
            self.last_run = t
            if self.box is None:
                candidates = [(b, s) for (b, s) in candidates if s >= self.cfg.human_score]
                if candidates:
                    (box, score) = max(candidates, key=lambda v: v[1])
                    self.box = box
                    self.score = score
                    self.hits = 1
                    self.last_detection = t
                    self.identity += 1
            else:
                matches = [(b, s) for (b, s) in candidates if iou(self.box, b) >= self.cfg.human_match_iou]
                if matches:
                    (self.box, self.score) = max(matches, key=lambda v: iou(self.box, v[0]) + 0.1 * v[1])
                    self.last_detection = t
                    self.hits += 1
        self.gray = gray
        age = t - self.last_detection
        present = self.box is not None and age <= self.cfg.human_hold_seconds and (self.hits >= self.cfg.human_min_hits)
        return {'person_present': bool(present), 'person_bbox': self.box.tolist() if self.box is not None else None, 'person_confidence': self.score * max(0.0, 1 - age / max(self.cfg.human_hold_seconds, 1e-06)), 'person_detection_age_seconds': age if self.box is not None else None, 'person_track_id': self.identity if self.box is not None else None, 'person_track_hits': self.hits}

class HumanMotion:

    def __init__(self, cfg, detector=None, *, detection_cache=None):
        self.cfg = cfg
        self.tracker = PersonTracker(cfg, detector, detection_cache=detection_cache)
        self.gray = None
        self.state = None
        self.identity = None
        self.last_time = None

    def update(self, rgb, timestamp, *, frame_index=None, detections=None):
        row = self.tracker.update(rgb, timestamp, frame_index=frame_index, detections=detections)
        gray = cv2.GaussianBlur(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (5, 5), 0)
        (h, w) = gray.shape
        valid = row['person_present']
        new_identity = row['person_track_id'] != self.identity
        previous = self.state
        if valid:
            box = np.asarray(row['person_bbox'])
            (x1, y1, x2, y2) = box
            candidate = np.array([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1, 0, 0], np.float32)
            if self.gray is not None and (not new_identity):
                diff = cv2.absdiff(gray, self.gray)
                roi = np.zeros_like(gray)
                (a, b, c, d) = np.rint(box * np.array([w, h, w, h])).astype(int)
                roi[max(b, 0):min(d, h), max(a, 0):min(c, w)] = 255
                values = diff[roi > 0]
                threshold = cv2.threshold(values, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0] if values.size else 255
                motion = np.uint8((diff > max(threshold, 3)) & (roi > 0)) * 255
                motion = cv2.morphologyEx(motion, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
                (contours, _) = cv2.findContours(motion, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                contours = [c for c in contours if cv2.contourArea(c) >= self.cfg.min_motion_area * w * h]
                if contours:
                    (x, y, bw, bh) = cv2.boundingRect(max(contours, key=cv2.contourArea))
                    candidate[:4] = [(x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h]
                elif previous is not None:
                    candidate[:4] = previous[:4]
            state = candidate if previous is None or new_identity else 0.7 * previous + 0.3 * candidate
            state[4] = min(state[2] / max(state[3], 1e-06), 4) / 4
            state[5] = state[2] * state[3]
            velocity = np.zeros(2, np.float32)
            dt = float(timestamp) - self.last_time if self.last_time is not None else 0.0
            velocity_valid = previous is not None and (not new_identity) and (dt > 0)
            if velocity_valid:
                velocity = np.clip((state[:2] - previous[:2]) / dt, -self.cfg.velocity_clip, self.cfg.velocity_clip)
            self.state = state.copy()
        else:
            state = np.zeros(6, np.float32)
            velocity = np.zeros(2, np.float32)
            velocity_valid = False
            self.state = None
        self.gray = gray
        self.identity = row['person_track_id']
        self.last_time = float(timestamp)
        mask = np.full(6, valid, bool)
        if self.cfg.state_source == 'motion8':
            state = np.r_[state, velocity].astype(np.float32)
            mask = np.r_[mask, [velocity_valid] * 2]
        return (state, mask, row)

def detector_checksum(path):
    p = Path(path)
    if not p.is_file():
        return None
    stat = p.stat()
    return _checksum(str(p.resolve()), stat.st_size, stat.st_mtime_ns)

@lru_cache(maxsize=8)
def _checksum(path, size, mtime_ns):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
_DETECTORS = {}
_DETECTORS_LOCK = Lock()

def get_person_detector(cfg):
    key = (cfg.human_backend, str(Path(cfg.human_weights).resolve()), detector_checksum(cfg.human_weights), cfg.human_device, cfg.human_low_score)
    with _DETECTORS_LOCK:
        if key not in _DETECTORS:
            if len(_DETECTORS) >= 2:
                _DETECTORS.clear()
            _DETECTORS[key] = PersonDetector(cfg)
        return _DETECTORS[key]
