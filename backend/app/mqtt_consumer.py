"""MQTT 上行消费者：订阅 Edge 业务 Topic，复用 handle_message 落库。

与 REST 摄入语义一致：Topic 中的 device_id 必须与消息信封一致；
处理成功后提交事务并发布领域事件，失败只记录日志，不中断订阅。
"""
import json
import logging

try:
    from paho.mqtt import client as mqtt
except ImportError:  # pragma: no cover - 依赖缺失时保持 REST 摄入
    mqtt = None

from .config import settings
from .db import SessionLocal
from .events_bus import bus
from .message_handler import handle_message

logger = logging.getLogger(__name__)

# 与 asyncapi.yaml 的上行 Channel 对齐（command/result、ota/result 为多级）
UPSTREAM_SUFFIXES = {
    "heartbeat",
    "status",
    "telemetry",
    "risk",
    "event",
    "command/result",
    "ota/result",
}


def topic_filter() -> str:
    return f"{settings.mqtt_topic_prefix.rstrip('/')}/+/#"


def parse_topic(topic: str) -> tuple[str, str] | None:
    prefix = settings.mqtt_topic_prefix.rstrip("/") + "/"
    if not topic.startswith(prefix):
        return None
    rest = topic[len(prefix):]
    device_id, sep, suffix = rest.partition("/")
    if not sep or not device_id or suffix not in UPSTREAM_SUFFIXES:
        return None
    return device_id, suffix


def process_mqtt_message(db, topic: str, payload: bytes | str) -> dict:
    """处理一条上行消息；返回 handled/reason/result 便于日志与测试断言。"""
    parsed = parse_topic(topic)
    if parsed is None:
        return {"handled": False, "reason": "unsupported_topic"}
    device_id, _ = parsed

    try:
        message = json.loads(payload)
    except (TypeError, ValueError):
        return {"handled": False, "reason": "invalid_json"}
    if not isinstance(message, dict):
        return {"handled": False, "reason": "invalid_payload"}
    if message.get("device_id") != device_id:
        return {"handled": False, "reason": "device_identity_mismatch"}

    try:
        result = handle_message(db, message)
    except Exception:
        db.rollback()
        logger.exception("MQTT 消息处理失败 topic=%s", topic)
        return {"handled": False, "reason": "processing_error"}

    pushes = result.pop("_push", []) if isinstance(result, dict) else []
    db.commit()
    for push in pushes:
        bus.publish(push)
    return {"handled": True, "result": result}


class MqttConsumer:
    def __init__(self) -> None:
        self._client = None

    @property
    def running(self) -> bool:
        return self._client is not None

    def start(self) -> bool:
        if not settings.mqtt_enabled:
            return False
        if mqtt is None:
            logger.warning("未安装 paho-mqtt，MQTT 上行不可用，仍走 REST 摄入")
            return False

        try:
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=settings.mqtt_client_id,
                protocol=mqtt.MQTTv311,
            )
            if settings.mqtt_username:
                client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
            if settings.mqtt_tls:
                client.tls_set()
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message
            # 异步连接：Broker 不可达时不阻塞服务启动，paho 会自动重连
            client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=60)
            client.loop_start()
        except Exception:
            logger.warning("MQTT 启动失败，上行仍可用 REST 摄入", exc_info=True)
            return False

        self._client = client
        logger.info("MQTT 消费者已启动 %s:%s", settings.mqtt_host, settings.mqtt_port)
        return True

    def stop(self) -> None:
        if self._client is None:
            return
        try:
            self._client.loop_stop()
            self._client.disconnect()
        finally:
            self._client = None

    def publish_json(self, topic: str, payload: dict) -> bool:
        """QoS 由 MQTT_QOS 控制；未启用/未连接时返回 False，调用方保留轮询兜底。"""
        if self._client is None or mqtt is None:
            return False
        info = self._client.publish(
            topic,
            json.dumps(payload, ensure_ascii=False),
            qos=settings.mqtt_qos,
            retain=False,
        )
        return getattr(info, "rc", 1) == 0

    @staticmethod
    def _on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            client.subscribe(topic_filter(), qos=settings.mqtt_qos)
            logger.info("MQTT 已订阅 %s", topic_filter())
        else:
            logger.warning("MQTT 连接被拒绝: %s", reason_code)

    @staticmethod
    def _on_disconnect(client, userdata, flags, reason_code, properties=None):
        if reason_code != 0:
            logger.warning("MQTT 连接断开，paho 将自动重连: %s", reason_code)

    @staticmethod
    def _on_message(client, userdata, message):
        with SessionLocal() as db:
            process_mqtt_message(db, message.topic, message.payload)


consumer = MqttConsumer()