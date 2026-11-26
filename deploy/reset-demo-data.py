"""演示数据重置：清空业务/运行时记录，保留 seed 结构（组织/账号/房间/规则/Edge Room 设备）。

默认 dry-run 仅打印将清空与将保留；加 --apply 才执行删除。

容器内运行：
    docker cp /opt/falljepa/reset-demo-data.py falljepa-cloud:/app/reset-demo-data.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/reset-demo-data.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/reset-demo-data.py --apply
"""
import sys

from sqlalchemy import text

import app.models  # noqa: F401  注册所有模型到 Base.metadata
from app.db import Base, SessionLocal

APPLY = "--apply" in sys.argv
# seed 保留表：机构/账号/房间/告警规则（alembic_version 不在 metadata 中，天然不被触碰）
SEED_KEEP = {"organizations", "users", "rooms", "alarm_rules"}
DEVICE_KEEP_PREFIX = "Edge Room"

db = SessionLocal()


def count(name):
    return db.execute(text(f'select count(*) from "{name}"')).scalar()


# 需清空的表：所有业务表，排除 seed 保留与 devices（devices 仅删非 Edge Room）
purge = [
    t.name
    for t in Base.metadata.sorted_tables
    if t.name not in SEED_KEEP and t.name != "devices"
]
purge.reverse()  # 子表先删

print("=== 将清空 ===")
for name in purge:
    print(f"  {name:28s} {count(name)}")

print("=== 将保留 (seed) ===")
for name in sorted(SEED_KEEP):
    if name in Base.metadata.tables:
        print(f"  {name:28s} {count(name)}")

device_kept = db.execute(
    text(f"select count(*) from devices where name like '{DEVICE_KEEP_PREFIX}%'")
).scalar()
device_del = db.execute(
    text(f"select count(*) from devices where name not like '{DEVICE_KEEP_PREFIX}%'")
).scalar()
print(f"  {'devices':28s} 保留 {device_kept}，删除 {device_del}")

if not APPLY:
    print("\n(dry-run) 加 --apply 执行上述清理")
    raise SystemExit(0)

print("\n=== 执行清理 ===")
for name in purge:
    deleted = db.execute(text(f'delete from "{name}"')).rowcount
    print(f"  清空 {name}: {deleted}")

removed = db.execute(
    text(f"delete from devices where name not like '{DEVICE_KEEP_PREFIX}%'")
).rowcount
print(f"  删除测试设备: {removed}")
db.commit()

print("\n=== 清理后 ===")
for table in Base.metadata.sorted_tables:
    n = count(table.name)
    if n:
        print(f"  {table.name:28s} {n}")
print("DEMO_RESET_OK")