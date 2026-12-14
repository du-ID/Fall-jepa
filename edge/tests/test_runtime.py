import math
from pathlib import Path
from threading import Event
import time
import unittest
from unittest.mock import patch

import numpy as np

import edge.runtime as runtime
from edge.runtime import InferenceWorker, Prediction, StreamPredictor, resolve_model_dir


class _Detector:
    def __init__(self, present=True):
        self.present = present

    def __call__(self, rgb):
        return [(np.array([.1, .1, .9, .9], dtype=np.float32), .95)] if self.present else []


class _ClipPredictor:
    def __init__(self):
        self.calls = []

    def clip(self, frames, motion):
        self.calls.append((frames.copy(), motion.copy()))
        return {'clip_context': np.zeros(384, np.float32), 'clip_logit': np.float32(2.),
                'current_probability': np.float32(.8), 'future_probability': np.float32(.9),
                'future_risk_curve': np.linspace(.2, .9, 8, dtype=np.float32),
                'proposal_trajectory': np.zeros((8, 8, 8), np.float32),
                'proposal_probability': np.full(8, .125, np.float32)}


def _fixture_worker(connection, parameters):
    stream = None
    samples = 0
    connection.send((None, True, None))
    try:
        while True:
            request_id, sample = connection.recv()
            if sample.stream != stream:
                stream, samples = sample.stream, 0
            samples += 1
            count = max(0, (samples - 8) // 2 + 1) if samples >= 8 else 0
            value = Prediction(.8 if count else None, .8 if count else None, .9 if count else None,
                               (.9,) * 8 if count else (), count, False, parameters[3], .1,
                               sample.timestamp, {'timestamp': sample.timestamp, 'track_id': 1,
                               'body_box': [.1, .1, .9, .9], 'motion8': [0.] * 8,
                               'latency_ms': .1})
            connection.send((request_id, True, value))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        connection.close()


def _slow_fixture_worker(connection, parameters):
    connection.send((None, True, None))
    try:
        connection.recv()
        time.sleep(2)
    except (EOFError, BrokenPipeError):
        pass
    finally:
        connection.close()


class RuntimeTests(unittest.TestCase):
    def _stream(self, detector=None):
        predictor = _ClipPredictor()
        detector = detector or _Detector()
        model_type = runtime._LiveModel
        with patch.object(runtime, 'resolve_model_dir', return_value=Path('.')):
            with patch.object(runtime, '_person_weights', return_value=Path('fixture-person.pth')):
                with patch.object(runtime, '_LiveModel', side_effect=lambda *args: model_type(
                        *args, predictor=predictor, detector=detector)):
                    stream = StreamPredictor()
        return stream, predictor, detector

    def test_live_uses_only_observed_eight_frame_prefixes(self):
        stream, predictor, _ = self._stream()
        source = [np.full((48, 64, 3), index, np.uint8) for index in range(24)]
        selected = []
        next_grid = 0
        for index, frame in enumerate(source):
            timestamp = index / 12
            if timestamp + 1e-7 >= next_grid / 8:
                selected.append(index)
                next_grid = int((timestamp + 1e-7) * 8) + 1
            before = len(predictor.calls)
            result = stream.push(frame, timestamp)
            if len(predictor.calls) > before:
                frames, motion = predictor.calls[-1]
                self.assertEqual(frames.shape, (8, 3, 224, 224))
                self.assertEqual(motion.shape, (8, 8))
                self.assertEqual(frames[:, 0, 0, 0].tolist(), selected[-8:])
                self.assertLessEqual(int(frames.max()), index)
            if result is not None:
                self.assertFalse(result.temporal_valid)
                self.assertLessEqual(result.timestamp_seconds, timestamp)
        self.assertGreaterEqual(len(predictor.calls), 4)
        self.assertIsNotNone(result.overlay)
        self.assertEqual(len(result.overlay['proposal_trajectory']), 8)

    def test_no_person_never_produces_business_risk_but_runs_model(self):
        stream, predictor, _ = self._stream(_Detector(False))
        frame = np.zeros((48, 64, 3), np.uint8)
        results = [stream.push(frame, index / 8) for index in range(14)]
        self.assertEqual(len(predictor.calls), 4)
        self.assertTrue(all(value.risk is None for value in results))
        self.assertEqual(results[-1].clip_count, 4)
        self.assertIsNone(results[-1].overlay['body_box'])
        self.assertEqual(len(results[-1].future_risk_curve), 8)
        self.assertTrue(math.isfinite(results[-1].current_probability))
        self.assertTrue(math.isfinite(results[-1].future_probability))

    def test_warming_up_missing_identity_and_gap_clear_predictions(self):
        stream, predictor, detector = self._stream()
        frame = np.zeros((48, 64, 3), np.uint8)
        first = stream.push(frame, 0.)
        self.assertIsNone(first.risk)
        self.assertIsNone(first.current_probability)
        previews_before_model = 0
        for index in range(1, 14):
            result = stream.push(frame, index / 8)
            if result.overlay['body_box'] is not None and result.clip_count == 0:
                self.assertEqual(len(result.overlay['track_forecast']), 8)
                self.assertEqual(len(result.overlay['track_origin']), 2)
                previews_before_model += 1
        self.assertGreater(previews_before_model, 0)
        self.assertEqual(len(result.overlay['forecast_origin']), 2)
        self.assertIsNotNone(result.risk)
        self.assertEqual(len(predictor.calls), 4)
        detector.present = False
        for index in range(14, 27):
            result = stream.push(frame, index / 8)
        self.assertIsNone(result.risk)
        self.assertIsNone(result.overlay['body_box'])
        self.assertFalse(result.overlay.get('track_forecast'))
        self.assertFalse(result.overlay.get('proposal_trajectory'))
        self.assertNotIn('forecast_origin', result.overlay)
        reset = stream.push(frame, 10.)
        self.assertEqual(reset.clip_count, 0)
        self.assertIsNone(reset.current_probability)
        self.assertIsNone(reset.risk)
        self.assertFalse(reset.overlay.get('track_forecast'))
        self.assertFalse(reset.overlay.get('proposal_trajectory'))
        stream.clear()
        again = stream.push(frame, 0.)
        self.assertEqual(again.clip_count, 0)

    def test_sampler_drops_extra_frames_and_does_not_fill_a_gap(self):
        sampler = runtime._FrameSampler(8, .25)
        frame = np.zeros((12, 16, 3), np.uint8)
        self.assertEqual(len(sampler.push(frame, 0)), 1)
        self.assertEqual(sampler.push(frame, .01), [])
        self.assertEqual(sampler.push(frame, .01), [])
        sample, = sampler.push(frame, .13)
        self.assertEqual(sample.timestamp, .13)
        old_stream = sample.stream
        changed, = sampler.push(frame, 1.)
        self.assertGreater(changed.stream, old_stream)
        self.assertEqual(changed.timestamp, 1.)
        backwards, = sampler.push(frame, 0.)
        self.assertGreater(backwards.stream, changed.stream)
        with self.assertRaises(ValueError):
            sampler.push(frame, float('nan'))

    def test_model_directory_requires_f42_and_resolves_adjacent_detector(self):
        directory = Path('fixture-model/models')
        expected = {str(directory / 'F42_clip.onnx'), str(directory.parent / 'weights' / 'person_ssdlite320.pth')}
        with patch.object(Path, 'is_file', lambda path: str(path) in expected):
            self.assertEqual(resolve_model_dir(directory), directory.resolve())
        with patch.object(Path, 'is_file', lambda path: path.name in {'B41_clip.onnx', 'B41_head.onnx'}):
            with self.assertRaises(FileNotFoundError):
                resolve_model_dir(directory)

    def test_latest_observation_trend_overrides_reused_forecast(self):
        stream, predictor, _ = self._stream()
        class Observations:
            generation = 0
            def reset(self):
                self.generation += 1
            def observe(self, timestamp, frame):
                row = dict(timestamp=timestamp, observation_time=timestamp,
                           generation=self.generation, track_id=1, body_box=[.1, .1, .9, .9],
                           motion8=np.array([.5, timestamp, .8, .8, .25, .64, 0, 0], np.float32),
                           latency_ms=2., observation_latency_ms=2.,
                           motion_evidence=timestamp,
                           trend_level='' if timestamp == 0 else 'EARLY WARNING',
                           trend_reason='' if timestamp == 0 else 'Sustained upper-body descent')
                inputs = (np.zeros((8, 3, 224, 224), np.uint8), np.zeros((8, 8), np.float32)) if timestamp == 0 else None
                return row, inputs
            def forecast(self, row, inputs):
                return {**row, **predictor.clip(*inputs), 'forecast_origin': row['motion8'][:2]}
        stream._model._engine = Observations()
        frame = np.zeros((48, 64, 3), np.uint8)
        first = stream._model.predict(runtime._Sample(frame, 0., 1))
        second = stream._model.predict(runtime._Sample(frame, .125, 1))
        self.assertEqual(len(predictor.calls), 1)
        self.assertEqual(second.timestamp_seconds, first.timestamp_seconds)
        self.assertEqual(second.overlay['observation_time'], .125)
        self.assertEqual(second.overlay['trend_level'], 'EARLY WARNING')
        self.assertEqual(second.overlay['motion8'][1], .125)
        self.assertEqual(second.overlay['forecast_origin'], [.5, 0.])
        self.assertEqual(second.overlay['motion_evidence'], .125)
        self.assertEqual(second.current_probability, first.current_probability)
        stale_forecast = stream._model.predict(runtime._Sample(frame, 1., 1))
        self.assertIsNone(stale_forecast.risk)
        self.assertEqual(stale_forecast.overlay['observation_time'], 1.)
        self.assertEqual(stale_forecast.overlay['motion_evidence'], 1.)
        self.assertEqual(stale_forecast.overlay['trend_level'], 'EARLY WARNING')
        self.assertIsNone(stale_forecast.overlay['current_probability'])
        self.assertNotIn('forecast_origin', stale_forecast.overlay)

    def test_nonfinite_model_logit_cannot_turn_into_high_risk(self):
        stream, predictor, _ = self._stream()
        original = predictor.clip
        def invalid(*inputs):
            return {**original(*inputs), 'clip_logit': np.float32('nan')}
        predictor.clip = invalid
        frame = np.zeros((48, 64, 3), np.uint8)
        for index in range(7):
            stream.push(frame, index / 8)
        with self.assertRaisesRegex(ValueError, 'nonfinite'):
            stream.push(frame, 7 / 8)

    def test_invalid_forecasts_fail_even_without_a_confirmed_person(self):
        cases = (
            {'clip_logit': np.float32('nan')},
            {'future_risk_curve': np.zeros(7, np.float32)},
            {'proposal_trajectory': np.full((8, 8, 8), np.nan, np.float32)},
            {'proposal_probability': np.zeros(8, np.float32)},
        )
        frame = np.zeros((48, 64, 3), np.uint8)
        for changes in cases:
            with self.subTest(outputs=tuple(changes)):
                stream, predictor, _ = self._stream(_Detector(False))
                original = predictor.clip
                predictor.clip = lambda *inputs: {**original(*inputs), **changes}
                for index in range(7):
                    stream.push(frame, index / 8)
                with self.assertRaisesRegex(ValueError, 'invalid forecast'):
                    stream.push(frame, 7 / 8)

    def test_terminated_child_is_replaced_and_stream_ids_reset(self):
        with patch.object(runtime, 'resolve_model_dir', return_value=Path('.')):
            worker = InferenceWorker(startup_timeout=10)
        frame = np.zeros((24, 32, 3), np.uint8)
        try:
            with patch.object(runtime, '_worker_main', _fixture_worker):
                worker.start()
                first_pid = worker._process.pid
                for index in range(8):
                    result = worker.push(frame, index / 8)
                self.assertEqual(result.clip_count, 1)
                self.assertIsNotNone(result.risk)
                worker._process.terminate()
                worker._process.join(3)
                worker.reset()
                first = worker.push(frame, 0.)
                self.assertIsNone(first.risk)
                for index in range(1, 8):
                    result = worker.push(frame, index / 8)
                self.assertEqual(result.clip_count, 1)
                self.assertNotEqual(worker._process.pid, first_pid)
        finally:
            worker.close()
        self.assertIsNone(worker._process)
        self.assertIsNone(worker._connection)

    def test_timeout_closes_child_and_bad_response_id_is_rejected(self):
        with patch.object(runtime, 'resolve_model_dir', return_value=Path('.')):
            worker = InferenceWorker(startup_timeout=10, inference_timeout=.02)
        frame = np.zeros((24, 32, 3), np.uint8)
        with patch.object(runtime, '_worker_main', _slow_fixture_worker):
            with self.assertRaisesRegex(RuntimeError, '推理子进程失败'):
                worker.push(frame, 0.)
        self.assertIsNone(worker._process)
        self.assertIsNone(worker._connection)
        class WrongReply:
            def poll(self, timeout):
                return True
            def recv(self):
                return (123, True, None)
        worker._connection = WrongReply()
        try:
            with self.assertRaisesRegex(RuntimeError, '编号不匹配'):
                worker._receive(.1, 124)
            stopped = Event()
            stopped.set()
            with self.assertRaisesRegex(InterruptedError, '已取消'):
                worker._receive(10, cancel_event=stopped)
        finally:
            worker._connection = None


if __name__ == '__main__':
    unittest.main()
