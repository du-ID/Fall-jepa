"""MQTT 下行：命令与 OTA 意图发布。

MQTT 成功投递只代表 Broker 收到，不代表设备执行成功；状态仍由回执推进。
未启用/发布失败时保持 PENDING，REST 轮询接口继续作为兜底通道。
"""
import time
import uuid

from .config import settings
from .mqtt_consumer import consumer as mqtt_consumer
from .serializers import to_ms


def _envelope(device_id: str, message_type: str, payload: dict) -> dict:
    return {
        "protocol_version": "1.0",
        "message_id": str(uuid.uuid4()),
        "message_type": message_type,
        "device_id": device_id,
        "trace_id": str(uuid.uuid4()),
        "published_at": int(time.time() * 1000),
        "payload": payload,
    }


def _publish(device_id: str, suffix: str, message_type: str, payload: dict) -> bool:
    topic = (
        f"{settings.mqtt_topic_prefix.rstrip('/')}/{device_id}/{suffix}"
    )
    return mqtt_consumer.publish_json(
        topic, _envelope(device_id, message_type, payload)
    )


def publish_command(command) -> bool:
    """发布 COMMAND；成功返回 True，由调用方把任务标记 SENT。"""
    return _publish(
        command.device_id,
        "command",
        "COMMAND",
        {
            "command_id": command.command_id,
            "command_type": command.command_type,
            "parameters": command.parameters or {},
            "issued_at": to_ms(command.issued_at),
            "expires_at": to_ms(command.expires_at),
        },
    )


def publish_ota(deployment, model, tasks) -> int:
    """向每个目标设备发布 MODEL_UPDATE，成功的任务标记 SENT；返回成功条数。"""
    published = 0
    for task in tasks:
        ok = _publish(
            task.device_id,
            "ota",
            "MODEL_UPDATE",
            {
                "deployment_id": deployment.deployment_id,
                "model_id": model.model_id,
                "model_version": model.model_version,
                "artifact_url": model.artifact_url,
                "sha256": model.sha256,
                "size_bytes": model.size_bytes,
                "min_edge_version": model.min_edge_version,
                "issued_at": to_ms(deployment.created_at),
                "expires_at": to_ms(deployment.expires_at),
            },
        )
        if ok:
            task.status = "SENT"
            published += 1
    return published