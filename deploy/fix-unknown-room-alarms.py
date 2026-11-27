"""修正「未知房间」历史数据：把 Event.room_id 不在 rooms 表的，改为其设备真实 room_id。

注意：Alarm 模型本身没有 room_id，告警的房间名由关联 Event.room_id 解析
（serializers.alarm_dict / alarms.py 用 event.room_id 查 rooms），因此修正 Event.room_id
即可让历史告警显示正确房间。修正、不删除数据。默认 dry-run；--apply 执行。

容器内运行：
    docker cp /opt/falljepa/fix-unknown-room-alarms.py falljepa-cloud:/app/
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/fix-unknown-room-alarms.py
    docker exec -e PYTHONPATH=/app/backend falljepa-cloud python /app/fix-unknown-room-alarms.py --apply
"""
import sys

import app.models  # noqa: F401  注册所有模型到 Base.metadata
from app.db import SessionLocal
from app.models import Device, Event, Room

APPLY = "--apply" in sys.argv
db = SessionLocal()

room_ids = {room.room_id for room in db.query(Room).all()}


def device_room(device_id):
    """设备真实 room_id（且必须存在于 rooms 表），否则 None。"""
    if not device_id:
        return None
    device = db.get(Device, device_id)
    return device.room_id if device and device.room_id in room_ids else None


bad_events = [e for e in db.query(Event).all() if e.room_id and e.room_id not in room_ids]

print("=== 事件 room_id 不在 rooms（导致告警显示「未知房间」）===")
for e in bad_events:
    print(f"  event {e.event_id} room_id={e.room_id} device_id={e.device_id} -> {device_room(e.device_id)}")
print(f"  共 {len(bad_events)} 条")

if not APPLY:
    print("\n(dry-run) 加 --apply 执行修正")
    raise SystemExit(0)

fixed = skipped = 0
for e in bad_events:
    target = device_room(e.device_id)
    if target:
        e.room_id = target
        fixed += 1
    else:
        skipped += 1
db.commit()

print(f"\n已修正事件 {fixed}（跳过 {skipped}）")
print("FIX_UNKNOWN_ROOM_OK")