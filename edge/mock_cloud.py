"""Local MQTT contract consumer for independent Edge integration testing."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import logging
from queue import Queue
from threading import Event
from uuid import UUID, uuid4

from jsonschema import ValidationError
import paho.mqtt.client as mqtt

from .cloud import INBOUND, _encode, decode_message, envelope, topic_for


class MockCloud:
    """Consume actual device traffic and optionally issue one PING per node."""

    def __init__(self, host: str, port: int, device_id: str | None = None, ping: bool = False) -> None:
        self.host = host
        self.port = port
        self.device_id = device_id
        self.ping = ping
        self.ready = Event()
        self.records: Queue[dict] = Queue()
        self.counts: Counter[str] = Counter()
        self.message_ids: set[str] = set()
        self.event_ids: set[str] = set()
        self.pinged: set[str] = set()
        self.errors = 0
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mock-cloud-{uuid4()}")
        self._client.on_connect = self._on_connect
        self._client.on_subscribe = self._on_subscribe
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=5)

    def start(self) -> None:
        self._client.connect_async(self.host, self.port, keepalive=15)
        self._client.loop_start()

    def close(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason, properties) -> None:
        if not reason.is_failure:
            client.subscribe(f"falljepa/v1/device/{self.device_id or '+'}/+", qos=1)

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties) -> None:
        if not any(code.is_failure for code in reason_codes):
            self.ready.set()

    def _on_disconnect(self, client, userdata, flags, reason, properties) -> None:
        self.ready.clear()

    def send_command(self, device_id: str, command_type: str, parameters: dict | None = None) -> dict:
        payload = {
            "command_id": str(uuid4()), "device_id": device_id,
            "command_type": command_type, "parameters": parameters or {}, "status": "PENDING",
        }
        return self.publish("COMMAND", device_id, payload)

    def publish(self, kind: str, device_id: str, payload: dict) -> dict:
        if kind not in INBOUND or not self.ready.is_set():
            raise RuntimeError("Mock Cloud is not ready to publish this command")
        message = envelope(kind, device_id, payload)
        info = self._client.publish(topic_for(kind, device_id), _encode(message), qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("MQTT broker did not accept the command for delivery")
        return message

    def _on_message(self, client, userdata, packet) -> None:
        try:
            message = decode_message(packet.payload, packet.topic)
        except (UnicodeError, ValueError, ValidationError) as error:
            self.errors += 1
            self.records.put({"validation": "FAIL", "topic": packet.topic, "reason": type(error).__name__})
            return
        kind = message["message_type"]
        if kind in INBOUND:
            return
        duplicate = message["message_id"] in self.message_ids
        self.message_ids.add(message["message_id"])
        if kind == "EVENT_CREATED":
            event_id = message["payload"]["event_id"]
            duplicate = duplicate or event_id in self.event_ids
            self.event_ids.add(event_id)
        if not duplicate:
            self.counts[kind] += 1
        self.records.put({
            "validation": "PASS", "topic": packet.topic, "qos": packet.qos,
            "duplicate": duplicate, "message": message,
        })
        device_id = message["device_id"]
        if self.ping and kind == "HEARTBEAT" and device_id not in self.pinged:
            self.send_command(device_id, "PING")
            self.pinged.add(device_id)


async def _run(args: argparse.Namespace) -> int:
    broker = None
    if args.serve_broker:
        if args.host != "127.0.0.1":
            raise SystemExit("The bundled development broker listens on 127.0.0.1 only")
        try:
            from amqtt.broker import Broker
        except ImportError:
            raise SystemExit("Install amqtt==0.11.3 for --serve-broker") from None
        broker = Broker({
            "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{args.port}"}},
            "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
        })
        await broker.start()
    cloud = MockCloud(args.host, args.port, args.device_id, args.ping)
    cloud.start()
    try:
        if not await asyncio.to_thread(cloud.ready.wait, 8):
            raise SystemExit("MQTT broker is unavailable or rejected the subscription")
        print(f"Mock Cloud subscribed at {args.host}:{args.port}", flush=True)
        while not args.count or sum(cloud.counts.values()) < args.count or not cloud.records.empty():
            while not cloud.records.empty():
                print(json.dumps(cloud.records.get_nowait(), ensure_ascii=False), flush=True)
            await asyncio.sleep(0.1)
        return int(cloud.errors != 0)
    finally:
        cloud.close()
        if broker is not None:
            await broker.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--device-id", type=lambda value: str(UUID(value)))
    parser.add_argument("--ping", action="store_true", help="Send PING on the first heartbeat from each device")
    parser.add_argument("--serve-broker", action="store_true", help="Start an anonymous local test broker")
    parser.add_argument("--count", type=int, default=0, help="Exit after validating N unique Edge messages")
    logging.basicConfig(level=logging.WARNING)
    try:
        return asyncio.run(_run(parser.parse_args()))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
