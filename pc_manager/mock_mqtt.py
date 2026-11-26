"""Optional MQTT ingress and command egress for the shared local Cloud demo."""

import asyncio
import json
import logging
from uuid import uuid4

from jsonschema import ValidationError
import paho.mqtt.client as mqtt

from edge.cloud import decode_message, envelope, topic_for


LOG = logging.getLogger(__name__)
INGRESS = {"HEARTBEAT", "DEVICE_STATUS", "TELEMETRY", "RISK_UPDATE", "EVENT_CREATED", "COMMAND_RESULT"}


class EdgeMqttBridge:
    def __init__(self, cloud, port):
        self.cloud = cloud
        self.port = port
        self.loop = asyncio.get_running_loop()
        self.subscribed = asyncio.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"pc-mock-cloud-{uuid4()}")
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=5)

    async def start(self):
        self.client.connect_async("127.0.0.1", self.port, keepalive=15)
        self.client.loop_start()
        await asyncio.wait_for(self.subscribed.wait(), timeout=5)

    async def close(self):
        self.client.disconnect()
        await asyncio.to_thread(self.client.loop_stop)

    def _on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe("falljepa/v1/device/+/+", qos=1)

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties):
        if not any(code.is_failure for code in reason_codes):
            self.loop.call_soon_threadsafe(self.subscribed.set)

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        self.loop.call_soon_threadsafe(self.subscribed.clear)

    def _on_message(self, client, userdata, packet):
        if packet.retain or len(packet.payload) > 256 * 1024:
            return
        try:
            message = decode_message(packet.payload, packet.topic)
        except (UnicodeError, ValueError, ValidationError):
            LOG.warning("Rejected a local MQTT packet on %s", packet.topic)
            return
        if message["message_type"] in INGRESS:
            self.loop.call_soon_threadsafe(self._dispatch, message)

    def _dispatch(self, message):
        self.cloud.job(self.cloud.ingest_edge(message))

    def send_command(self, result, parameters, trace_id):
        if not self.subscribed.is_set():
            return False
        device_id = result["device_id"]
        message = envelope("COMMAND", device_id, {**result, "parameters": parameters}, trace_id)
        payload = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        info = self.client.publish(topic_for("COMMAND", device_id), payload, qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS


def dev_broker(port):
    from amqtt.broker import Broker

    return Broker({
        "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
        "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
    })
