"""事件总线：默认进程内广播；配置 REDIS_URL 后升级为 Redis Pub/Sub。

摄入端点在线程池中执行，publish 用 call_soon_threadsafe 切回事件循环。
多实例部署必须配置 REDIS_URL，否则 WebSocket 只能收到本实例产生的事件。
"""
import asyncio
import json
import logging

logger = logging.getLogger(__name__)

DEFAULT_REDIS_CHANNEL = "falljepa:events"


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._redis = None
        self._pubsub = None
        self._redis_url: str | None = None
        self._bootstrap_task: asyncio.Task | None = None
        self._redis_channel = DEFAULT_REDIS_CHANNEL
        self._listener_task: asyncio.Task | None = None
        self._publish_tasks: set[asyncio.Task] = set()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    async def start_redis(self, url: str | None, channel: str | None = None) -> bool:
        """启用 Redis 广播；连接失败会在后台持续重试，不阻塞服务启动。"""
        if not url:
            return False
        try:
            from redis.asyncio import Redis  # noqa: F401
        except ImportError:
            logger.warning("未安装 redis，事件总线保持进程内模式")
            return False

        self._redis_url = url
        self._redis_channel = channel or DEFAULT_REDIS_CHANNEL
        self._bootstrap_task = asyncio.create_task(self._bootstrap_redis())
        return True

    async def _bootstrap_redis(self) -> None:
        """Redis 可能比应用晚就绪；连不上时退化为进程内广播并持续重试。"""
        from redis.asyncio import Redis

        while True:
            try:
                # 强制 RESP2：华为 DCS Redis 5.0 不支持 HELLO 命令（HELLO 为 Redis 6.0+ 的 RESP3 握手）
                self._redis = Redis.from_url(self._redis_url, decode_responses=True, protocol=2)
                self._pubsub = self._redis.pubsub()
                await self._pubsub.subscribe(self._redis_channel)
                self._listener_task = asyncio.create_task(self._listen_redis())
                logger.info("事件总线已启用 Redis 跨实例广播")
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Redis 连接失败，5 秒后重试", exc_info=True)
                await self._aclose_pubsub()
                await self._aclose_redis()
                await asyncio.sleep(5)

    async def stop_redis(self) -> None:
        if self._bootstrap_task is not None:
            self._bootstrap_task.cancel()
            try:
                await self._bootstrap_task
            except asyncio.CancelledError:
                pass
            self._bootstrap_task = None
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None
        for task in list(self._publish_tasks):
            task.cancel()
        self._publish_tasks.clear()
        await self._aclose_pubsub()
        await self._aclose_redis()

    async def _aclose_pubsub(self) -> None:
        if self._pubsub is not None:
            try:
                await self._pubsub.aclose()
            except Exception:
                pass
            self._pubsub = None

    async def _aclose_redis(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None

    async def _listen_redis(self) -> None:
        while True:
            try:
                pubsub = self._pubsub
                if pubsub is None:
                    pubsub = self._redis.pubsub()
                    await pubsub.subscribe(self._redis_channel)
                    self._pubsub = pubsub
                async for item in pubsub.listen():
                    if item.get("type") != "message":
                        continue
                    try:
                        message = json.loads(item.get("data"))
                    except (TypeError, ValueError):
                        logger.warning("收到无法解析的 Redis 事件，已丢弃")
                        continue
                    self._fanout(message)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Redis 订阅中断，5 秒后重试", exc_info=True)
                await self._aclose_pubsub()
                await asyncio.sleep(5)

    def publish(self, message: dict) -> None:
        """线程安全发布。无事件循环（如脚本直接调用）时静默丢弃。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        if self._redis is None:
            loop.call_soon_threadsafe(self._fanout, message)
            return
        loop.call_soon_threadsafe(self._schedule_publish, message)

    def _schedule_publish(self, message: dict) -> None:
        task = asyncio.create_task(self._publish_redis(message))
        self._publish_tasks.add(task)
        task.add_done_callback(self._publish_tasks.discard)

    async def _publish_redis(self, message: dict) -> None:
        try:
            await self._redis.publish(
                self._redis_channel, json.dumps(message, ensure_ascii=False)
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            # Redis 故障时保证本实例仍有实时推送，跨实例能力降级
            logger.warning("Redis 发布失败，回退进程内广播", exc_info=True)
            self._fanout(message)

    def _fanout(self, message: dict) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                logger.warning("WebSocket 订阅队列已满，丢弃一条消息")


bus = EventBus()