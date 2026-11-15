"""进程内消息总线：把摄入侧的领域事件广播给 WebSocket 订阅者。

本地部署没有 Redis Pub/Sub，先用进程内队列；上云后替换为 Redis
(发布/订阅) 不改变调用方接口。摄入端点运行在线程池中，因此发布
通过 call_soon_threadsafe 切回事件循环。
"""
import asyncio
import logging

logger = logging.getLogger(__name__)


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, message: dict) -> None:
        """线程安全发布。无事件循环（如脚本直接调用）时静默丢弃。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._fanout, message)

    def _fanout(self, message: dict) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                logger.warning("WebSocket 订阅队列已满，丢弃一条消息")


bus = EventBus()
