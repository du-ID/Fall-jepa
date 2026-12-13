import unittest
import time

import numpy as np

from edge.runtime import InferenceWorker, StreamPredictor, resolve_model_dir
from edge.vision import VisionWorker, _BoxTracker


class RuntimeTests(unittest.TestCase):
    def test_stream_emits_causal_clips(self):
        generator = np.random.default_rng(42)
        directory = resolve_model_dir()
        for fps, frame_count in ((8, 14), (12, 21)):
            with self.subTest(fps=fps):
                stream = StreamPredictor(directory)
                source = generator.integers(0, 256, (frame_count, 72, 96, 3), dtype=np.uint8)
                emitted = [r for r in (stream.push(f, i / fps) for i, f in enumerate(source)) if r is not None]

                self.assertEqual([r.clip_count for r in emitted], [1, 2, 3, 4])
                self.assertEqual([r.temporal_valid for r in emitted], [False, False, False, True])
                prediction = emitted[-1]
                for value in (prediction.risk, prediction.current_probability, prediction.future_probability):
                    self.assertGreaterEqual(value, 0)
                    self.assertLessEqual(value, 1)
                self.assertEqual(len(prediction.future_risk_curve), 8)
                self.assertEqual(prediction.timestamp_seconds, (frame_count - 1) / fps)
                self.assertIsNone(stream.push(source[0], 0.0))

    def test_terminated_child_is_replaced_and_stream_resets(self):
        worker = InferenceWorker()
        frame = np.zeros((96, 128, 3), dtype=np.uint8)
        try:
            worker.start()
            first_pid = worker._process.pid
            for index in range(8):
                result = worker.push(frame, index / 8)
            self.assertEqual(result.clip_count, 1)
            worker._process.terminate()
            worker._process.join(3)
            worker.reset()
            for index in range(8):
                result = worker.push(frame, index / 8)
            self.assertEqual(result.clip_count, 1)
            self.assertGreaterEqual(result.risk, 0)
            self.assertLessEqual(result.risk, 1)
            self.assertNotEqual(worker._process.pid, first_pid)
        finally:
            worker.close()

    def test_vision_preview_worker_and_box_identity(self):
        tracker = _BoxTracker(expires_after=3)
        first, = tracker.update(0, [((.1, .1, .4, .6), .5)])
        moved, = tracker.update(1, [((.12, .1, .42, .6), .6)])
        expired, = tracker.update(5, [((.12, .1, .42, .6), .6)])
        self.assertEqual(first.track_id, moved.track_id)
        self.assertNotEqual(moved.track_id, expired.track_id)

        vision = VisionWorker()
        try:
            frame = np.zeros((360, 640, 3), dtype=np.uint8)
            vision.push(frame, 0)
            vision.push(frame, .5)
            deadline = time.monotonic() + 3
            while vision.latest is None and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertIsNotNone(vision.latest)
            self.assertEqual(vision.latest.timestamp_seconds, 0)
            self.assertEqual(vision.latest.tracks, ())
            self.assertIsNone(vision.latest.error)
            vision.reset()
            self.assertIsNone(vision.latest)
        finally:
            vision.close()


if __name__ == "__main__":
    unittest.main()
