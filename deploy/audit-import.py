"""把 /app/audit_logs.json 导入云端 audit_logs（按 audit_id 去重，超长字段按列长截断）。

远程改数据会被执行层安全策略拦，需用户手动在本地终端执行（示例）：
    docker cp deploy/audit-import.py <cloud容器>:/app/audit_import.py
    docker cp deploy/audit_logs.json <cloud容器>:/app/audit_logs.json
    docker exec -e PYTHONPATH=/app/backend <cloud容器> python /app/audit_import.py            # dry-run
    docker exec -e PYTHONPATH=/app/backend <cloud容器> python /app/audit_import.py --apply    # 执行
"""
import json
import sys

import app.models  # noqa: F401
from app.db import SessionLocal
from app.models import AuditLog

APPLY = "--apply" in sys.argv
db = SessionLocal()

# 与 models.AuditLog 的列长度对齐（旧 SQLite 的 action 等可能超出云端 varchar 长度）
LIMITS = {
    "audit_id": 36,
    "actor_user_id": 36,
    "actor_role": 32,
    "organization_id": 36,
    "action": 64,
    "resource_type": 32,
    "resource_id": 64,
    "result": 16,
    "trace_id": 36,
    "client_ip": 64,
    "client_type": 16,
}

with open("/app/audit_logs.json", encoding="utf-8") as f:
    rows = json.load(f)

existing = {r[0] for r in db.query(AuditLog.audit_id).all()}
new = [r for r in rows if r["audit_id"] not in existing]

truncated = 0
for r in new:
    for key, limit in LIMITS.items():
        value = r.get(key)
        if isinstance(value, str) and len(value) > limit:
            r[key] = value[:limit]
            truncated += 1

print("json_total=", len(rows), "cloud_existing=", len(existing), "will_insert=", len(new), "truncated_fields=", truncated)

if not APPLY:
    print("(dry-run) 加 --apply 执行导入")
    raise SystemExit(0)

inserted = 0
for r in new:
    db.add(AuditLog(**r))
    inserted += 1
    if inserted % 500 == 0:
        db.commit()
db.commit()
print("inserted=", inserted)
print("AUDIT_IMPORT_OK")