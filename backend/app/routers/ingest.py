"""设备消息摄入端点（本地开发用，模拟 IoTDA -> 后端的通路）。

生产环境 Edge 经 MQTT/IoTDA 接入，本 REST 端点仅用于本地联调与 Edge Simulator。
设备身份校验：路径 device_id 必须与消息信封 device_id 一致，防止伪造。
"""
from fastapi import APIRouter, Depends, Request
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..db import get_db
from ..device_auth import ensure_device_token
from ..errors import AppError, validation_message
from ..events_bus import bus
from ..message_handler import UnsupportedMessageType, handle_message
from ..response import ok

router = APIRouter(tags=["ingest"])


@router.post("/ingest/device/{device_id}/messages", status_code=202)
def ingest_message(
    device_id: str,
    message: dict,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_device_token(request)

    # 设备身份校验：消息来源必须与 device_id 匹配
    if message.get("device_id") != device_id:
        raise AppError(403, "DEVICE_IDENTITY_MISMATCH", "消息来源与设备身份不匹配")

    try:
        result = handle_message(db, message)
    except UnsupportedMessageType as exc:
        raise AppError(400, "COMMON_VALIDATION_FAILED", str(exc))
    except ValidationError as exc:
        raise AppError(422, "COMMON_VALIDATION_FAILED", validation_message(exc.errors()))

    # 领域事件在提交成功后才推送，避免客户端读到尚未落库的数据
    pushes = result.pop("_push", []) if isinstance(result, dict) else []
    db.commit()
    for message in pushes:
        bus.publish(message)

    return ok({"accepted": True, "message_type": message.get("message_type"), "result": result})
