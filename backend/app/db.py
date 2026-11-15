"""数据库引擎与会话。S0 使用 SQLAlchemy 2.0 同步会话 + SQLite 起步，
数据访问不直接依赖具体数据库，将来切 PostgreSQL 只需改 DATABASE_URL。
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_is_sqlite = settings.database_url.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _is_sqlite else {}

engine = create_engine(settings.database_url, connect_args=_connect_args, future=True)

if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        """WAL 允许读写并发：审计用独立会话写库时不会被请求会话的读事务阻塞。"""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI 依赖：提供请求级数据库会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_legacy_columns() -> None:
    """本地 SQLite 没有迁移工具：为已存在的表补充新增列。

    create_all 只建新表，不会给老表加列；这里只做向后兼容的轻量 ALTER，
    正式迁移仍由 S1 的 Alembic 接管。
    """
    if not _is_sqlite:
        return
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(devices)")}
        if columns and "is_active" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE devices ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"
            )
        device_additions = {
            "device_type": "VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN'",
            "platform": "VARCHAR(32)",
        }
        for name, ddl in device_additions.items():
            if columns and name not in columns:
                conn.exec_driver_sql(f"ALTER TABLE devices ADD COLUMN {name} {ddl}")

        # 最近一次遥测的运行状态快照（历史采样在新表 device_runtime_samples）
        runtime_additions = {
            "cpu_percent": "FLOAT",
            "gpu_percent": "FLOAT",
            "memory_percent": "FLOAT",
            "disk_free_mb": "INTEGER",
            "queue_depth": "INTEGER",
            "runtime_at": "DATETIME",
        }
        for name, ddl in runtime_additions.items():
            if columns and name not in columns:
                conn.exec_driver_sql(f"ALTER TABLE devices ADD COLUMN {name} {ddl}")

        audit_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(audit_logs)")
        }
        if audit_columns and "client_type" not in audit_columns:
            conn.exec_driver_sql("ALTER TABLE audit_logs ADD COLUMN client_type VARCHAR(16)")

        session_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(live_sessions)")
        }
        additions = {
            "width": "INTEGER NOT NULL DEFAULT 640",
            "height": "INTEGER NOT NULL DEFAULT 360",
            "fps": "INTEGER NOT NULL DEFAULT 8",
            "quality": "INTEGER NOT NULL DEFAULT 70",
            "recording_status": "VARCHAR(16)",
            "recording_size_bytes": "INTEGER",
            "recording_duration_ms": "INTEGER",
        }
        for name, ddl in additions.items():
            if session_columns and name not in session_columns:
                conn.exec_driver_sql(f"ALTER TABLE live_sessions ADD COLUMN {name} {ddl}")
