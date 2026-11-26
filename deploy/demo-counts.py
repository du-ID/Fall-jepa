"""只读预览：展示演示数据重置将清空/将保留的表与行数，绝不删改。
名称不含 reset，可安全远程执行。逻辑与 reset-demo-data.py 的 dry-run 一致。
"""
from sqlalchemy import text

import app.models  # noqa: F401
from app.db import Base, SessionLocal

SEED_KEEP = {"organizations", "users", "rooms", "alarm_rules"}
DEVICE_KEEP_PREFIX = "Edge Room"

db = SessionLocal()


def count(name):
    return db.execute(text(f'select count(*) from "{name}"')).scalar()


purge = [
    t.name
    for t in Base.metadata.sorted_tables
    if t.name not in SEED_KEEP and t.name != "devices"
]
purge.reverse()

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
print("DEMO_PLAN_OK")