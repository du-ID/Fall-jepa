"""Prometheus 文本指标。

默认不暴露（未配置 METRICS_TOKEN 时返回 404）；配置后需携带
`X-Metrics-Token` 或 `?token=`，避免指标被公网匿名抓取。
"""
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import func

from .. import models
from ..config import settings
from ..db import SessionLocal

router = APIRouter(tags=["metrics"])


def _token_ok(token: str | None, header: str | None) -> bool:
    if not settings.metrics_token:
        return False
    return (token or header) == settings.metrics_token


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(
    token: str | None = Query(default=None),
    x_metrics_token: str | None = Header(default=None, alias="X-Metrics-Token"),
):
    if not _token_ok(token, x_metrics_token):
        # 未配置或令牌错误统一 404，不暴露端点存在性
        raise HTTPException(status_code=404, detail="Not Found")

    with SessionLocal() as db:
        devices_online = (
            db.query(func.count(models.Device.id))
            .filter(models.Device.device_status == "ONLINE")
            .scalar()
            or 0
        )
        devices_total = db.query(func.count(models.Device.id)).scalar() or 0
        alarms_open = (
            db.query(func.count(models.Alarm.id))
            .filter(models.Alarm.alarm_status != "RESOLVED")
            .scalar()
            or 0
        )
        alarms_total = db.query(func.count(models.Alarm.id)).scalar() or 0
        events_total = db.query(func.count(models.Event.id)).scalar() or 0
        notifications_pending = (
            db.query(func.count(models.Notification.notification_id))
            .filter(models.Notification.delivery_status == "PENDING")
            .scalar()
            or 0
        )
        notifications_failed = (
            db.query(func.count(models.Notification.notification_id))
            .filter(models.Notification.delivery_status == "FAILED")
            .scalar()
            or 0
        )

    lines = [
        "# HELP falljepa_devices_online 在线设备数",
        "# TYPE falljepa_devices_online gauge",
        f"falljepa_devices_online {devices_online}",
        "# HELP falljepa_devices_total 设备总数",
        "# TYPE falljepa_devices_total gauge",
        f"falljepa_devices_total {devices_total}",
        "# HELP falljepa_alarms_open 未关闭告警数",
        "# TYPE falljepa_alarms_open gauge",
        f"falljepa_alarms_open {alarms_open}",
        "# HELP falljepa_alarms_total 告警总数",
        "# TYPE falljepa_alarms_total gauge",
        f"falljepa_alarms_total {alarms_total}",
        "# HELP falljepa_events_total 事件总数",
        "# TYPE falljepa_events_total gauge",
        f"falljepa_events_total {events_total}",
        "# HELP falljepa_notifications_pending 待投递通知数",
        "# TYPE falljepa_notifications_pending gauge",
        f"falljepa_notifications_pending {notifications_pending}",
        "# HELP falljepa_notifications_failed 投递失败通知数",
        "# TYPE falljepa_notifications_failed gauge",
        f"falljepa_notifications_failed {notifications_failed}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n")