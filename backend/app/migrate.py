"""应用启动前执行 Alembic 迁移。

策略：
- 空库：直接 upgrade head；
- 历史库（有业务表但没有 alembic_version）：先 stamp 初始基线，再 upgrade head；
- 已接入迁移的库：upgrade head。
增量迁移对新增列做了存在性检查，可从「部分列已手工补齐」的库安全升级。
"""
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from .config import settings

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "6999a811f2a3"


def _alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    return config


def run_migrations() -> None:
    if not settings.migrate_on_start:
        logger.info("MIGRATE_ON_START=false，跳过自动迁移")
        return

    engine = create_engine(settings.database_url)
    try:
        tables = set(inspect(engine).get_table_names())
        has_business = bool(tables & {"organizations", "users", "devices"})
        has_version = "alembic_version" in tables
        config = _alembic_config()

        if has_business and not has_version:
            # 历史库：schema 已存在但未接入迁移，先标记初始基线，再应用增量
            command.stamp(config, BASELINE_REVISION)
            logger.disabled = False
            logger.setLevel(logging.INFO)
            logger.info("检测到历史库，已标记基线 %s", BASELINE_REVISION)

        command.upgrade(config, "head")
    finally:
        engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    run_migrations()