"""导出本机 SQLite 的 audit_logs 为 JSON，供云端 audit-import.py 导入。

用法（在仓库根执行）：
    python deploy/audit-export.py [输出路径]
    # 默认输出 deploy/audit_logs.json（该文件已被 .gitignore 排除）

源库默认 backend/falljepa.db（相对当前工作目录）。
"""
import json
import sqlite3
import sys
from pathlib import Path

DB = Path("backend/falljepa.db")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("deploy/audit_logs.json")

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cols = [c[1] for c in con.execute("PRAGMA table_info(audit_logs)")]

rows = []
for r in con.execute("SELECT * FROM audit_logs"):
    item = {c: r[c] for c in cols}
    if isinstance(item.get("detail"), str):
        try:
            item["detail"] = json.loads(item["detail"])
        except Exception:
            pass
    rows.append(item)

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
print("exported", len(rows), "->", OUT)
print("AUDIT_EXPORT_OK")