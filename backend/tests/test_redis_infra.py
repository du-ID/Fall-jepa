"""Redis 基础设施单测：派发锁与本地事件扇出。"""
from app import distributed_lock
from app.events_bus import EventBus


class FakeRedis:
    def __init__(self, acquired: bool = True) -> None:
        self.acquired = acquired
        self.calls: list[tuple] = []

    def set(self, name, token, nx, ex):
        self.calls.append(("set", name, ex))
        return self.acquired

    def eval(self, script, numkeys, name, token):
        self.calls.append(("eval", name))
        return 1


def test_lock_allows_without_redis(monkeypatch):
    monkeypatch.setattr(distributed_lock, "_client_or_none", lambda: None)
    with distributed_lock.redis_lock("lock-key", 10) as acquired:
        assert acquired is True


def test_lock_acquire_and_release(monkeypatch):
    fake = FakeRedis(acquired=True)
    monkeypatch.setattr(distributed_lock, "_client_or_none", lambda: fake)

    with distributed_lock.redis_lock("lock-key", 5) as acquired:
        assert acquired is True

    assert fake.calls[0] == ("set", "lock-key", 5)
    assert fake.calls[-1] == ("eval", "lock-key")


def test_lock_busy_skips_body(monkeypatch):
    fake = FakeRedis(acquired=False)
    monkeypatch.setattr(distributed_lock, "_client_or_none", lambda: fake)

    with distributed_lock.redis_lock("lock-key", 5) as acquired:
        assert acquired is False

    assert all(call[0] != "eval" for call in fake.calls)


def test_bus_fanout_to_subscribers():
    bus = EventBus()
    queue = bus.subscribe()
    try:
        bus._fanout({"type": "PING", "data": {"organization_id": "org-1"}})
        assert queue.get_nowait()["type"] == "PING"
    finally:
        bus.unsubscribe(queue)


def test_bus_publish_without_loop_is_noop():
    bus = EventBus()
    bus.publish({"type": "PING"})  # 无事件循环时静默丢弃，不抛异常