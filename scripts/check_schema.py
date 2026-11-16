"""迁移后关键列校验，供 CI 在「初始库 → migrate」后运行。

用法：
    DATABASE_URL=sqlite:///./.ci-migrate-baseline.db python scripts/check_schema.py
"""
import os

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

REQUIRED_COLUMNS = {
    "app_releases": {"target_organization_ids", "rollout_plan"},
    "alarm_rules": {"escalation_levels", "sustained_seconds"},
    "alarms": {
        "deferred_until",
        "defer_reason",
        "camera_id",
        "trigger_type",
    },
}


def main() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL 未设置")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        errors: list[str] = []

        if "alembic_version" not in tables:
            errors.append("缺少 alembic_version 表")
        else:
            with engine.connect() as connection:
                version = connection.execute(
                    text("select version_num from alembic_version")
                ).scalar()
            head = ScriptDirectory.from_config(
                Config("backend/alembic.ini")
            ).get_current_head()
            if version != head:
                errors.append(f"迁移版本 {version} != head {head}")

        for table, expected in REQUIRED_COLUMNS.items():
            if table not in tables:
                errors.append(f"缺少表 {table}")
                continue
            actual = {column["name"] for column in inspector.get_columns(table)}
            missing = expected - actual
            if missing:
                errors.append(f"{table} 缺少列: {sorted(missing)}")

        event_column = next(
            (
                column
                for column in inspector.get_columns("alarms")
                if column["name"] == "event_id"
            ),
            None,
        )
        if event_column is None:
            errors.append("alarms 缺少 event_id")
        elif not event_column["nullable"]:
            errors.append("alarms.event_id 仍为 NOT NULL")

        if errors:
            raise SystemExit("\n".join(errors))
        print(f"schema check OK (head={head})")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()