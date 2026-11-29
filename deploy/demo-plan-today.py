"""只读：预览今天（+08:00 零点之后）产生数据的待删除行数，绝不修改。"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.db import SessionLocal

TZ = timezone(timedelta(hours=8))
_NOW = datetime.now(TZ)
CUT_DT = datetime(_NOW.year, _NOW.month, _NOW.day, tzinfo=TZ).astimezone(timezone.utc)
CUT_MS = int(CUT_DT.timestamp() * 1000)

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
print(f"{'table':26s} {'to_delete':>10s} {'remaining':>10s}")
total = 0
for table, where, kind in STEPS:
    param = CUT_DT if kind == "dt" else CUT_MS
    hit = db.execute(text(f'select count(*) from "{table}" where {where}'), {"c": param}).scalar()
    all_rows = db.execute(text(f'select count(*) from "{table}"')).scalar()
    total += hit
    print(f"{table:26s} {hit:10d} {all_rows - hit:10d}")
print(f"{'TOTAL':26s} {total:10d}")
print("DEMO_PLAN_TODAY_OK")