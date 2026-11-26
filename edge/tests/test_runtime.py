import unittest
import time

import cv2
import numpy as np

from edge.runtime import InferenceWorker, StreamPredictor, resolve_model_dir
from edge.vision import VisionWorker, _BoxTracker
from fall_jepa.inference import EdgePredictor
from fall_jepa.video_io import estimate_motion_states_iter


class RuntimeTests(unittest.TestCase):
    def test_stream_matches_algorithm_on_a_causal_prefix(self):
        generator = np.random.default_rng(42)
        directory = resolve_model_dir()
        stream, reference = StreamPredictor(directory), EdgePredictor(directory)
        for fps, frame_count in ((8, 14), (12, 21)):
            with self.subTest(fps=fps):
                stream.reset()
                source = generator.integers(0, 256, (frame_count, 72, 96, 3), dtype=np.uint8)
                emitted = []
                for index, frame in enumerate(source):
                    result = stream.push(frame, index / fps)
                    if result is not None:
                        emitted.append(result)

                self.assertEqual([result.clip_count for result in emitted], [1, 2, 3, 4])
                self.assertEqual([result.temporal_valid for result in emitted], [False, False, False, True])
                rgb = np.array([cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) for frame in source])
                resized = np.array([cv2.resize(frame, (224, 224), interpolation=cv2.INTER_AREA).transpose(2, 0, 1) for frame in rgb])
                starts = np.arange(4) * round(.25 * fps)
                indices = [np.rint(start + np.arange(8) * fps / 8).astype(int) for start in starts]
                expected = reference.predict(
                    frames=resized[indices],
                    history_motion=[estimate_motion_states_iter(rgb[clip_indices]) for clip_indices in indices],
                    clip_time=starts / fps,
                    video_duration=frame_count / fps,
                )
                prediction = emitted[-1]
                for key in ("risk", "current_probability", "future_probability"):
                    self.assertAlmostEqual(getattr(prediction, key), expected[key], places=6, msg=key)
                self.assertEqual(len(prediction.future_risk_curve), 8)
                self.assertEqual(prediction.timestamp_seconds, (frame_count - 1) / fps)
                self.assertIsNone(stream.push(source[0], 0.0))
                first_end = int(np.ceil(7 * fps / 8))
                for index, frame in enumerate(source[1:first_end + 1], 1):
                    prediction = stream.push(frame, index / fps)
                self.assertEqual(prediction.clip_count, 1)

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
