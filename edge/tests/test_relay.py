from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import requests

from edge.config import Settings
from edge.relay import RelayPublisher
from edge.store import EventStore


class RelayTests(unittest.TestCase):
    def test_relay_configuration_is_opt_in_and_validates_before_saving(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            path = Path(directory)
            settings = Settings(path)
            self.assertEqual(settings.relay.url, "")
            with self.assertRaisesRegex(ValueError, "中继根地址"):
                settings.set_relay("http://user@localhost:8766", "my-key")
            with self.assertRaisesRegex(ValueError, "接入密钥"):
                settings.set_relay("http://localhost:8766", "")
            active = settings.set_relay(" http://localhost:8766/ ", "my-key")
            self.assertEqual(active.url, "http://localhost:8766")
            self.assertEqual(Settings(path).relay, active)
            disabled = settings.set_relay("", "my-key")
            self.assertEqual(disabled.token, "")

    def test_metadata_and_clip_retry_independently_after_disconnect(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root = Path(directory)
            settings = Settings(root)
            config = settings.set_relay("http://localhost:8766", "my-key")
            device_id = settings.values["device_id"]
            store = EventStore(root / "edge.sqlite3")
            event = {"event_id": str(uuid4()), "created_at": 12345}
            event_id = event["event_id"]
            store.record_event({"message_id": str(uuid4()), "payload": event})
            publisher = RelayPublisher(settings, device_id, store, None, None, None, None)
            calls = []

            def consume(_session, _config, route, **kwargs):
                if "payload" in kwargs:
                    calls.append((route, kwargs["payload"]))
                else:
                    calls.append((route, kwargs["data"].read()))

            with patch.object(publisher, "_post", side_effect=requests.ConnectionError):
                with self.assertRaises(requests.ConnectionError):
                    publisher._send_pending(None, config)
            with patch.object(publisher, "_post", side_effect=consume):
                publisher._send_pending(None, config)
            self.assertEqual(calls, [("/api/edge/events", {**event, "clip_status": "recording", "device_id": device_id})])

            clip = root / "clip.mp4"
            clip.write_bytes(b"recording bytes")
            store.set_clip(event_id, "partial", clip)
            with patch.object(publisher, "_post", side_effect=[b"", requests.ConnectionError]):
                with self.assertRaises(requests.ConnectionError):
                    publisher._send_pending(None, config)

            restarted = RelayPublisher(settings, device_id, EventStore(store.path), None, None, None, None)
            with patch.object(restarted, "_post", side_effect=consume):
                restarted._send_pending(None, config)
                restarted._send_pending(None, config)
            self.assertEqual(calls[1:], [(f"/api/edge/events/{event_id}/clip", b"recording bytes")])
            self.assertEqual(store.pending_count(), 1)


if __name__ == "__main__":
    unittest.main()
