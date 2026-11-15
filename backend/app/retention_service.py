"""保留期清理：过期录像对象与 App 安装按天聚合。

独立于历史采样清理，便于分别调整保留期；对象删除失败时保留 UPLOADED
状态，下一轮重试，避免数据库记录与对象存储不一致。
"""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import models, storage
from .config import settings

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def purge_recordings(db: Session, now: datetime | None = None) -> int:
    """删除超过保留期的已上传录像对象，并把记录标记为 DELETED。"""
    now = now or _now()
    cutoff = now - timedelta(days=settings.recording_retention_days)
    rows = (
        db.query(models.Recording)
        .filter(
            models.Recording.status == "UPLOADED",
            models.Recording.uploaded_at.isnot(None),
            models.Recording.uploaded_at < cutoff,
        )
        .all()
    )

    removed = 0
    for row in rows:
        try:
            storage.remove_object(row.object_key)
        except Exception:
            # 对象存储暂不可用时保留状态，下一轮重试
            logger.warning(
                "删除过期录像对象失败 recording=%s", row.recording_id, exc_info=True
            )
            continue
        row.status = "DELETED"
        removed += 1
    return removed


def purge_app_install_daily(db: Session, today: datetime | None = None) -> int:
    """删除超过保留期的按天安装聚合（stat_date 为 YYYY-MM-DD，可直接比较）。"""
    today = today or _now()
    cutoff = (today - timedelta(days=settings.app_install_retention_days)).date().isoformat()
    return (
        db.query(models.AppInstallDaily)
        .filter(models.AppInstallDaily.stat_date < cutoff)
        .delete(synchronize_session=False)
    )


def cleanup_once(db: Session) -> dict:
    recordings = purge_recordings(db)
    daily = purge_app_install_daily(db)
    db.commit()
    return {"recordings": recordings, "app_install_daily": daily}