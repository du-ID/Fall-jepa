"""FastAPI 应用入口。本地部署：health/ready + 设备摄入 + 查询 + 处置 + 实时推送 + 控制台页面。"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import Base, SessionLocal, engine, ensure_legacy_columns
from .errors import register_exception_handlers
from .events_bus import bus
from .mqtt_consumer import consumer as mqtt_consumer
from .alarm_rules_service import escalation_loop
from .history_service import history_cleanup_loop
from .live_session import live_session_loop
from .notification_service import dispatch_loop
from .routers import (
    alarm_rules,
    alarms,
    app_releases,
    audit_logs,
    auth,
    commands,
    devices,
    enrollments,
    events,
    family,
    health,
    ingest,
    live_sessions,
    metrics,
    mock_push,
    models,
    notifications,
    organizations,
    recordings,
    residents,
    stream,
    users,
)
from .seed import seed_demo_organization, seed_demo_users
from .trace import current_trace_id, new_trace_id

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # S0 用 create_all 建表；正式迁移接 Alembic（见 README）
    Base.metadata.create_all(bind=engine)
    ensure_legacy_columns()
    db = SessionLocal()
    try:
        seed_demo_organization(db)
        seed_demo_users(db)
    finally:
        db.close()
    # 摄入端点在线程池中执行，发布推送时需要切回主事件循环
    bus.bind_loop(asyncio.get_running_loop())
    # 多实例：启用 Redis Pub/Sub 跨实例广播（未配置时保持进程内模式）
    await bus.start_redis(settings.redis_url)
    # MQTT 上行接入（未启用时继续使用 REST 摄入）
    mqtt_consumer.start()
    # 超时升级扫描：本地无独立调度组件，用后台任务保证升级时效
    escalation_task = asyncio.create_task(escalation_loop())
    # 实时视频会话超时扫描
    live_task = asyncio.create_task(live_session_loop())
    # 风险 / 运行状态历史采样按保留期清理（默认 7 天）
    history_task = asyncio.create_task(history_cleanup_loop())
    # 通知 Outbox 派发：扫描待发送通知，投递 Mock / 真实推送服务商并处理重试
    notify_task = asyncio.create_task(dispatch_loop())
    try:
        yield
    finally:
        for task in (escalation_task, live_task, history_task, notify_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # 先停 MQTT 上行，再关闭 Redis 连接
        mqtt_consumer.stop()
        await bus.stop_redis()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

register_exception_handlers(app)


@app.middleware("http")
async def trace_middleware(request, call_next):
    """为每个请求分配 trace_id：响应体、响应头、审计记录共用同一个值。"""
    new_trace_id()
    response = await call_next(request)
    response.headers["X-Trace-Id"] = current_trace_id()
    return response


app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(ingest.router, prefix="/api/v1")
app.include_router(devices.router, prefix="/api/v1")
app.include_router(events.router, prefix="/api/v1")
app.include_router(recordings.router, prefix="/api/v1")
app.include_router(live_sessions.router, prefix="/api/v1")
app.include_router(alarms.router, prefix="/api/v1")
app.include_router(alarm_rules.router, prefix="/api/v1")
app.include_router(commands.router, prefix="/api/v1")
app.include_router(models.router, prefix="/api/v1")
app.include_router(app_releases.router, prefix="/api/v1")
app.include_router(audit_logs.router, prefix="/api/v1")
app.include_router(family.router, prefix="/api/v1")
app.include_router(residents.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(organizations.router, prefix="/api/v1")
app.include_router(organizations.room_router, prefix="/api/v1")
app.include_router(stream.router, prefix="/api/v1")
app.include_router(notifications.router, prefix="/api/v1")
app.include_router(mock_push.router, prefix="/api/v1")
app.include_router(enrollments.router, prefix="/api/v1")


@app.get("/", include_in_schema=False)
def console():
    """本地控制台单页（登录 + 总览 + 设备/事件/告警处置 + 审计）。"""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return FileResponse(
        STATIC_DIR / "favicon.svg",
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico():
    """兼容直接请求 /favicon.ico 的浏览器（部分客户端不读 link 标签）。"""
    return FileResponse(
        STATIC_DIR / "favicon.ico",
        media_type="image/x-icon",
        headers={"Cache-Control": "public, max-age=86400"},
    )
