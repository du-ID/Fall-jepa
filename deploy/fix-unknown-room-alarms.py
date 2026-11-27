"""修正「未知房间」历史数据：把 room_id 不在 rooms 表的告警/事件，改为其设备的真实 room_id。

默认 dry-run（只打印）；加 --apply 执行修正。修正而非删除，保留历史告警数据。

容器内运行：
    docker cp /opt/falljepa/fix-unknown-room-alarms.py falljepa-cloud:/app/
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/fix-unknown-room-alarms.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/fix-unknown-room-alarms.py --apply
"""
import sys

import app.models  # noqa: F401  注册所有模型到 Base.metadata
from app.db import SessionLocal
from app.models import Alarm, Device, Event, Room

APPLY = "--apply" in sys.argv
db = SessionLocal()

room_ids = {room.room_id for room in db.query(Room).all()}


def device_room(device_id):
    """设备真实 room_id（且必须存在于 rooms 表），否则 None。"""
    if not device_id:
        return None
    device = db.get(Device, device_id)
    return device.room_id if device and device.room_id in room_ids else None


bad_alarms = [a for a in db.query(Alarm).all() if a.room_id not in room_ids]
bad_events = [e for e in db.query(Event).all() if e.room_id and e.room_id not in room_ids]

print("=== 告警 room_id 不在 rooms（未知房间）===")
for a in bad_alarms:
    print(f"  alarm {a.alarm_id} room_id={a.room_id} device_id={a.device_id} -> {device_room(a.device_id)}")
print(f"  共 {len(bad_alarms)} 条")

print("=== 事件 room_id 不在 rooms ===")
for e in bad_events:
    print(f"  event {e.event_id} room_id={e.room_id} device_id={e.device_id} -> {device_room(e.device_id)}")
print(f"  共 {len(bad_events)} 条")

if not APPLY:
    print("\n(dry-run) 加 --apply 执行修正")
    raise SystemExit(0)

fixed_a = skipped_a = fixed_e = skipped_e = 0
for a in bad_alarms:
    target = device_room(a.device_id)
    if target:
        a.room_id = target
        fixed_a += 1
    else:
        skipped_a += 1
for e in bad_events:
    target = device_room(e.device_id)
    if target:
        e.room_id = target
        fixed_e += 1
    else:
        skipped_e += 1
db.commit()

print(f"\n已修正：告警 {fixed_a}（跳过 {skipped_a}），事件 {fixed_e}（跳过 {skipped_e}）")
print("FIX_UNKNOWN_ROOM_OK")