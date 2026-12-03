"""MJPEG 供流按 camera_id 分通道的单元测试。"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live_server


class LiveCameraChannelTest(unittest.TestCase):
    def setUp(self):
        self.server = live_server._LiveServer(("127.0.0.1", 0), live_server._LiveHandler)
        self.server.streams = {}
        self.server.streams_lock = threading.Lock()
        self.payload = {"w": 320, "h": 180, "fps": 8, "q": 70}

    def tearDown(self):
        self.server.server_close()

    def test_stream_isolated_per_camera(self):
        a1 = self.server.stream_for(self.payload, "dev", "sid", "cam-1")
        a1b = self.server.stream_for(self.payload, "dev", "sid", "cam-1")
        a2 = self.server.stream_for(self.payload, "dev", "sid", "cam-2")
        default = self.server.stream_for(self.payload, "dev", "sid")
        self.assertIs(a1, a1b)
        self.assertIsNot(a1, a2)
        self.assertEqual(a1.camera_id, "cam-1")
        self.assertEqual(a2.camera_id, "cam-2")
        self.assertEqual(default.camera_id, "")
        self.assertEqual(len(self.server.streams), 3)

    def test_record_path_includes_camera(self):
        s = self.server.stream_for(self.payload, "dev", "sid", "cam-1")
        self.assertTrue(s._record_path().endswith("sid__cam-1.mjpg"))
        d = self.server.stream_for(self.payload, "dev", "sid")
        self.assertTrue(d._record_path().endswith("sid.mjpg"))

    def test_frame_differs_by_camera(self):
        f1 = live_server._render_frame("dev", "sid", 100.0, 320, 180, 8, 70, "cam-1")
        f2 = live_server._render_frame("dev", "sid", 100.0, 320, 180, 8, 70, "cam-2")
        self.assertTrue(f1.startswith(b"\xff\xd8"))
        self.assertTrue(f2.startswith(b"\xff\xd8"))
        self.assertNotEqual(f1, f2)


if __name__ == "__main__":
    unittest.main()