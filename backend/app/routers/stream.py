"""WebSocket 实时推送：告警创建 / 告警处置 / 命令状态变化。

建连必须携带 Access Token（浏览器 WS 无法设置 Header，故用 query 参数），
并按组织范围过滤消息，避免推送成为越权通道：非系统管理员只收到本组织数据。
"""
import asyncio

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from ..db import SessionLocal
from ..deps import FAMILY, SYSTEM_ADMIN, authenticate_token, bound_resident_ids
from ..events_bus import bus
from ..errors import AppError

router = APIRouter(tags=["stream"])


@router.websocket("/ws/stream")
async def stream(websocket: WebSocket, token: str = Query(...), types: str | None = None):
    db = SessionLocal()
    try:
        _, user = authenticate_token(db, token)
        # 家属只接收已绑定住户的推送；其余角色按组织收敛
        resident_ids = set(bound_resident_ids(db, user)) if user.role == FAMILY else None
    except AppError as exc:
        db.close()
        # 建连阶段拒绝：before accept 直接 close，客户端会收到握手失败
        await websocket.close(code=4401 if exc.status_code == 401 else 4403)
        return
    db.close()

    await websocket.accept()
    queue = bus.subscribe()
    allowed = {t.strip() for t in types.split(",") if t.strip()} if types else None

    try:
        while True:
            message_task = asyncio.create_task(queue.get())
            receive_task = asyncio.create_task(websocket.receive())
            done, pending = await asyncio.wait(
                {message_task, receive_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()

            if receive_task in done:
                event = receive_task.result()
                if event["type"] == "websocket.disconnect":
                    break
                continue

            message = message_task.result()
            if allowed and message.get("type") not in allowed:
                continue

            organization_id = message.get("data", {}).get("organization_id")
            if user.role != SYSTEM_ADMIN and organization_id != user.organization_id:
                continue
            if resident_ids is not None:
                resident_id = message.get("data", {}).get("resident_id")
                if resident_id not in resident_ids:
                    continue

            await websocket.send_json(message)
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(queue)
