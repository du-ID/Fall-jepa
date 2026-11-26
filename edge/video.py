from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from queue import Full, Queue
from threading import Event, Lock, Thread

import cv2
import numpy as np

from .config import SourceConfig


@dataclass(frozen=True)
class Frame:
    frame: np.ndarray
    captured_at: int
    fps: float
    source_id: str
    sequence_id: int
    source_seconds: float


class VideoSource:
    def __init__(self, config: SourceConfig, source_id: str):
        self.config = config
        self.source_id = source_id

    def open(self):
        if self.config.type == "rtsp":
            return cv2.VideoCapture(self.config.value, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 3000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000,
            ])
        if self.config.type == "webcam":
            return cv2.VideoCapture(int(self.config.value or "0"), cv2.CAP_MSMF)
        return cv2.VideoCapture(str(Path(self.config.value)))

    def run(self, stop: Event, publish, set_status):
        sequence = 0
        retry_seconds = 1
        is_file = self.config.type == "file"
        while not stop.is_set():
            set_status("connecting")
            try:
                capture = self.open()
            except (ValueError, cv2.error):
                set_status("invalid_source")
                return
            try:
                if capture.isOpened():
                    fps = capture.get(cv2.CAP_PROP_FPS)
                    if not math.isfinite(fps) or not 1 <= fps <= 240:
                        fps = 30.0
                    start = time.monotonic()
                    wall_at_start = time.time()
                    previous_time = -1.0
                    first = True
                    while not stop.is_set():
                        ok, image = capture.read()
                        if not ok or image is None:
                            break
                        if is_file:
                            position = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
                            if not math.isfinite(position) or position <= previous_time:
                                position = max(sequence / fps, previous_time + 1 / fps)
                            previous_time = position
                            if stop.wait(max(0.0, start + position - time.monotonic())):
                                break
                            captured_at = round((wall_at_start + position) * 1000)
                        else:
                            position = time.monotonic()
                            captured_at = time.time_ns() // 1_000_000
                        if first:
                            set_status("streaming")
                            first = False
                        retry_seconds = 1
                        publish(Frame(image, captured_at, fps, self.source_id, sequence, position))
                        sequence += 1
                    if is_file:
                        if not stop.is_set():
                            set_status("eof" if sequence else "source_error")
                        return
                elif is_file:
                    set_status("source_error")
                    return
            finally:
                capture.release()
            if stop.is_set():
                return
            set_status("reconnecting")
            stop.wait(retry_seconds)
            retry_seconds = min(15, retry_seconds * 2)


class EventRecorder:
    """Keep a short compressed ring and write only event windows."""

    FPS = 8.0
    PRE_SECONDS = 5
    POST_SECONDS = 10
    RING_SECONDS = 20

    def __init__(self, directory, on_saved, on_error):
        self.directory = directory
        self.on_saved = on_saved
        self.on_error = on_error
        self.ring = deque()
        self.recordings = {}
        self.lock = Lock()
        self.jobs = Queue(maxsize=16)
        self.last = None
        self.encoding = Thread(target=self._encode_loop, name="edge-event-encoder", daemon=True)
        self.encoding.start()

    def push(self, item: Frame):
        now = item.source_seconds
        with self.lock:
            if self.last is not None and now - self.last < 1 / self.FPS - .001:
                return
            self.last = now
        height, width = item.frame.shape[:2]
        scale = min(1.0, 960 / width, 540 / height)
        resized = cv2.resize(item.frame, (max(2, int(width * scale) // 2 * 2),
                                          max(2, int(height * scale) // 2 * 2)),
                             interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            return
        sample = (now, encoded.tobytes())
        with self.lock:
            self.ring.append(sample)
            while self.ring and self.ring[0][0] < now - self.RING_SECONDS:
                self.ring.popleft()
            for event_id, (end, frames) in list(self.recordings.items()):
                if now <= end:
                    frames.append(sample)
                if now >= end:
                    del self.recordings[event_id]
                    start = end - self.POST_SECONDS - self.PRE_SECONDS
                    status = "saved" if frames and frames[0][0] <= start + .3 else "partial"
                    self._enqueue(event_id, status, frames)

    def trigger(self, event_id, at):
        with self.lock:
            start, end = at - self.PRE_SECONDS, at + self.POST_SECONDS
            framed = [(when, data) for when, data in self.ring if start <= when <= end]
            if self.ring and self.ring[-1][0] >= end:
                status = "saved" if framed and framed[0][0] <= start + .3 else "partial"
                self._enqueue(event_id, status, framed)
            else:
                self.recordings[event_id] = (end, framed)

    def end_source(self):
        with self.lock:
            for event_id, (_, frames) in self.recordings.items():
                self._enqueue(event_id, "partial", frames)
            self.recordings.clear()
            self.ring.clear()
            self.last = None

    def close(self):
        self.end_source()
        self.jobs.put(None)
        self.encoding.join()

    def _enqueue(self, event_id, status, frames):
        try:
            self.jobs.put_nowait((event_id, status, frames))
        except Full:
            self.on_error(event_id, "事件录像队列已满")

    def _encode_loop(self):
        while True:
            job = self.jobs.get()
            if job is None:
                return
            event_id, status, frames = job
            try:
                path = self._encode(event_id, frames)
            except (OSError, ValueError, cv2.error):
                self.on_error(event_id, "无法写入事件录像，请检查磁盘空间和编码器")
            else:
                self.on_saved(event_id, status, path)

    def _encode(self, event_id, frames):
        if not frames:
            raise ValueError("No frames")
        self.directory.mkdir(parents=True, exist_ok=True)
        destination = self.directory / f"{event_id}.mp4"
        working = self.directory / f".{event_id}.partial.mp4"
        decode = lambda data: cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        initial = decode(frames[0][1])
        if initial is None:
            raise ValueError("Invalid first frame")
        height, width = initial.shape[:2]
        writer = cv2.VideoWriter(str(working), cv2.VideoWriter_fourcc(*"mp4v"), self.FPS, (width, height))
        try:
            try:
                if not writer.isOpened():
                    raise OSError("VideoWriter could not open output")
                frame_index = 0
                start = frames[0][0]
                for index in range(round((frames[-1][0] - start) * self.FPS) + 1):
                    at = start + index / self.FPS
                    while frame_index + 1 < len(frames) and frames[frame_index + 1][0] <= at + 0.001:
                        frame_index += 1
                    image = decode(frames[frame_index][1])
                    if image is not None:
                        writer.write(cv2.resize(image, (width, height)) if image.shape[:2] != (height, width) else image)
            finally:
                writer.release()
            check = cv2.VideoCapture(str(working))
            try:
                verified, _ = check.read()
                if not verified:
                    raise OSError("Recording did not decode")
            finally:
                check.release()
            working.replace(destination)
        finally:
            working.unlink(missing_ok=True)
        return destination
