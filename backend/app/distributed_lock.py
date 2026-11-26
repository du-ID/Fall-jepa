"""跨实例互斥：周期性任务（通知派发等）同一时刻只允许一个实例执行。

未配置 REDIS_URL 时直接放行，保持单实例行为；Redis 连接失败也降级放行，
避免因为缓存层故障导致通知完全不投递（宁可重复，不可静默失效）。
"""
import logging
import uuid
from contextlib import contextmanager

from .config import settings

logger = logging.getLogger(__name__)

_client = None
_client_url: str | None = None

_RELEASE_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)


def _client_or_none():
    global _client, _client_url
    if not settings.redis_url:
        return None
    try:
        import redis
    except ImportError:
        logger.warning("未安装 redis，分布式锁退化为单实例模式")
        return None

    if _client is None or _client_url != settings.redis_url:
        # 强制 RESP2：兼容不支持 HELLO 的 Redis 5.0（华为 DCS 5.0）
        _client = redis.Redis.from_url(settings.redis_url, decode_responses=True, protocol=2)
        _client_url = settings.redis_url
    return _client


def reset_client() -> None:
    """清空客户端缓存，供测试与故障恢复使用。"""
    global _client, _client_url
    _client = None
    _client_url = None


@contextmanager
def redis_lock(name: str, ttl_seconds: int | None = None):
    """返回 True 表示拿到锁或处于单实例模式；False 表示其他实例正在执行。"""
    client = _client_or_none()
    if client is None:
        yield True
        return

    token = uuid.uuid4().hex
    ttl = max(1, ttl_seconds or settings.dispatch_lock_ttl_seconds)
    try:
        acquired = bool(client.set(name, token, nx=True, ex=ttl))
    except Exception:
        logger.warning("Redis 不可用，分布式锁降级为放行", exc_info=True)
        yield True
        return

    if not acquired:
        yield False
        return

    try:
        yield True
    finally:
        try:
            client.eval(_RELEASE_SCRIPT, 1, name, token)
        except Exception:
            logger.warning("释放 Redis 锁失败，等待 TTL 自动过期", exc_info=True)