"""健康与就绪探针。诊断不暴露凭据。"""
from fastapi import APIRouter
from sqlalchemy import text

from ..db import SessionLocal
from ..response import ok

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    return ok({"status": "ok"})


@router.get("/ready")
def ready():
    """就绪探针：反映必要依赖可用性。S0 仅检查数据库，后续扩展 Redis/MQTT/OBS。"""
    dependencies = {}
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        dependencies["database"] = "UP"
        db.close()
    except Exception:
        dependencies["database"] = "DOWN"

    status = "ok" if all(v == "UP" for v in dependencies.values()) else "degraded"
    return ok({"status": status, "dependencies": dependencies})
