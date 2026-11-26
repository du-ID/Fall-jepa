"""华为云 RDS for PostgreSQL 与 DCS for Redis 连通性验证。

在服务器部署目录执行（复用 compose 网络与 backend/.env.docker，不额外安装依赖）：

    docker compose run --rm --no-deps \
      -v /opt/falljepa/deploy/verify-cloud-services.py:/app/verify-cloud-services.py:ro \
      falljepa python /app/verify-cloud-services.py

覆盖：
- DATABASE_URL 解析与密码掩码
- PostgreSQL 连通、版本、当前库、public 表数量
- Alembic 当前版本与脚本 head 是否一致
- Redis PING、版本、角色
- Pub/Sub 双连接广播实测（证明事件总线可跨实例）
- SET NX PX 互斥实测（证明派发锁语义正确）

退出码：存在 FAIL 时返回 1，便于脚本化判断。
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from urllib.parse import urlsplit, urlunsplit

FAILS: list[str] = []
WARNS: list[str] = []


def mask_url(url: str) -> str:
    """掩码 URL 中的密码，避免截图泄露。"""
    parts = urlsplit(url)
    if not parts.password or not parts.hostname:
        return url
    netloc = f"{parts.username}:***@{parts.hostname}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def ok(msg: str) -> None:
    print(f"  [OK]   {msg}")


def warn(msg: str) -> None:
    WARNS.append(msg)
    print(f"  [WARN] {msg}")


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"  [FAIL] {msg}")


def check_alembic(db_version: str | None) -> None:
    print("\n[3/5] 迁移版本")
    if db_version is None:
        warn("数据库中没有 alembic_version 记录")
        return
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        script = ScriptDirectory.from_config(Config("alembic.ini"))
        heads = set(script.get_heads())
    except Exception as exc:  # noqa: BLE001 - 验证脚本需要把异常转成结论
        warn(f"无法读取 Alembic 脚本 head：{exc}")
        return
    if db_version in heads:
        ok(f"alembic_version={db_version}（与 head 一致）")
    else:
        fail(f"alembic_version={db_version}，脚本 head={sorted(heads)}，需要执行升级")


def check_database() -> None:
    print("\n[2/5] 数据库连通")
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        fail("DATABASE_URL 为空")
        return
    print(f"  目标：{mask_url(url)}")

    if url.startswith("sqlite"):
        warn("仍在用 SQLite，未接入 RDS；数据只存在容器数据卷内")
        try:
            from sqlalchemy import create_engine, text

            with create_engine(url).connect() as conn:
                version = conn.execute(text("select version_num from alembic_version")).scalar()
            check_alembic(version)
        except Exception as exc:  # noqa: BLE001
            warn(f"SQLite 迁移表读取失败：{exc}")
        return

    from sqlalchemy import create_engine, text

    try:
        engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
        with engine.connect() as conn:
            server = conn.execute(text("select version()")).scalar() or ""
            dbname = conn.execute(text("select current_database()")).scalar()
            tables = conn.execute(
                text(
                    "select count(*) from information_schema.tables "
                    "where table_schema = 'public' and table_type = 'BASE TABLE'"
                )
            ).scalar()
            has_alembic = conn.execute(
                text(
                    "select count(*) from information_schema.tables "
                    "where table_schema = 'public' and table_name = 'alembic_version'"
                )
            ).scalar()
            version = (
                conn.execute(text("select version_num from alembic_version")).scalar()
                if has_alembic
                else None
            )
    except Exception as exc:  # noqa: BLE001
        fail(f"PostgreSQL 连接失败：{exc}")
        return

    ok(server.split(",")[0])
    ok(f"当前数据库：{dbname}，public 表数量：{tables}")
    if not tables:
        fail("public 下没有业务表，迁移未执行")
    check_alembic(version)


async def check_redis() -> None:
    print("\n[4/5] Redis 连通")
    url = os.environ.get("REDIS_URL", "")
    if not url:
        warn("REDIS_URL 为空，事件总线与派发锁退化为单实例（未接入 DCS Redis）")
        return
    print(f"  目标：{mask_url(url)}")

    from redis.asyncio import Redis

    client = Redis.from_url(url, socket_connect_timeout=8, socket_timeout=8, protocol=2)
    try:
        pong = await client.ping()
        info = await client.info("server")
        ok(f"PING -> {bool(pong)}")
        ok(f"redis_version={info.get('redis_version')}，mode={info.get('redis_mode', 'standalone')}")
    except Exception as exc:  # noqa: BLE001
        fail(f"Redis 连接失败：{exc}")
        return
    finally:
        await client.aclose()

    print("\n[5/5] Redis 广播与锁")
    subscriber = Redis.from_url(url, socket_connect_timeout=8, socket_timeout=8, protocol=2)
    publisher = Redis.from_url(url, socket_connect_timeout=8, socket_timeout=8, protocol=2)
    channel = "falljepa:verify:broadcast"
    payload = f"verify-{int(time.time())}"
    try:
        pubsub = subscriber.pubsub()
        await pubsub.subscribe(channel)
        await asyncio.sleep(0.3)
        await publisher.publish(channel, payload)

        received = False
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1)
            if message and message.get("data") == payload.encode():
                received = True
                break
        if received:
            ok("Pub/Sub 广播已收到（事件总线可跨实例）")
        else:
            fail("Pub/Sub 5 秒内未收到广播")

        await pubsub.unsubscribe(channel)
        await pubsub.aclose()

        lock_key = "falljepa:verify:lock"
        await publisher.delete(lock_key)
        first = await publisher.set(lock_key, "a", nx=True, px=5000)
        second = await publisher.set(lock_key, "b", nx=True, px=5000)
        await publisher.delete(lock_key)
        if first and not second:
            ok("SET NX PX 互斥生效（派发锁语义正确）")
        else:
            fail("SET NX PX 未生效，派发锁可能失效")
    except Exception as exc:  # noqa: BLE001
        fail(f"Redis 广播/锁验证异常：{exc}")
    finally:
        await publisher.aclose()


def main() -> int:
    print("=== 华为云 RDS / DCS 连通性验证 ===")
    print("\n[1/5] 配置")
    db_url = os.environ.get("DATABASE_URL", "")
    redis_url = os.environ.get("REDIS_URL", "")
    ok(f"DATABASE_URL={mask_url(db_url) or '(空)'}")
    ok(f"REDIS_URL={mask_url(redis_url) or '(空)'}")

    check_database()
    asyncio.run(check_redis())

    print("\n=== 结论 ===")
    if FAILS:
        print(f"[FAIL] {len(FAILS)} 项失败")
        for item in FAILS:
            print(f"  - {item}")
        return 1
    if WARNS:
        print(f"[WARN] 通过，但有 {len(WARNS)} 项提示")
        for item in WARNS:
            print(f"  - {item}")
        return 0
    print("[OK] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())