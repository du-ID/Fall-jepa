"""只清理今天（+08:00 零点之后）产生的复验数据，保留历史演示体量与设备接入。

默认 dry-run 只打印将删除的行数；加 --apply 才执行。
容器内运行：
    docker cp /opt/falljepa/demo-clean-today.py falljepa-cloud:/app/demo-clean-today.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-clean-today.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/demo-clean-today.py --apply
"""
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.db import SessionLocal

APPLY = "--apply" in sys.argv
TZ = timezone(timedelta(hours=8))
_NOW = datetime.now(TZ)
CUT_DT = datetime(_NOW.year, _NOW.month, _NOW.day, tzinfo=TZ).astimezone(timezone.utc)
CUT_MS = int(CUT_DT.timestamp() * 1000)

# (表名, 条件, 参数类型)：按外键依赖顺序，先子表
STEPS = [
    ("alarm_actions", "alarm_id in (select alarm_id from alarms where created_at >= :c)", "dt"),
    ("notifications", "created_at >= :c", "dt"),
    ("live_session_viewers", "session_id in (select session_id from live_sessions where created_at >= :c)", "dt"),
    ("live_sessions", "created_at >= :c", "dt"),
    ("recordings", "created_at >= :c", "dt"),
    ("alarms", "created_at >= :c", "dt"),
    ("events", "created_at >= :c", "ms"),
    ("audit_logs", "occurred_at >= :c", "ms"),
    ("risk_samples", "inferred_at >= :c", "ms"),
    ("device_runtime_samples", "reported_at >= :c", "dt"),
]

db = SessionLocal()
print(f"cutoff={CUT_DT.isoformat()} (ms={CUT_MS})")
print("=== 将被删除 ===")
planned = []
for table, where, kind in STEPS:
    param = CUT_DT if kind == "dt" else CUT_MS
    n = db.execute(text(f'select count(*) from "{table}" where {where}'), {"c": param}).scalar()
    planned.append(n)
    print(f"  {table:24s} {n}")

if not APPLY:
    print(f"\n(dry-run) 合计 {sum(planned)} 行；加 --apply 执行")
    raise SystemExit(0)

print("\n=== 执行清理 ===")
for (table, where, kind), expected in zip(STEPS, planned):
    param = CUT_DT if kind == "dt" else CUT_MS
    deleted = db.execute(text(f'delete from "{table}" where {where}'), {"c": param}).rowcount
    print(f"  删除 {table}: {deleted} / 预计 {expected}")
db.commit()

print("\n=== 清理后总量 ===")
for table, _, _ in STEPS:
    total = db.execute(text(f'select count(*) from "{table}"')).scalar()
    print(f"  {table:24s} {total}")
print("CLEAN_TODAY_OK")