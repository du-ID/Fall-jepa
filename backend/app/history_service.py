"""风险历史与设备运行状态采样。

清单要求「按约定保存历史采样，避免把每帧结果全部写入业务数据库」，因此：
- 写入侧按设备限流（默认 5s 一条），乱序补传由 message_handler 拦截，不写历史；
- 读取侧按 bucket 二次降采样，单次最多返回 300 个点，控制台可直接绘制；
- 超过保留期（默认 7 天）的采样由后台任务定期清理。
本地用 SQLite 承载，接时序库 / Redis 后替换存储实现即可，接口语义不变。
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import models
from .config import settings
from .db import SessionLocal
from .retention_service import cleanup_once

logger = logging.getLogger(__name__)

MAX_POINTS = 300


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_ms(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def record_risk_sample(
    db: Session,
    *,
    device_id: str,
    camera_id: str | None,
    resident_id: str | None,
    risk: float,
    risk_level: str,
    model_version: str | None,
    inferred_at: int,
) -> bool:
    """抽样写风险历史：同一设备在抽样窗口内最多一条，返回是否真正落库。"""
    interval_ms = settings.risk_sample_interval_seconds * 1000
    if interval_ms > 0:
        latest = (
            db.query(models.RiskSample)
            .filter(models.RiskSample.device_id == device_id)
            .order_by(models.RiskSample.inferred_at.desc())
            .first()
        )
        if latest is not None and inferred_at - latest.inferred_at < interval_ms:
            return False
    db.add(
        models.RiskSample(
            device_id=device_id,
            camera_id=camera_id,
            resident_id=resident_id,
            risk=risk,
            risk_level=risk_level,
            model_version=model_version,
            inferred_at=inferred_at,
            received_at=now_utc(),
        )
    )
    return True


def record_runtime_sample(db: Session, device: models.Device, payload) -> bool:
    """抽样写运行状态历史（与设备最新快照分开：快照每帧覆盖，历史按窗口限流）。"""
    received_at = now_utc()
    interval = settings.runtime_sample_interval_seconds
    if interval > 0:
        latest = (
            db.query(models.DeviceRuntimeSample)
            .filter(models.DeviceRuntimeSample.device_id == device.id)
            .order_by(models.DeviceRuntimeSample.received_at.desc())
            .first()
        )
        if latest is not None:
            last = latest.received_at
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if (received_at - last).total_seconds() < interval:
                return False
    db.add(
        models.DeviceRuntimeSample(
            device_id=device.id,
            fps=payload.fps,
            cpu_percent=payload.cpu_percent,
            gpu_percent=payload.gpu_percent,
            memory_percent=payload.memory_percent,
            disk_free_mb=payload.disk_free_mb,
            queue_depth=payload.queue_depth,
            agent_version=payload.agent_version,
            model_version=payload.model_version,
            reported_at=received_at,
            received_at=received_at,
        )
    )
    return True


def _effective_bucket(span_seconds: float, bucket_seconds: int) -> int:
    if span_seconds <= 0:
        return max(bucket_seconds, 1)
    return max(bucket_seconds, int(span_seconds // MAX_POINTS) + 1)


def risk_history(
    db: Session,
    device_id: str,
    *,
    minutes: int = 60,
    bucket_seconds: int = 60,
) -> dict:
    """近 N 分钟风险曲线：每个 bucket 取峰值（跌倒风险更关注局部最高点）。"""
    until = now_utc()
    since = until - timedelta(minutes=minutes)
    since_ms = to_ms(since)
    bucket = _effective_bucket(minutes * 60, bucket_seconds)
    rows = (
        db.query(models.RiskSample)
        .filter(
            models.RiskSample.device_id == device_id,
            models.RiskSample.inferred_at >= since_ms,
        )
        .order_by(models.RiskSample.inferred_at.asc())
        .all()
    )
    buckets: dict[int, models.RiskSample] = {}
    for row in rows:
        key = row.inferred_at // (bucket * 1000)
        current = buckets.get(key)
        if current is None or row.risk > current.risk:
            buckets[key] = row
    items = [
        {"at": row.inferred_at, "risk": round(row.risk, 4), "risk_level": row.risk_level}
        for row in buckets.values()
    ]
    return {
        "device_id": device_id,
        "from": to_ms(since),
        "to": to_ms(until),
        "bucket_seconds": bucket,
        "sample_count": len(rows),
        "items": items,
    }


def runtime_history(
    db: Session,
    device_id: str,
    *,
    minutes: int = 60,
    bucket_seconds: int = 60,
) -> dict:
    """近 N 分钟运行状态趋势：每个 bucket 取该窗口内最后一条遥测。"""
    until = now_utc()
    since = until - timedelta(minutes=minutes)
    bucket = _effective_bucket(minutes * 60, bucket_seconds)
    rows = (
        db.query(models.DeviceRuntimeSample)
        .filter(
            models.DeviceRuntimeSample.device_id == device_id,
            models.DeviceRuntimeSample.reported_at >= since,
        )
        .order_by(models.DeviceRuntimeSample.reported_at.asc())
        .all()
    )
    buckets: dict[int, models.DeviceRuntimeSample] = {}
    for row in rows:
        key = to_ms(row.reported_at) // (bucket * 1000)
        buckets[key] = row
    items = [
        {
            "at": to_ms(row.reported_at),
            "fps": row.fps,
            "cpu_percent": row.cpu_percent,
            "gpu_percent": row.gpu_percent,
            "memory_percent": row.memory_percent,
            "disk_free_mb": row.disk_free_mb,
            "queue_depth": row.queue_depth,
        }
        for row in buckets.values()
    ]
    return {
        "device_id": device_id,
        "from": to_ms(since),
        "to": to_ms(until),
        "bucket_seconds": bucket,
        "sample_count": len(rows),
        "items": items,
    }


def event_risk_curve(
    db: Session,
    device_id: str,
    occurred_at: datetime,
    *,
    before_minutes: int = 5,
    after_minutes: int = 5,
    bucket_seconds: int = 10,
) -> list[dict]:
    """事件风险曲线：事件发生前后各取一段窗口（默认 ±5 分钟）。"""
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
    since = occurred_at - timedelta(minutes=before_minutes)
    until = occurred_at + timedelta(minutes=after_minutes)
    since_ms, until_ms = to_ms(since), to_ms(until)
    bucket = _effective_bucket((until - since).total_seconds(), bucket_seconds)
    rows = (
        db.query(models.RiskSample)
        .filter(
            models.RiskSample.device_id == device_id,
            models.RiskSample.inferred_at >= since_ms,
            models.RiskSample.inferred_at <= until_ms,
        )
        .order_by(models.RiskSample.inferred_at.asc())
        .all()
    )
    buckets: dict[int, models.RiskSample] = {}
    for row in rows:
        key = row.inferred_at // (bucket * 1000)
        current = buckets.get(key)
        if current is None or row.risk > current.risk:
            buckets[key] = row
    return [
        {"at": row.inferred_at, "risk": round(row.risk, 4)} for row in buckets.values()
    ]


def purge_expired(db: Session) -> int:
    """删除超过保留期的采样，返回删除行数。"""
    cutoff = now_utc() - timedelta(days=settings.history_retention_days)
    removed = (
        db.query(models.RiskSample)
        .filter(models.RiskSample.received_at < cutoff)
        .delete(synchronize_session=False)
    )
    removed += (
        db.query(models.DeviceRuntimeSample)
        .filter(models.DeviceRuntimeSample.received_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return removed


async def history_cleanup_loop() -> None:
    """后台清理：本地无独立调度组件，用后台任务保证历史采样不会无限增长。"""
    while True:
        db = SessionLocal()
        try:
            removed = purge_expired(db)
            retention = cleanup_once(db)
            if removed or any(retention.values()):
                logger.info(
                    "cleanup removed history=%s retention=%s", removed, retention
                )
        except Exception:
            logger.exception("history cleanup failed")
        finally:
            db.close()
        await asyncio.sleep(settings.history_cleanup_interval_seconds)
