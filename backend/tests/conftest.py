"""pytest 全局配置：测试库、演示账号与客户端 fixture。

注意：环境变量必须在导入 app 之前设置，pydantic-settings 在模块导入时读取。
"""
import os
import sys
from pathlib import Path

os.environ.update(
    {
        # 按进程隔离，避免并行执行 pytest 时互相 drop 表
        "DATABASE_URL": f"sqlite:///./test_falljepa_{os.getpid()}.db",
        "JWT_SECRET": "test-secret-not-for-prod-0123456789abcdef",
        "DEBUG": "false",
        "BOOTSTRAP_DEMO_USERS": "true",
        "BOOTSTRAP_ADMIN_PASSWORD": "Admin@12345",
        "INGEST_AUTH_TOKEN": "",
        "STORAGE_DIR": "./test_storage",
        "PUSH_MOCK_URL": "http://127.0.0.1:9/mock-push",
        # 后台循环拉长，避免测试期间自动派发/升级造成不确定性
        "PUSH_DISPATCH_INTERVAL_SECONDS": "3600",
        "ALARM_ESCALATION_INTERVAL_SECONDS": "3600",
        "HISTORY_CLEANUP_INTERVAL_SECONDS": "3600",
        "LIVE_SESSION_SWEEP_SECONDS": "3600",
    }
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app


@pytest.fixture()
def client():
    """每个用例都从空库开始，由 lifespan 负责建表与 seed 演示账号。"""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def admin_headers(client):
    from tests.helpers import login

    return {"Authorization": f"Bearer {login(client)}"}


@pytest.fixture()
def staff_headers(client):
    from tests.helpers import login

    return {"Authorization": f"Bearer {login(client, 'staff', 'Demo@12345')}"}

def pytest_sessionfinish(session, exitstatus):
    """测试结束后删除按进程隔离的 SQLite 文件，避免污染工作区。"""
    engine.dispose()
    for path in Path.cwd().glob(f"test_falljepa_{os.getpid()}.db*"):
        path.unlink(missing_ok=True)