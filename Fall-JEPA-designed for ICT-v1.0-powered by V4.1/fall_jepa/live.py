from collections import Counter, deque
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import perf_counter, sleep

import cv2
import numpy as np

from .human import HumanMotion, get_person_detector
from .overlay import OverlayPolicy, draw_overlay
from .warning import DescentWarning

OBSERVATION_FIELDS = ('body_box', 'observation_time', 'observation_latency_ms', 'trend_level',
                      'trend_reason', 'descent_rate', 'relative_drop', 'motion_evidence',
                      'track_forecast', 'track_origin')


class RollingForecast:
    def __init__(self, cfg, predictor, detector=None, *, stride=2):
        self.cfg = cfg
        self.stride = stride
        self.predictor = predictor
        self.detector = detector if detector is not None else get_person_detector(cfg)
        self.reset()

    def reset(self):
        self.motion = HumanMotion(self.cfg, self.detector)
        self.images = deque(maxlen=8)
        self.states = deque(maxlen=8)
        self.track_centers = deque(maxlen=4)
        self.trend = DescentWarning()
        self.identity = None
        self.previous_time = None
        self.shape = None
        self.samples = 0
        self.generation = getattr(self, 'generation', 0) + 1

    def _track_estimate(self, timestamp, person):
        bbox = person['person_bbox']
        if bbox is None:
            self.track_centers.clear()
            return (), ()
        center = (np.asarray(bbox[:2]) + bbox[2:]) * .5
        self.track_centers.append((timestamp, center))
        if not person['person_present']:
            return (), ()
        first_time, first_center = self.track_centers[0]
        elapsed = timestamp - first_time
        velocity = (center - first_center) / elapsed if elapsed > 0 else np.zeros(2)
        offsets = np.arange(1, self.cfg.future_frames + 1) / self.cfg.sample_fps
        points = np.clip(center + offsets[:, None] * velocity, 0., 1.)
        return tuple(map(float, center)), tuple(map(tuple, points.tolist()))

    def observe(self, timestamp, frame):
        start = perf_counter()
        if self.previous_time is not None and (timestamp <= self.previous_time
                or timestamp - self.previous_time > 2.5 / 8 or frame.shape != self.shape):
            self.reset()
        self.previous_time, self.shape = timestamp, frame.shape
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        motion, _, person = self.motion.update(rgb, timestamp)
        if person['person_track_id'] != self.identity:
            self.identity = person['person_track_id']
            self.track_centers.clear()
            self.states.clear()
            self.states.extend(np.zeros_like(motion) for _ in self.images)
        resized = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA)
        self.images.append(resized.transpose(2, 0, 1))
        self.states.append(motion)
        self.samples += 1
        evidence = self.trend.update(rgb, timestamp, person)
        track_origin, track_forecast = self._track_estimate(timestamp, person)
        observe_ms = (perf_counter() - start) * 1000
        row = {**evidence, 'observation_latency_ms': observe_ms, 'timestamp': timestamp, 'generation': self.generation,
               'track_id': self.identity, 'motion8': motion,
               'body_box': person['person_bbox'] if person['person_present'] else None,
               'track_origin': track_origin, 'track_forecast': track_forecast,
               'latency_ms': observe_ms}
        if self.samples >= 8 and (self.samples - 8) % self.stride == 0:
            return row, (np.stack(self.images), np.stack(self.states))
        return row, None

    def forecast(self, row, inputs):
        begin = perf_counter()
        out = self.predictor.clip(*inputs)
        origin = tuple(map(float, inputs[1][-1, :2])) if row['body_box'] is not None else None
        return {**row, **out, 'forecast_origin': origin, 'latency_ms': row['latency_ms'] + (perf_counter() - begin) * 1000}


class LatestWorker:
    def __init__(self, fn):
        self.fn = fn
        self.pending = Queue(maxsize=1)
        self.latest = None
        self.error = None
        self.dropped = 0
        self.thread = Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, item):
        try:
            self.pending.put_nowait(item)
        except Full:
            try:
                self.pending.get_nowait()
                self.dropped += 1
            except Empty:
                pass
            self.pending.put_nowait(item)

    def _run(self):
        try:
            while True:
                item = self.pending.get()
                if item is None:
                    return
                self.latest = self.fn(*item)
        except Exception as exc:
            self.error = exc

    def check(self):
        if self.error is not None:
            raise self.error

    def close(self):
        self.submit(None)
        self.thread.join()
        self.check()


def _live_frames(capture, stop, counter, display):
    latest = deque(maxlen=1)
    origin = perf_counter()
    finished = Event()

    def read():
        try:
            while not stop.is_set():
                ok, frame = capture.read()
                if not ok:
                    break
                counter['captured'] += 1
                latest.append((perf_counter() - origin, frame))
        finally:
            finished.set()

    last_frame = 0.
    thread = Thread(target=read, daemon=True)
    thread.start()
    try:
        while not finished.is_set() or latest:
            if latest:
                last_frame, image = latest.pop()
                yield last_frame, image
            else:
                if display and cv2.waitKey(1) & 255 in (27, ord('q')):
                    return
                if display and counter['captured'] and perf_counter() - origin - last_frame > .75:
                    yield perf_counter() - origin, None
                    sleep(.05)
                else:
                    sleep(.002)
    finally:
        stop.set()
        thread.join(timeout=1)


def _file_frames(capture, fps, realtime, counter):
    origin = perf_counter()
    index = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        timestamp = index / fps
        if realtime:
            delay = origin + timestamp - perf_counter()
            if delay > 0:
                sleep(delay)
        counter['captured'] += 1
        yield timestamp, frame
        index += 1


def run_demo(source, cfg, predictor, *, display=True, output=None, realtime=True,
             threshold=.5, max_frames=0, trace=None):
    camera = isinstance(source, int) or str(source).lower().startswith(('rtsp://', 'rtsps://', 'http://', 'https://'))
    realtime = camera or realtime
    engine = RollingForecast(cfg, predictor, stride=1)
    if camera and isinstance(source, str):
        capture = cv2.VideoCapture(source, cv2.CAP_FFMPEG, [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 4000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000])
    else:
        capture = cv2.VideoCapture(source if camera else str(source))
    if not capture.isOpened():
        capture.release()
        raise RuntimeError('视频源无法打开')
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    if not np.isfinite(fps) or fps <= 0:
        if not camera:
            capture.release()
            raise ValueError('视频缺少有效帧率')
        fps = 25.
    if not camera and fps < 8:
        capture.release()
        raise ValueError('实时预警需要至少 8 fps 的视频源')
    if camera:
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    policy = OverlayPolicy(fall_threshold=threshold)
    stops = Event()
    counts = Counter()
    writer = log = None
    observations = predictions = None
    first_visible = {}
    source_times = deque(maxlen=1000)
    latencies = deque(maxlen=1000)
    latest = prediction = last_forecast = None
    next_sample = 0
    title = 'Fall-JEPA ICT | F42'
    try:
        if trace:
            import json
            trace.parent.mkdir(parents=True, exist_ok=True)
            log = trace.open('w', encoding='utf-8')
        if display:
            cv2.namedWindow(title, cv2.WINDOW_NORMAL)
        if realtime:
            predictions = LatestWorker(engine.forecast)

            def observe(timestamp, frame):
                row, inputs = engine.observe(timestamp, frame)
                if inputs:
                    predictions.submit((row, inputs))
                return row

            observations = LatestWorker(observe)
        frames = _live_frames(capture, stops, counts, display) if camera else _file_frames(capture, fps, realtime, counts)
        last_image = None
        for timestamp, frame in frames:
            if frame is None:
                if last_image is not None:
                    delayed = policy.update(None, timestamp)
                    cv2.imshow(title, draw_overlay(last_image, delayed, now=timestamp))
                continue
            last_image = frame
            sample_due = timestamp >= next_sample / 8 if camera else counts['captured'] - 1 >= round(next_sample * fps / 8)
            if sample_due:
                next_sample = int(timestamp * 8) + 1 if camera else next_sample + 1
                if realtime:
                    observations.submit((timestamp, frame))
                else:
                    latest, inputs = engine.observe(timestamp, frame)
                    if inputs:
                        prediction = engine.forecast(latest, inputs)
            if realtime:
                observations.check()
                predictions.check()
                latest, prediction = observations.latest, predictions.latest
            if prediction is not None and prediction is not last_forecast:
                last_forecast = prediction
                latencies.append(prediction['latency_ms'])
                counts['predictions'] += 1
            aligned = (latest is not None and prediction is not None
                       and prediction['generation'] == latest['generation']
                       and prediction['track_id'] == latest['track_id']
                       and latest['body_box'] is not None and prediction['body_box'] is not None)
            if aligned:
                result = {**prediction, **{key: latest[key] for key in OBSERVATION_FIELDS}}
            else:
                result = latest
            state = policy.update(result, timestamp, warming_up=latest is None)
            if aligned and state.prediction_visible:
                source_times.append(state.result_age_ms)
            if state.body_box is not None:
                counts['tracked_frames'] += 1
            if state.status in ('PRE-WARNING', 'EARLY WARNING', 'FALL DETECTED'):
                first_visible.setdefault(state.status, round(timestamp, 3))
            if log:
                log.write(json.dumps({'time': timestamp, **state.to_dict()}, ensure_ascii=False) + '\n')
            if display or output:
                annotated = draw_overlay(frame, state, now=timestamp)
                if output:
                    if writer is None:
                        output.parent.mkdir(parents=True, exist_ok=True)
                        writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*'mp4v'),
                                                 fps, (frame.shape[1], frame.shape[0]))
                        if not writer.isOpened():
                            raise RuntimeError(f'无法创建输出视频 {output}')
                    writer.write(annotated)
                if display:
                    cv2.imshow(title, annotated)
                    if cv2.waitKey(1) & 255 in (27, ord('q')) or cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
                        break
            counts['frames'] += 1
            if max_frames and counts['frames'] >= max_frames:
                break
        if not counts['captured']:
            raise RuntimeError('视频源没有可解码的画面')
    finally:
        stops.set()
        if writer is not None:
            writer.release()
        if log:
            log.close()
        if display:
            cv2.destroyAllWindows()
        if camera and 'frames' in locals():
            frames.close()
        capture.release()
        if observations is not None:
            try:
                observations.close()
            finally:
                predictions.close()
    return {'mode': 'live_clip', 'model_version': 'F42_COMBO_LAST', **counts,
            'first_visible_s': first_visible,
            'prediction_ms_p50': round(float(np.median(latencies)), 1) if latencies else None,
            'visible_result_age_ms_p95': round(float(np.percentile(source_times, 95)), 1) if source_times else None,
            'dropped_samples': observations.dropped if observations else 0,
            'dropped_predictions': predictions.dropped if predictions else 0}
