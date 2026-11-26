"""Publish Edge telemetry, live frames and recorded incidents to a configured relay."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
from threading import Event, Thread
import time

import cv2
from jsonschema import ValidationError
import requests


LOG = logging.getLogger(__name__)


class RelayError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Relay HTTP {status}")


class RelayPublisher:
    def __init__(self, settings, device, store, heartbeat, latest_frame, run_command, on_status):
        self.settings = settings
        self.device = device
        self.store = store
        self.heartbeat = heartbeat
        self.latest_frame = latest_frame
        self.run_command = run_command
        self.on_status = on_status
        self.stop = Event()
        self.events_changed = Event()
        self.workers = []

    @staticmethod
    def _post(session, config, route, *, headers=None, data=None, payload=None, read_timeout=3):
        headers = {**(headers or {}), "Authorization": f"Bearer {config.token}"}
        with session.post(config.url + route, headers=headers, json=payload, data=data,
                          timeout=(2, read_timeout), allow_redirects=False) as reply:
            if not 200 <= reply.status_code < 300:
                raise RelayError(reply.status_code)
            return reply.content

    def start(self):
        for run in (self._heartbeats, self._frames, self._events):
            thread = Thread(target=self._worker, args=(run,), name=f"edge-relay{run.__name__}", daemon=True)
            thread.start()
            self.workers.append(thread)

    @staticmethod
    def _worker(run):
        with requests.Session() as session:
            # Local IP addresses may otherwise be routed through a system proxy.
            session.trust_env = False
            run(session)

    def wake(self):
        self.events_changed.set()

    def flush(self, seconds):
        config = self.settings.relay
        if not config.url or not self.workers:
            return
        deadline = time.monotonic() + seconds
        self.wake()
        while time.monotonic() < deadline:
            if not (self.store.pending_relay_events(config.url, 1)
                    or self.store.pending_relay_clips(config.url, 1)):
                return
            time.sleep(.1)

    def close(self):
        self.stop.set()
        self.wake()
        for thread in self.workers:
            thread.join(.5)

    def _heartbeats(self, session):
        while not self.stop.is_set():
            config = self.settings.relay
            status = "disabled"
            if config.url:
                try:
                    reply = self._post(session, config, "/api/edge/heartbeat", payload=self.heartbeat())
                    status = "connected"
                    self._commands(session, config, reply)
                except RelayError as error:
                    status = "unauthorized" if error.status in {401, 403} else "rejected"
                except (requests.RequestException, OSError):
                    status = "unreachable"
            if not self.stop.is_set() and self.settings.relay == config:
                self.on_status(status)
            self.stop.wait(1)

    def _commands(self, session, config, reply):
        if not reply:
            return
        try:
            response = json.loads(reply)
            commands = response.get("data", {}).get("commands", [])
        except (ValueError, AttributeError):
            LOG.warning("Invalid relay heartbeat response")
            return
        if not isinstance(commands, list):
            LOG.warning("Relay commands must be an array")
            return
        for command in commands[:20]:
            if self.stop.is_set() or self.settings.relay != config:
                return
            try:
                result = self.run_command(command)
            except (ValueError, TypeError, KeyError, ValidationError, sqlite3.Error) as error:
                LOG.warning("Could not process relay command (%s)", type(error).__name__)
                continue
            if result is None:
                return
            payload = {key: result[key] for key in ("device_id", "status", "message") if key in result}
            try:
                self._post(session, config, f"/api/edge/commands/{result['command_id']}/result", payload=payload)
            except (RelayError, requests.RequestException, OSError):
                # The relay offers unacknowledged commands on the next heartbeat.
                LOG.warning("Relay command result pending for %s", result["command_id"])
                return

    def _frames(self, session):
        last_frame = None
        last_config = None
        while not self.stop.is_set():
            config = self.settings.relay
            if config != last_config:
                last_frame, last_config = None, config
            item = self.latest_frame() if config.url else None
            delay = .16 if config.url else .5
            if item is not None and item is not last_frame:
                try:
                    image = item.frame
                    height, width = image.shape[:2]
                    scale = min(1.0, 960 / width, 540 / height)
                    if scale < 1:
                        image = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                                           interpolation=cv2.INTER_AREA)
                    ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 76])
                    if ok:
                        headers = {"Content-Type": "image/jpeg", "X-Device-Id": self.device,
                                   "X-Camera-Id": item.source_id, "X-Captured-At": str(item.captured_at)}
                        self._post(session, config, "/api/edge/frame", headers=headers, data=jpeg.tobytes())
                        last_frame = item
                except (RelayError, requests.RequestException, OSError, cv2.error):
                    delay = 1
            self.stop.wait(delay)

    def _events(self, session):
        last_error = None
        while not self.stop.is_set():
            config = self.settings.relay
            if config.url:
                try:
                    self._send_pending(session, config)
                    last_error = None
                except (RelayError, requests.RequestException, OSError, sqlite3.Error) as error:
                    if type(error) is not last_error:
                        last_error = type(error)
                        LOG.warning("Relay event delivery pending (%s)", last_error.__name__)
            self.events_changed.wait(1)
            self.events_changed.clear()

    def _send_pending(self, session, config):
        for item in self.store.pending_relay_events(config.url):
            if self.stop.is_set() or self.settings.relay != config:
                return
            self._post(session, config, "/api/edge/events", payload={**item, "device_id": self.device})
            self.store.acknowledge_relay_event(config.url, item["event_id"], item["clip_status"])
        for item in self.store.pending_relay_clips(config.url):
            if self.stop.is_set() or self.settings.relay != config:
                return
            event_id = item["event_id"]
            path = Path(item["clip_path"])
            try:
                source = path.open("rb")
            except FileNotFoundError:
                LOG.warning("Local recording no longer exists for %s", event_id)
                self.store.set_clip(event_id, "failed")
                continue
            with source:
                headers = {"Content-Type": "video/mp4", "X-Device-Id": self.device}
                self._post(session, config, f"/api/edge/events/{event_id}/clip", headers=headers,
                           data=source, read_timeout=20)
            self.store.acknowledge_relay_clip(config.url, event_id)
